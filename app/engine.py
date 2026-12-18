"""
Anonymization engine: runs the detectors (detection.py), merges their results and
replaces each finding using Presidio Anonymizer. Everything runs locally.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import tldextract
from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer, RecognizerRegistry, RecognizerResult
from presidio_analyzer.nlp_engine import NlpEngineProvider, SpacyNlpEngine
from presidio_analyzer.predefined_recognizers import (
    CreditCardRecognizer, DateRecognizer, EmailRecognizer, IbanRecognizer, IpRecognizer, UrlRecognizer,
)
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

import detection as D
import structured as S

# Presidio validates e-mail/URL domains with tldextract, which tries to download the
# public-suffix list. Force the bundled copy: nothing leaves the machine.
tldextract.extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)

LANG = "pt"
SPACY_MODELS = ("pt_core_news_lg", "pt_core_news_md", "pt_core_news_sm")
CONFIG_FILE = Path(__file__).resolve().parent / "config.json"
DEFAULT_SOURCES = ("patterns", "fields", "secrets", "context", "gazetteer", "spacy", "spacy_truecase")
OPTIONAL_SOURCES = ("transformers", "gliner", "slm")

# Categories the user can switch off in the settings screen. Types not listed here
# (names, places, documents, contacts) are always hidden.
CATEGORY_OF = {
    "SECRET": "credentials", "USERNAME": "credentials", "MAC_ADDRESS": "credentials",
    "INTERNAL_ID": "codes", "PROFESSIONAL_ID": "codes", "VEHICLE_ID": "codes",
    "SENSITIVE": "sensitive", "MONEY": "financial", "COORDINATES": "location",
    "PERSONAL_DATA": "other",
}
DEFAULT_CATEGORIES = {k: True for k in ("credentials", "codes", "sensitive", "financial", "location", "other")}

# Labels written into the anonymized text (the user reads Portuguese)
DISPLAY_LABELS = {
    "PERSON": "PESSOA", "LOCATION": "LOCAL", "ADDRESS": "ENDEREÇO", "ORGANIZATION": "ORGANIZAÇÃO",
    "EMAIL": "EMAIL", "PHONE": "TELEFONE", "CPF": "CPF", "CNPJ": "CNPJ", "RG": "RG", "CEP": "CEP",
    "CNH": "CNH", "PIS": "PIS", "CNS": "CNS", "VOTER_ID": "TÍTULO_ELEITOR", "RENAVAM": "RENAVAM",
    "LEGAL_PROCESS": "PROCESSO", "LICENSE_PLATE": "PLACA", "PASSPORT": "PASSAPORTE",
    "BANK_ACCOUNT": "CONTA_BANCÁRIA", "PIX_KEY": "CHAVE_PIX", "CREDIT_CARD": "CARTÃO",
    "IBAN": "IBAN", "IP": "IP", "URL": "URL", "DATE": "DATA",
    "SECRET": "CREDENCIAL", "USERNAME": "USUÁRIO", "MAC_ADDRESS": "MAC", "INTERNAL_ID": "CÓDIGO",
    "PROFESSIONAL_ID": "REGISTRO_PROFISSIONAL", "VEHICLE_ID": "CHASSI", "COORDINATES": "COORDENADA",
    "SENSITIVE": "DADO_SENSÍVEL", "MONEY": "VALOR", "PERSONAL_DATA": "DADO_PESSOAL",
}


def display_label(entity_type: str) -> str:
    return DISPLAY_LABELS.get(entity_type, entity_type)


MONTHS = r"(?:janeiro|fevereiro|março|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)"


def _presidio_recognizers():
    """Generic recognizers from Presidio. Brazilian documents live in br_documents.py."""
    return [
        EmailRecognizer(supported_language=LANG),
        CreditCardRecognizer(supported_language=LANG, context=["cartão", "crédito", "débito", "visa", "master"]),
        IbanRecognizer(supported_language=LANG),
        IpRecognizer(supported_language=LANG),
        UrlRecognizer(supported_language=LANG),
        DateRecognizer(supported_language=LANG, context=["nascimento", "nascido", "nascida", "data", "nasc", "nasci"]),
        PatternRecognizer(
            supported_entity="DATE_TIME", supported_language=LANG,
            patterns=[Pattern("written date", rf"\b\d{{1,2}}\s+de\s+{MONTHS}\s+de\s+\d{{4}}\b", 0.7)],
            context=["nascimento", "nasci", "nascido", "nascida"],
        ),
    ]


class ModelNotFound(RuntimeError):
    def __init__(self, model):
        super().__init__(model)
        self.model = model


def load_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def save_config(cfg: dict) -> None:
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# Detection
# --------------------------------------------------------------------------- #
class DetectionEngine:
    def __init__(self, optional: dict | None = None):
        """optional: {"transformers": bool, "gliner": bool}; defaults come from config.json."""
        import spacy.util

        model = next((m for m in SPACY_MODELS if spacy.util.is_package(m)), None)
        if not model:
            raise ModelNotFound(SPACY_MODELS[0])
        self.spacy_model = model
        self.nlp_engine = NlpEngineProvider(nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": LANG, "model_name": model}],
            "ner_model_configuration": {"labels_to_ignore": ["MISC", "PER", "LOC", "ORG"]},
        }).create_engine()
        nlp = self.nlp_engine.nlp[LANG]
        if "parser" in nlp.pipe_names:
            nlp.disable_pipe("parser")  # dependency parse is not used: ~30% faster

        # Presidio's pattern recognizers only need tokens to check nearby keywords, so they
        # get a tokenizer-only pipeline: the full statistical model runs only for NER.
        import spacy

        self.light_nlp_engine = SpacyNlpEngine(models=[{"lang_code": LANG, "model_name": model}])
        self.light_nlp_engine.nlp = {LANG: spacy.blank(LANG)}
        registry = RecognizerRegistry(supported_languages=[LANG])
        for rec in _presidio_recognizers():
            registry.add_recognizer(rec)
        analyzer = AnalyzerEngine(registry=registry, nlp_engine=self.light_nlp_engine, supported_languages=[LANG])

        self.detectors = {
            "patterns": D.PatternDetector(analyzer),
            "fields": S.FieldDetector(),
            "secrets": S.SecretDetector(),
            "context": D.ContextDetector(),
            "gazetteer": D.GazetteerDetector(),
            "spacy": D.SpacyDetector(nlp),
            "spacy_truecase": D.SpacyTruecaseDetector(nlp),
        }
        D.resources()  # load the word lists now, not on the first text

        self.optional_errors = {}
        self.apply_settings(load_config(), optional)

    def apply_settings(self, cfg: dict, optional: dict | None = None):
        """(Re)load the user-tunable parts: optional detectors, categories, sources.
        Called at start-up and when the settings screen is saved."""
        slm_cfg = cfg.get("slm", {})
        wanted = {"transformers": cfg.get("use_transformers", False), "gliner": cfg.get("use_gliner", False),
                  "slm": slm_cfg.get("enabled", False)}
        wanted.update(optional or {})
        for name in OPTIONAL_SOURCES:
            if not wanted.get(name):
                self.detectors.pop(name, None)
                self.optional_errors.pop(name, None)
        if wanted.get("transformers") and "transformers" not in self.detectors:
            self._try_add("transformers", lambda: D.TransformersDetector(cfg.get("transformers_model")))
        if wanted.get("gliner") and "gliner" not in self.detectors:
            self._try_add("gliner", lambda: D.GlinerDetector(cfg.get("gliner_model")))
        if wanted.get("slm"):
            import slm

            self.detectors.pop("slm", None)
            self._try_add("slm", lambda: slm.SLMDetector(
                slm_cfg.get("url") or slm.DEFAULT_URL, slm_cfg.get("model", ""),
                timeout=float(slm_cfg.get("timeout", 120)), num_ctx=int(slm_cfg.get("num_ctx", 4096))))
        self.categories = {**DEFAULT_CATEGORIES, **cfg.get("hide", {})}
        base = tuple(cfg.get("sources") or DEFAULT_SOURCES)
        # structured detectors added in v5 are always on, even with an older config.json
        base = base + tuple(s for s in ("fields", "secrets") if s not in base)
        self.sources = base + tuple(s for s in OPTIONAL_SOURCES if s in self.detectors)

    def _try_add(self, name, factory):
        try:
            self.detectors[name] = factory()
        except Exception as exc:  # noqa: BLE001
            self.optional_errors[name] = f"{type(exc).__name__}: {exc}"

    def detect_each(self, text: str, sources=None):
        """Run each detector separately. Returns ({source: [Entity]}, {source: seconds})."""
        sources = sources or tuple(self.detectors)
        results, timings = {}, {}
        for name in sources:
            det = self.detectors.get(name)
            if det is None:
                continue
            t = time.perf_counter()
            if name == "patterns":
                results[name] = det.detect(text, self.light_nlp_engine.process_text(text, LANG))
            else:
                results[name] = det.detect(text)
            timings[name] = time.perf_counter() - t
        return results, timings

    def combine(self, by_source: dict, text: str) -> list[D.Entity]:
        """Merge detector outputs, drop label words, apply the user's category choices."""
        entities = D.combine(by_source, text, S.label_zones(text))
        return [e for e in entities if self.categories.get(CATEGORY_OF.get(e.entity_type, ""), True)]

    def detect(self, text: str, sources=None) -> list[D.Entity]:
        by_source, _ = self.detect_each(text, sources or self.sources)
        return self.combine(by_source, text)


# --------------------------------------------------------------------------- #
# Anonymization
# --------------------------------------------------------------------------- #
@dataclass
class Span:
    start: int
    end: int
    entity: str  # display label


@dataclass
class AnonResult:
    text: str
    input_spans: list[Span] = field(default_factory=list)
    output_spans: list[Span] = field(default_factory=list)
    mapping: dict[str, str] = field(default_factory=dict)  # alias -> original
    counts: dict[str, int] = field(default_factory=dict)  # display label -> count


def _key(etype, s):
    return etype, " ".join(D.norm(s).split())


class Pseudonyms:
    """Keeps aliases consistent across calls (e.g. across the pages of a PDF):
    the same person gets the same PESSOA_n everywhere."""

    def __init__(self):
        self.alias_of: dict[tuple, str] = {}
        self.people: list[tuple[set, str]] = []  # (name tokens, alias)
        self.counter: dict[str, int] = {}
        self.mapping: dict[str, str] = {}

    def alias(self, etype: str, original: str) -> str:
        k = _key(etype, original)
        if k in self.alias_of:
            return self.alias_of[k]
        alias = None
        tokens = set(k[1].split()) - D.CONNECTORS
        if etype == "PERSON":
            # "Maria" after "Maria Fernanda Souza" is the same person
            for known, a in self.people:
                if tokens and (tokens <= known or known <= tokens):
                    alias = a
                    break
        if alias is None:
            label = display_label(etype)
            self.counter[label] = self.counter.get(label, 0) + 1
            alias = f"{label}_{self.counter[label]}"
            self.mapping[alias] = original
        self.alias_of[k] = alias
        if etype == "PERSON":
            self.people.append((tokens, alias))
        return alias


class Anonymizer:
    def __init__(self, optional: dict | None = None):
        self.engine = DetectionEngine(optional)
        self.model_name = self.engine.spacy_model
        self.presidio = AnonymizerEngine()

    def replacement(self, etype: str, original: str, mode: str, pseudonyms: Pseudonyms | None):
        if mode == "pseudo":
            return pseudonyms.alias(etype, original)
        return f"[{display_label(etype)}]"

    def process(self, text: str, mode: str = "total", pseudonyms: Pseudonyms | None = None,
                use_slm: bool = True) -> AnonResult:
        if not text.strip():
            return AnonResult(text="")
        own_registry = pseudonyms is None
        pseudonyms = pseudonyms or Pseudonyms()
        known_before = set(pseudonyms.mapping)

        sources = None if use_slm else tuple(x for x in self.engine.sources if x != "slm")
        entities = self.engine.detect(text, sources)
        counts: dict[str, int] = {}
        for e in entities:
            lbl = display_label(e.entity_type)
            counts[lbl] = counts.get(lbl, 0) + 1

        # Aliases are assigned in reading order here, because Presidio replaces right-to-left.
        replacement = {}
        for e in entities:
            original = text[e.start:e.end]
            replacement[_key(e.entity_type, original)] = self.replacement(e.entity_type, original, mode, pseudonyms)

        def lookup(etype, s):
            # Presidio merges neighbouring entities of the same type ("irmã" + "Nonata Souza"),
            # so the text it hands over may not be one we saw: make its replacement now
            k = _key(etype, s)
            if k not in replacement:
                replacement[k] = self.replacement(etype, s, mode, pseudonyms)
            return replacement[k]

        def operator(etype):
            return OperatorConfig("custom", {"lambda": lambda s, _t=etype: lookup(_t, s)})

        out = self.presidio.anonymize(
            text=text,
            analyzer_results=[RecognizerResult(e.entity_type, e.start, e.end, e.score) for e in entities],
            operators={e.entity_type: operator(e.entity_type) for e in entities},
        )
        out_spans = sorted((Span(i.start, i.end, display_label(i.entity_type)) for i in out.items),
                           key=lambda s: s.start)

        mapping = pseudonyms.mapping if own_registry else {
            a: o for a, o in pseudonyms.mapping.items() if a not in known_before}
        return AnonResult(
            text=out.text,
            input_spans=[Span(e.start, e.end, display_label(e.entity_type)) for e in entities],
            output_spans=out_spans,
            mapping=dict(mapping) if mode == "pseudo" else {},
            counts=counts,
        )
