"""
Benchmark do anonimizador sobre bases de PII em formatos diferentes.

Para cada linha da base:
  1. o texto original é enviado ao anonimizador, que devolve o texto com os trechos
     sensíveis trocados por placeholders entre colchetes ("[PESSOA]", "[CPF]"…);
  2. o texto obtido é alinhado com o original para descobrir QUAIS caracteres do
     original cada placeholder substituiu;
  3. esses trechos são comparados com os índices start/end do gabarito (gold).

Escopo: só conta o que o anonimizador se propõe a fazer. Cada base traduz seus rótulos
para categorias comuns (`label_map`: first_name -> PERSON, phone_number -> PHONE…) e cada
sistema declara as categorias que cobre (`supported_categories`). Entidades do gabarito
fora desse conjunto são ignoradas: não contam como vazamento, e um placeholder sobre elas
não conta como erro. Use --all-categories para contar tudo.

Uso (a partir da raiz do projeto, com o ambiente do app):
    python test/run_benchmarks.py                                   # motor do app, base padrão
    python test/run_benchmarks.py --dataset gliner-opf-ptbr-full --limit 200
    python test/run_benchmarks.py --system dataset-pred             # predições GLiNER gravadas no CSV
    python test/run_benchmarks.py --threshold 1.0                   # cada entidade precisa sumir 100%
    python test/run_benchmarks.py --all-categories                  # conta também o que o sistema não cobre

Métrica principal
    rows_correct_rate  fração de linhas anonimizadas corretamente: TODAS as entidades do
                       gabarito ficaram sob um placeholder (pelo menos `threshold` dos seus
                       caracteres, sem contar espaços). O tipo do placeholder não conta.

Métricas secundárias
    rows_exact_rate    linhas em que os placeholders caíram exatamente nos trechos do gabarito
                       (trechos vizinhos separados só por espaço contam como um; ex.: nome +
                       sobrenome viram um único [PESSOA])
    entity_recall      fração das entidades do gabarito ocultadas
    placeholder_precision  fração dos placeholders que cobrem algum trecho do gabarito
    char_coverage / char_precision  o mesmo, medido em caracteres

O JSON de resultado traz, para cada linha: texto original, resultado esperado,
resultado obtido, entidades que vazaram e placeholders a mais.

Extensão
    nova base     -> subclasse de `BenchmarkDataset` (implementa `_iter_samples` e define
                     `label_map`) + registro em DATASETS
    novo sistema  -> subclasse de `AnonymizerSystem` (implementa `anonymize` e, se não cobrir
                     tudo, `supported_categories`) + registro em SYSTEMS
"""

from __future__ import annotations

import argparse
import ast
import csv
import difflib
import json
import platform
import re
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
DATA_DIR = ROOT / "data"
RESULTS_DIR = Path(__file__).resolve().parent / "results"

csv.field_size_limit(sys.maxsize)

# placeholder genérico: [PESSOA], [TÍTULO_ELEITOR], [CONTA_BANCÁRIA]…
GENERIC_PLACEHOLDER = re.compile(r"\[([A-ZÀ-Ý0-9_]+)\]")


# --------------------------------------------------------------------------- #
# Categorias comuns. Os nomes seguem os tipos internos do motor (app/engine.py) para
# não precisar de outra tradução; SENSITIVE_DESCRIPTION é texto livre que descreve um
# dado sensível ("é católica praticante, frequenta…"), diferente de SENSITIVE, que o motor
# detecta em campos rotulados ("Religião: …") e códigos CID.
# --------------------------------------------------------------------------- #
SENSITIVE_DESCRIPTION = "SENSITIVE_DESCRIPTION"


class CategoryScope:
    """Decide quais entidades do gabarito entram na conta."""

    def __init__(self, label_map: dict[str, str], supported: set[str] | None):
        self.label_map = label_map
        self.supported = supported  # None = conta tudo

    def category(self, label: str) -> str | None:
        return self.label_map.get(label)

    def counts(self, label: str) -> bool:
        if self.supported is None:
            return True
        cat = self.category(label)
        return cat is not None and cat in self.supported

    def describe(self, samples: list["Sample"]) -> dict:
        seen: dict[str, int] = {}
        for s in samples:
            for g in s.gold:
                seen[g.label] = seen.get(g.label, 0) + 1
        counted = {k: v for k, v in seen.items() if self.counts(k)}
        ignored = {k: v for k, v in seen.items() if not self.counts(k)}
        return {
            "all_categories": self.supported is None,
            "supported_categories": sorted(self.supported) if self.supported is not None else None,
            "counted_labels": {k: {"category": self.category(k), "entities": v}
                               for k, v in sorted(counted.items(), key=lambda kv: -kv[1])},
            "ignored_labels": {k: {"category": self.category(k), "entities": v}
                               for k, v in sorted(ignored.items(), key=lambda kv: -kv[1])},
        }


# --------------------------------------------------------------------------- #
# Modelo de dados comum a todas as bases
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Span:
    start: int
    end: int
    label: str


@dataclass
class Sample:
    id: str
    text: str
    gold: list[Span]
    meta: dict = field(default_factory=dict)


def strip_span(text: str, s: Span) -> Span | None:
    """Tira espaços das bordas do trecho; None se só havia espaço."""
    start, end = s.start, s.end
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return Span(start, end, s.label) if start < end else None


def merge_spans(text: str, spans: list[Span]) -> list[tuple[int, int]]:
    """Une trechos sobrepostos ou separados apenas por espaço."""
    merged: list[list[int]] = []
    for s in sorted(spans, key=lambda x: (x.start, x.end)):
        if merged and (s.start <= merged[-1][1] or not text[merged[-1][1]:s.start].strip()):
            merged[-1][1] = max(merged[-1][1], s.end)
        else:
            merged.append([s.start, s.end])
    return [(a, b) for a, b in merged]


def apply_placeholders(text: str, spans: list[Span], fmt: Callable[[str], str]) -> str:
    """Troca cada trecho por um placeholder (trechos sobrepostos viram um só)."""
    out, pos = [], 0
    for s in sorted(spans, key=lambda x: (x.start, -x.end)):
        if s.start < pos:  # sobreposto ao anterior
            continue
        out.append(text[pos:s.start])
        out.append(fmt(s.label))
        pos = s.end
    out.append(text[pos:])
    return "".join(out)


def gold_placeholder(label: str) -> str:
    return f"[{label.upper()}]"


# --------------------------------------------------------------------------- #
# Bases de dados
# --------------------------------------------------------------------------- #
class BenchmarkDataset(ABC):
    """Uma base em qualquer formato; cada subclasse converte suas linhas em `Sample`."""

    name: str = "dataset"
    # rótulo da base -> categoria comum; rótulo ausente = categoria desconhecida (nunca contado,
    # a não ser com --all-categories)
    label_map: dict[str, str] = {}

    def __init__(self, path: Path, limit: int | None = None, name: str | None = None, offset: int = 0):
        self.path = Path(path)
        self.limit = limit
        self.offset = offset
        self.name = name or self.name

    @abstractmethod
    def _iter_samples(self) -> Iterator[Sample]:
        ...

    def load(self) -> list[Sample]:
        samples = []
        for n, s in enumerate(self._iter_samples()):
            if n < self.offset:
                continue
            for g in s.gold:
                if not (0 <= g.start <= g.end <= len(s.text)):
                    raise ValueError(f"Linha {s.id}: trecho {g} fora do texto (tamanho {len(s.text)})")
            samples.append(s)
            if self.limit and len(samples) >= self.limit:
                break
        return samples

    def describe(self) -> dict:
        return {"name": self.name, "class": type(self).__name__, "path": str(self.path),
                "offset": self.offset, "limit": self.limit}


class SpanListCSVDataset(BenchmarkDataset):
    """CSV com uma coluna de texto e uma coluna com a lista de trechos a anonimizar,
    escrita como literal Python / repr do numpy:
        "[{'start': 3, 'end': 8, 'label': 'first_name'}
          {'start': 28, 'end': 163, 'label': '...'}]"
    (os dicionários podem vir separados por quebra de linha, sem vírgula)."""

    text_col = "text"
    gold_col = "gold"
    id_col = "id"
    meta_cols: tuple[str, ...] = ()

    _DICT_RE = re.compile(r"\{[^{}]*\}")

    @classmethod
    def parse_spans(cls, raw: str | None) -> list[Span]:
        if not raw or not raw.strip():
            return []
        out = []
        for m in cls._DICT_RE.finditer(raw):
            d = ast.literal_eval(m.group(0))
            out.append(Span(int(d["start"]), int(d["end"]), str(d["label"])))
        return out

    def _iter_samples(self) -> Iterator[Sample]:
        with self.path.open(encoding="utf-8", newline="") as f:
            for n, row in enumerate(csv.DictReader(f)):
                yield Sample(
                    id=row.get(self.id_col) or str(n),
                    text=row[self.text_col],
                    gold=self.parse_spans(row[self.gold_col]),
                    meta={c: row[c] for c in self.meta_cols if c in row},
                )


class GlinerOpfPtbrDataset(SpanListCSVDataset):
    """arthrod/gliner-opf-ptbr-pii-bench-v1 (exportado por ds.py).
    Colunas: id, example_id, source, text, gold, pred. A coluna `pred` (predições do
    GLiNER de referência) fica em `meta` para o sistema `dataset-pred`."""

    name = "gliner-opf-ptbr"
    meta_cols = ("example_id", "source", "pred")
    label_map = {
        "first_name": "PERSON", "middle_name": "PERSON", "last_name": "PERSON",
        "location_street": "ADDRESS", "location_building_number": "ADDRESS",
        "location_neighborhood": "LOCATION", "location_city": "LOCATION",
        "location_state": "LOCATION", "location_state_abbreviation": "LOCATION",
        "location_zip": "CEP",
        "phone_number": "PHONE", "email_address": "EMAIL",
        "cpf_document_number": "CPF", "rg_document_number": "RG", "pis_document_number": "PIS",
        "credit_card": "CREDIT_CARD", "dob": "DATE",
        **{f"personal_description_of_{k}": SENSITIVE_DESCRIPTION for k in (
            "ethnicity", "medical_conditions", "religious_convictions", "organizational_affiliation",
            "sexual_information", "political_opinion")},
    }


# --------------------------------------------------------------------------- #
# Sistemas avaliados: recebem o texto, devolvem o texto anonimizado
# --------------------------------------------------------------------------- #
class AnonymizerSystem(ABC):
    name: str = "system"
    placeholder_re: re.Pattern = GENERIC_PLACEHOLDER

    def setup(self) -> None:
        """Carregamento pesado (modelos); chamado uma vez antes do benchmark."""

    @abstractmethod
    def anonymize(self, sample: Sample) -> str:
        ...

    def supported_categories(self) -> set[str] | None:
        """Categorias que o sistema se propõe a anonimizar; None = todas."""
        return None

    def describe(self) -> dict:
        sup = self.supported_categories()
        return {"name": self.name, "class": type(self).__name__,
                "supported_categories": sorted(sup) if sup is not None else None}


class EngineAnonymizer(AnonymizerSystem):
    """O motor do app (app/engine.py) no modo "total": cada achado vira "[RÓTULO]"."""

    name = "engine"

    def __init__(self, optional: dict | None = None):
        self.optional = optional or {}
        self.anonymizer = None
        self._info: dict = {}
        self._supported: set[str] | None = None

    def setup(self) -> None:
        if str(APP_DIR) not in sys.path:
            sys.path.insert(0, str(APP_DIR))
        import engine  # noqa: PLC0415  (só existe no ambiente do app)

        self.anonymizer = engine.Anonymizer(optional=self.optional or None)
        # só os rótulos que o motor realmente escreve: evita confundir colchetes do texto original
        labels = sorted(set(engine.DISPLAY_LABELS.values()), key=len, reverse=True)
        self.placeholder_re = re.compile(r"\[(" + "|".join(map(re.escape, labels)) + r")\]")
        det = self.anonymizer.engine
        # todo tipo que o motor sabe escrever, menos as categorias desligadas em config.json
        supported = {t for t in engine.DISPLAY_LABELS
                     if det.categories.get(engine.CATEGORY_OF.get(t, ""), True)}
        # dado sensível em texto livre só é procurado pelo detector SLM
        if "slm" in det.sources and "SENSITIVE" in supported:
            supported.add(SENSITIVE_DESCRIPTION)
        self._supported = supported
        self._info = {"spacy_model": self.anonymizer.model_name,
                      "sources": list(det.sources),
                      "optional_errors": det.optional_errors}

    def supported_categories(self) -> set[str] | None:
        if self._supported is None:
            raise RuntimeError("chame setup() antes")
        return self._supported

    def anonymize(self, sample: Sample) -> str:
        return self.anonymizer.process(sample.text, mode="total").text

    def describe(self) -> dict:
        return {**super().describe(), "optional": self.optional, **self._info}


class DatasetPredictionsSystem(AnonymizerSystem):
    """Aplica placeholders nas predições já gravadas na base (coluna `pred`). Serve de
    linha de base e para conferir o benchmark sem instalar o motor."""

    name = "dataset-pred"

    def __init__(self, meta_key: str = "pred"):
        self.meta_key = meta_key

    def anonymize(self, sample: Sample) -> str:
        if self.meta_key not in sample.meta:
            raise KeyError(f"a base não tem predições em '{self.meta_key}'")
        spans = SpanListCSVDataset.parse_spans(sample.meta[self.meta_key])
        return apply_placeholders(sample.text, spans,
                                  lambda lbl: "[" + re.sub(r"\W+", "_", lbl).upper() + "]")


# --------------------------------------------------------------------------- #
# Alinhamento: onde cada placeholder caiu no texto original?
# --------------------------------------------------------------------------- #
class PlaceholderAligner:
    """Descobre quais trechos do texto original foram substituídos por placeholders.

    O texto obtido é "original com alguns trechos trocados por [X]". Os pedaços fora
    dos placeholders precisam aparecer, na mesma ordem, no original; então o texto
    obtido vira uma regex (literais escapados + um grupo por placeholder) casada contra
    o original inteiro. Se isso falhar (o sistema alterou outra coisa no texto), usa
    difflib como alternativa.

    Limitação: com placeholders vizinhos ("[ENDEREÇO], [LOCAL]" vindo de
    "Rua X, 50, São Paulo") o texto obtido não diz por qual vírgula o corte foi feito.
    Os caracteres sensíveis ocultados são os mesmos nas duas leituras; muda só qual
    separador é considerado texto literal e qual placeholder "comeu" cada pedaço.
    """

    def align(self, original: str, anonymized: str, placeholder_re: re.Pattern) -> tuple[list[Span], str]:
        marks = list(placeholder_re.finditer(anonymized))
        if not marks:
            return [], "exact" if anonymized == original else "diff"
        spans = self._by_regex(original, anonymized, marks)
        if spans is not None:
            return spans, "regex"
        return self._by_diff(original, anonymized, marks), "diff"

    @staticmethod
    def _by_regex(original: str, anonymized: str, marks) -> list[Span] | None:
        parts, pos = [], 0
        for m in marks:
            parts.append(re.escape(anonymized[pos:m.start()]))
            parts.append("(.+?)")
            pos = m.end()
        parts.append(re.escape(anonymized[pos:]))
        try:
            match = re.fullmatch("".join(parts), original, re.DOTALL)
        except (re.error, RecursionError):
            return None
        if not match:
            return None
        return [Span(match.start(i), match.end(i), m.group(1)) for i, m in enumerate(marks, 1)]

    @staticmethod
    def _by_diff(original: str, anonymized: str, marks) -> list[Span]:
        sm = difflib.SequenceMatcher(None, original, anonymized, autojunk=False)
        spans = []
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op in ("replace", "delete") and i2 > i1:
                label = next((m.group(1) for m in marks if m.start() < max(j2, j1 + 1) and m.end() > j1), "?")
                spans.append(Span(i1, i2, label))
        return spans


# --------------------------------------------------------------------------- #
# Métricas
# --------------------------------------------------------------------------- #
class Scorer:
    def __init__(self, threshold: float = 0.8):
        self.threshold = threshold

    @staticmethod
    def _chars(text: str, start: int, end: int) -> set[int]:
        return {i for i in range(max(0, start), min(end, len(text))) if not text[i].isspace()}

    def score_row(self, sample: Sample, obtained: str, replaced: list[Span], method: str,
                  scope: CategoryScope) -> dict:
        text = sample.text
        all_gold = [g for g in (strip_span(text, s) for s in sample.gold) if g]
        gold = [g for g in all_gold if scope.counts(g.label)]
        ignored = [g for g in all_gold if not scope.counts(g.label)]
        replaced = [r for r in (strip_span(text, s) for s in replaced) if r]
        ignored_chars: set[int] = set()
        for g in ignored:
            ignored_chars |= self._chars(text, g.start, g.end)

        hidden: set[int] = set()
        for r in replaced:
            hidden |= self._chars(text, r.start, r.end)
        gold_chars: set[int] = set()

        entities, leaked = [], []
        for g in gold:
            chars = self._chars(text, g.start, g.end)
            gold_chars |= chars
            cov = len(chars & hidden) / len(chars)
            under = [r.label for r in replaced if r.start < g.end and r.end > g.start]
            ent = {"text": text[g.start:g.end], "label": g.label, "category": scope.category(g.label),
                   "start": g.start, "end": g.end,
                   "coverage": round(cov, 4), "protected": cov >= self.threshold, "placeholders": under}
            entities.append(ent)
            if not ent["protected"]:
                leaked.append(ent)

        # placeholder sobre entidade fora do escopo: dado pessoal de verdade, mas não avaliado
        placeholders, extra = [], []
        for r in replaced:
            chars = self._chars(text, r.start, r.end)
            if chars & gold_chars:
                status = "gold"
            elif chars & ignored_chars:
                status = "out_of_scope"
            else:
                status = "extra"
            p = {"placeholder": f"[{r.label}]", "replaced_text": text[r.start:r.end],
                 "start": r.start, "end": r.end, "status": status}
            placeholders.append(p)
            if status == "extra":
                extra.append(p)

        in_scope = [r for r, p in zip(replaced, placeholders) if p["status"] != "out_of_scope"]
        exact = merge_spans(text, gold) == merge_spans(text, in_scope)
        return {
            "id": sample.id,
            "correct": not leaked,
            "exact": exact,
            "text": text,
            "expected": apply_placeholders(text, gold, gold_placeholder),
            "obtained": obtained,
            "alignment": method,
            "leaked": leaked,
            "extra_placeholders": extra,
            "entities": entities,
            "ignored_entities": [{"text": text[g.start:g.end], "label": g.label,
                                  "category": scope.category(g.label)} for g in ignored],
            "placeholders": placeholders,
            "_counts": {"gold_chars": len(gold_chars), "hidden_chars": len(hidden - ignored_chars),
                        "hit_chars": len(gold_chars & hidden)},
        }

    @staticmethod
    def _by(ents: list[dict], key: str) -> dict:
        acc: dict[str, list[int]] = {}
        for e in ents:
            v = acc.setdefault(str(e[key]), [0, 0])
            v[0] += 1
            v[1] += e["protected"]
        return {k: {"total": v[0], "protected": v[1], "recall": round(v[1] / v[0], 4)}
                for k, v in sorted(acc.items(), key=lambda kv: -kv[1][0])}

    def aggregate(self, rows: list[dict]) -> dict:
        r = lambda x: round(x, 4)  # noqa: E731
        n = len(rows)
        n_ok = sum(x["correct"] for x in rows)
        n_exact = sum(x["exact"] for x in rows)
        ents = [e for x in rows for e in x["entities"]]
        phs = [p for x in rows for p in x["placeholders"] if p["status"] != "out_of_scope"]
        gold = sum(x["_counts"]["gold_chars"] for x in rows)
        hidden = sum(x["_counts"]["hidden_chars"] for x in rows)
        hit = sum(x["_counts"]["hit_chars"] for x in rows)
        cov, prec = hit / max(1, gold), hit / max(1, hidden)

        by_label: dict[str, list[int]] = {}
        for e in ents:
            v = by_label.setdefault(e["label"], [0, 0])
            v[0] += 1
            v[1] += e["protected"]

        return {
            "rows_total": n,
            "rows_correct": n_ok,
            "rows_correct_rate": r(n_ok / max(1, n)),
            "rows_exact": n_exact,
            "rows_exact_rate": r(n_exact / max(1, n)),
            "rows_without_entities": sum(not x["entities"] for x in rows),
            "entities_ignored": sum(len(x["ignored_entities"]) for x in rows),
            "entities_total": len(ents),
            "entities_protected": sum(e["protected"] for e in ents),
            "entity_recall": r(sum(e["protected"] for e in ents) / max(1, len(ents))),
            "placeholders_total": len(phs),
            "placeholders_on_gold": sum(p["status"] == "gold" for p in phs),
            "placeholder_precision": r(sum(p["status"] == "gold" for p in phs) / max(1, len(phs))),
            "char_coverage": r(cov),
            "char_precision": r(prec),
            "alignment_methods": {m: sum(x["alignment"] == m for x in rows)
                                  for m in sorted({x["alignment"] for x in rows})},
            "by_category": self._by(ents, "category"),
            "by_label": {k: {"total": v[0], "protected": v[1], "recall": r(v[1] / v[0])}
                         for k, v in sorted(by_label.items(), key=lambda kv: -kv[1][0])},
        }


# --------------------------------------------------------------------------- #
# Execução
# --------------------------------------------------------------------------- #
class BenchmarkRunner:
    def __init__(self, system: AnonymizerSystem, scorer: Scorer, aligner: PlaceholderAligner | None = None,
                 output_dir: Path = RESULTS_DIR, only_failures: bool = False, all_categories: bool = False):
        self.system = system
        self.scorer = scorer
        self.aligner = aligner or PlaceholderAligner()
        self.output_dir = Path(output_dir)
        self.only_failures = only_failures
        self.all_categories = all_categories

    def scope_for(self, dataset: BenchmarkDataset) -> CategoryScope:
        supported = None if self.all_categories else self.system.supported_categories()
        return CategoryScope(dataset.label_map, supported)

    def run(self, dataset: BenchmarkDataset) -> tuple[dict, Path]:
        samples = dataset.load()
        scope = self.scope_for(dataset)
        scope_info = scope.describe(samples)
        n_counted = sum(v["entities"] for v in scope_info["counted_labels"].values())
        n_ignored = sum(v["entities"] for v in scope_info["ignored_labels"].values())
        print(f"[{dataset.name}] {len(samples)} linhas, {n_counted} entidades avaliadas"
              f" ({n_ignored} fora do escopo do sistema)")
        if scope_info["ignored_labels"]:
            print("  ignorados: " + ", ".join(scope_info["ignored_labels"]))

        rows, errors = [], []
        t0 = time.perf_counter()
        for i, s in enumerate(samples, 1):
            try:
                obtained = self.system.anonymize(s)
            except Exception as exc:  # noqa: BLE001  — um texto com erro não derruba o benchmark
                errors.append({"id": s.id, "error": f"{type(exc).__name__}: {exc}"})
                obtained = s.text
            replaced, method = self.aligner.align(s.text, obtained, self.system.placeholder_re)
            rows.append(self.scorer.score_row(s, obtained, replaced, method, scope))
            if i % 25 == 0 or i == len(samples):
                print(f"\r  {i}/{len(samples)}", end="", flush=True)
        elapsed = time.perf_counter() - t0
        print()

        metrics = self.scorer.aggregate(rows)
        for x in rows:
            x.pop("_counts")
        report = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "main_metric": "rows_correct_rate",
            "main_metric_explained": (
                "fração de linhas em que todas as entidades do gabarito dentro do escopo do sistema "
                f"ficaram sob um placeholder (pelo menos {int(self.scorer.threshold * 100)}% dos caracteres)"),
            "threshold": self.scorer.threshold,
            "dataset": dataset.describe(),
            "system": self.system.describe(),
            "scope": scope_info,
            "environment": {"python": platform.python_version(), "system": platform.platform()},
            "timing": {"total_seconds": round(elapsed, 2),
                       "mean_ms_per_row": round(elapsed / max(1, len(samples)) * 1000, 1)},
            "metrics": metrics,
            "errors": errors,
            "rows": [x for x in rows if not (self.only_failures and x["correct"] and x["exact"])],
        }

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        out = self.output_dir / f"{dataset.name}__{self.system.name}__{stamp}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report, out


# --------------------------------------------------------------------------- #
# Registros: adicione novas bases/sistemas aqui
# --------------------------------------------------------------------------- #
GLINER_DIR = DATA_DIR / "gliner-opf-ptbr-pii-bench-v1 "  # o nome da pasta termina com espaço

DATASETS: dict[str, Callable[[int | None, int], BenchmarkDataset]] = {
    "gliner-opf-ptbr-full": lambda limit, offset: GlinerOpfPtbrDataset(
        GLINER_DIR / "dataset.csv", limit, "gliner-opf-ptbr-full", offset),
}

SYSTEMS: dict[str, Callable[[argparse.Namespace], AnonymizerSystem]] = {
    "engine": lambda a: EngineAnonymizer({"transformers": a.transformers, "gliner": a.gliner}),
    "dataset-pred": lambda _: DatasetPredictionsSystem(),
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", action="append", choices=list(DATASETS),
                    help="base(s) a avaliar; repita a opção para várias (padrão: gliner-opf-ptbr)")
    ap.add_argument("--system", default="engine", choices=list(SYSTEMS))
    ap.add_argument("--limit", type=int, help="máximo de linhas por base")
    ap.add_argument("--offset", type=int, default=0, help="pula as primeiras N linhas de cada base")
    ap.add_argument("--threshold", type=float, default=0.8,
                    help="fração mínima dos caracteres de cada entidade que precisa ficar sob placeholder")
    ap.add_argument("--output-dir", default=str(RESULTS_DIR))
    ap.add_argument("--only-failures", action="store_true", help="grava no JSON só as linhas com erro")
    ap.add_argument("--all-categories", action="store_true",
                    help="conta todas as entidades do gabarito, inclusive as que o sistema não cobre")
    ap.add_argument("--transformers", action="store_true", help="engine: liga o detector BERT")
    ap.add_argument("--gliner", action="store_true", help="engine: liga o detector GLiNER")
    args = ap.parse_args()

    system = SYSTEMS[args.system](args)
    print(f"Carregando sistema '{system.name}'…")
    system.setup()
    runner = BenchmarkRunner(system, Scorer(args.threshold), output_dir=Path(args.output_dir),
                             only_failures=args.only_failures, all_categories=args.all_categories)

    for name in args.dataset or ["gliner-opf-ptbr-full"]:
        report, out = runner.run(DATASETS[name](args.limit, args.offset))
        m = report["metrics"]
        print(f"  linhas corretas:        {m['rows_correct']}/{m['rows_total']} ({m['rows_correct_rate']:.1%})")
        print(f"  linhas exatas:          {m['rows_exact']}/{m['rows_total']} ({m['rows_exact_rate']:.1%})")
        print(f"  entidades ocultadas:    {m['entities_protected']}/{m['entities_total']} ({m['entity_recall']:.1%})")
        print(f"  placeholders no gold:   {m['placeholders_on_gold']}/{m['placeholders_total']}"
              f" ({m['placeholder_precision']:.1%})")
        for cat, v in m["by_category"].items():
            print(f"    {cat:<22} {v['protected']:>6}/{v['total']:<6} ({v['recall']:.1%})")
        print(f"  salvo em: {out}")


if __name__ == "__main__":
    main()
