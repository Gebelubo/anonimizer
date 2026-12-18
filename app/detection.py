"""
Personal-data detectors and the combiner that merges them.

Every detector is independent and returns a list of `Entity`, so each one can be
evaluated alone and in any combination (see evaluation/evaluate.py).

Always available (100% offline, no extra download):
  patterns        Brazilian documents (br_documents.py: regex + brutils check digits)
                  plus Presidio recognizers for e-mail, URL, IP, credit card, IBAN, dates
  context         Portuguese language cues: "meu nome é …", "moro em …", "Rua … 123", "Dr. …"
  gazetteer       IBGE lists: 18k first names, 5,570 municipalities, states, surnames
  spacy           spaCy statistical NER (pt_core_news_lg)
  spacy_truecase  the same spaCy model run on a copy of the text where known names and
                  cities written in lowercase get an initial capital

Optional (offline after a one-time model download, see config.json):
  transformers    a BERT model fine-tuned for Portuguese NER (Hugging Face transformers)
  gliner          GLiNER zero-shot PII model
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"

NER_TYPES = {"PERSON", "LOCATION", "ADDRESS", "ORGANIZATION"}


@dataclass
class Entity:
    start: int
    end: int
    entity_type: str
    score: float
    source: str

    def __repr__(self):
        return f"{self.entity_type}[{self.start}:{self.end}]{self.score:.2f}@{self.source}"


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #
def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


@lru_cache(maxsize=65536)
def norm(s: str) -> str:
    return strip_accents(s).lower()


# words (hyphen/apostrophe inside, except a trailing "-CE"/"-SP" state code) or numbers
TOKEN_RE = re.compile(r"[^\W\d_]+(?:[-'’](?![A-Z]{2}\b)[^\W\d_]+)*|\d+", re.UNICODE)


@dataclass
class Token:
    start: int
    end: int
    text: str
    n: str  # normalized: lowercase, no accents
    cap: bool  # starts with an uppercase letter
    sentence_start: bool


_SKIP_BEFORE = set(" \t\"'“”‘’(«-–—*")
_SENTENCE_END = set(".!?\n:;•")


def tokenize(text: str) -> list[Token]:
    """Tokens of `text`. Cached: several detectors tokenize the same page."""
    return list(_tokenize_cached(text))


@lru_cache(maxsize=32)
def _tokenize_cached(text: str) -> tuple[Token, ...]:
    tokens = []
    for m in TOKEN_RE.finditer(text):
        s = m.group()
        j = m.start() - 1
        while j >= 0 and text[j] in _SKIP_BEFORE:  # walk back over spaces and quotes
            j -= 1
        first = j < 0 or text[j] in _SENTENCE_END
        tokens.append(Token(m.start(), m.end(), s, norm(s), s[0].isupper(), first))
    return tuple(tokens)


def only_space_between(text: str, a: Token, b: Token) -> bool:
    return text[a.end : b.start].strip(" \t") == ""


# --------------------------------------------------------------------------- #
# Word lists
# --------------------------------------------------------------------------- #
CONNECTORS = {"de", "da", "do", "das", "dos", "e", "d"}
NAME_CONNECTORS = {"de", "da", "do", "das", "dos"}

# First names that are also everyday words: they need extra evidence
AMBIGUOUS_NAMES = {norm(x) for x in (
    "rosa vitoria gloria clara luz socorro santa divina divino aurora graca flora linda "
    "perola estrela celeste esperanca fe paz norma salvador iris bento natalina natalino "
    "expedito messias leia diva amaro magno margarida violeta hortensia dalia jasmim "
    "cristal safira rubi jade esmeralda mel lua sol flor bela branca ventura mercedes "
    "constancia prudencia felicidade alegria piedade conceicao assuncao consolacao penha "
    "neves dores pureza candida serena domingos angelica carmelita jurema mariano rose "
    "jesus santos cruz justino prazeres purificacao natal lourdes fatima glorinha feliz"
).split()}

SURNAMES = {norm(x) for x in """
silva santos oliveira souza sousa rodrigues ferreira alves pereira lima gomes costa ribeiro
martins carvalho almeida lopes soares fernandes vieira barbosa rocha dias nascimento andrade
moreira nunes marques machado mendes freitas cardoso ramos goncalves santana teixeira araujo
cavalcanti cavalcante melo mello moura correia batista campos monteiro azevedo bezerra
siqueira castro pinto reis farias fonseca brito borges coelho cunha medeiros miranda
aguiar xavier barros nogueira guimaraes queiroz rezende resende tavares macedo pinheiro
sales sampaio peixoto leite matos mattos amaral vasconcelos viana franco duarte jesus
neves cruz moraes morais braga freire porto pacheco paiva prado magalhaes rangel lacerda
mesquita damasceno holanda hollanda bastos figueiredo serra sobrinho filho neto junior
albuquerque arruda assis bandeira bittencourt brandao caldas camargo carneiro carvalhal
chaves dantas diniz esteves estevam falcao feitosa fontes frota galvao garcia girao goes
guerra leal leao lemos lins lobo lucena maia malta mariano mascarenhas meireles
menezes montenegro mota motta muniz nobrega novais oliva ortiz pires pontes quintela
rabelo reboucas rios sa sena serpa simoes toledo torres uchoa valente valenca
vargas vaz veloso ventura vidal vilela wanderley rego regis maciel mendonca
mourao nobre parente pimentel pinho quaresma saraiva severo tome trindade sardinha
""".split()}

LOCATION_PREPS = {"em", "para", "pra", "ate", "no", "na", "de", "do", "da", "rumo"}
STRONG_LOCATION_PREPS = {"em", "para", "pra", "ate"}
TITLES = {"sr", "sra", "srta", "dr", "dra", "prof", "profa", "dom", "dona", "seu", "senhor", "senhora",
          "doutor", "doutora", "professor", "professora"}
# words that sit next to a piece of data but are not part of it
NOT_DATA = TITLES | {"cpf", "cnpj", "rg", "cep", "tel", "cel", "email", "prezado", "prezada", "paciente",
                     "cliente", "bairro", "municipio", "cidade", "estado", "distrito", "rua", "avenida",
                     "endereco", "nome", "deus"}
ADDRESS_WORDS = {"rua", "avenida", "endereco", "bairro"}
GENERIC_PLACE_WORDS = {"bairro", "municipio", "cidade", "estado", "distrito", "interior", "regiao", "zona",
                       "capital", "sitio", "fazenda", "casa", "apartamento", "predio", "condominio"}
NOT_A_PERSON = {"deus", "senhor", "jesus cristo", "nossa senhora", "espirito santo"}

# Words that are never personal data on their own, even when capitalized: greetings,
# interjections, verbs that open a sentence, holidays. spaCy often tags them as PER/ORG.
NEVER_ENTITY = {norm(x) for x in (
    "oi olá ola opa eai e aí alô alo bom dia boa tarde boa noite prezado prezada prezados caro cara "
    "bora vamos valeu obrigado obrigada abraço abraços beijo beijos atenciosamente att "
    "declaro informo solicito venho confirmo autorizo certifico atesto requeiro segue anexo "
    "páscoa carnaval réveillon reveillon ano novo dia das mães dia dos pais finados "
    "covid pix whatsapp instagram facebook tiktok youtube google amazon "
    "tais nascimento paixão saúde remédios cpfs brasil".split()
)} | {"bom dia", "boa tarde", "boa noite", "ano novo", "dia das maes", "dia dos pais", "virgem maria",
      "recursos humanos", "departamento de atendimento", "de nascimento", "data de nascimento"}

# Public bodies, parties, document names and big clubs: names of organizations everyone
# knows, not data about a person. Hiding them only removes context from the text.
PUBLIC_ENTITIES = {norm(x) for x in (
    # document names (the word, not the number)
    "cpf", "rg", "cnh", "pis", "pasep", "nis", "nit", "cep", "cnpj", "ctps", "cns", "cid", "cid-10", "cid-9",
    # public bodies and services
    "sus", "inss", "ibge", "receita federal", "detran", "stf", "stj", "tse", "tre", "trt", "tst",
    "ministério público", "ministério da saúde", "polícia federal", "polícia militar", "polícia civil",
    "defensoria pública", "caixa econômica federal", "banco do brasil", "petrobras", "correios",
    "anvisa", "anatel", "procon", "senado", "senado federal", "câmara dos deputados", "congresso nacional",
    "governo federal", "prefeitura", "planalto", "itamaraty", "onu", "oms", "unesco", "fifa", "cbf",
    "enem", "fies", "prouni", "bolsa família", "fgts", "mei", "cut", "une", "mst",
    # political parties
    # ("PR" is also Paraná; "Novo", "Rede", "Dem" are common words: not listed)
    "pt", "psdb", "mdb", "pmdb", "pl", "psol", "pdt", "psb", "pp", "psd",
    "pcdob", "pc do b", "pcb", "pstu", "republicanos", "união brasil", "ptb", "pv", "psl", "pmn", "pco",
    # big football clubs (only names that are not also a person, a place or a common word)
    "flamengo", "corinthians", "palmeiras", "são paulo fc", "santos fc", "vasco da gama",
    "fluminense", "botafogo", "grêmio", "cruzeiro", "atlético mineiro", "náutico",
    "athletico paranaense", "coritiba", "atlético goianiense", "paysandu", "chapecoense",
)}

_STOPWORDS = None


def stopwords():
    global _STOPWORDS
    if _STOPWORDS is None:
        from spacy.lang.pt.stop_words import STOP_WORDS

        extra = ("moro trabalho tenho estou sou nasci vou fui estava gosto quero preciso aqui ola oi "
                 "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro "
                 "dezembro segunda terca quarta quinta sexta sabado domingo").split()
        _STOPWORDS = {norm(w) for w in STOP_WORDS} | set(extra)
        _STOPWORDS -= {"sao", "nova", "tais", "bom", "boa"}  # parts of city and person names
    return _STOPWORDS


@lru_cache(maxsize=1)
def resources():
    first_names = {}
    for line in (DATA_DIR / "first_names.tsv").read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        name, freq, common = line.split("\t")
        first_names[name] = (int(freq), common == "1")

    places = {}  # tuple of normalized tokens -> (kind, is_common_word, accented lowercase tokens)
    for filename, kind in (("municipalities.tsv", "city"), ("states.tsv", "state")):
        for line in (DATA_DIR / filename).read_text(encoding="utf-8").splitlines():
            if line.startswith("#") or not line.strip():
                continue
            cols = line.split("\t")
            name = cols[0]
            common = len(cols) >= 4 and cols[3] == "1"
            key = tuple(t.group() for t in TOKEN_RE.finditer(norm(name)))
            accented = tuple(t.group() for t in TOKEN_RE.finditer(name.lower()))
            places[key] = (kind, common, accented)
    ufs = set()
    for line in (DATA_DIR / "states.tsv").read_text(encoding="utf-8").splitlines():
        if not line.startswith("#") and line.strip():
            ufs.add(line.split("\t")[1])
    by_first_token: dict[str, list[tuple]] = {}
    for key in places:
        by_first_token.setdefault(key[0], []).append(key)
    for k in by_first_token:
        by_first_token[k].sort(key=len, reverse=True)
    return first_names, places, by_first_token, ufs


def name_strength(n: str) -> str | None:
    """'strong' (clearly a name), 'weak' (name that is also a common word) or None."""
    first_names = resources()[0]
    if n not in first_names:
        return None
    freq, common = first_names[n]
    if n in AMBIGUOUS_NAMES:
        return "weak"
    if freq >= 20000 or not common:
        return "strong"
    return "weak"


def is_surname(n: str) -> bool:
    return n in SURNAMES


def place_at(tokens: list[Token], i: int):
    """Longest city/state name starting at token i. Returns (end_exclusive, kind, is_common)."""
    _, places, by_first_token, _ = resources()
    for key in by_first_token.get(tokens[i].n, ()):
        k = len(key)
        if i + k <= len(tokens) and tuple(t.n for t in tokens[i : i + k]) == key:
            kind, common, accented = places[key]
            # an accented spelling must match the accent ("março" is not Marco-CE);
            # text typed with no accents at all ("sao paulo") is accepted
            for t, a in zip(tokens[i : i + k], accented):
                low = t.text.lower()
                if low != t.n and low != a:
                    break
            else:
                return i + k, kind, common
    return None


UF_SUFFIX = re.compile(r"^\s*(?:[-/,]|\(|\s-\s)\s*([A-Z]{2})\)?(?![\w])")


def extend_with_uf(text: str, end: int) -> int:
    m = UF_SUFFIX.match(text[end : end + 8])
    if m and m.group(1) in resources()[3]:
        return end + m.end()
    return end


# --------------------------------------------------------------------------- #
# Detector: spaCy
# --------------------------------------------------------------------------- #
SPACY_LABELS = {"PER": "PERSON", "LOC": "LOCATION", "ORG": "ORGANIZATION"}


def _spacy_entities(doc, source):
    out = []
    for e in doc.ents:
        etype = SPACY_LABELS.get(e.label_)
        if not etype:
            continue
        if not any(t.pos_ == "PROPN" for t in e):  # e.g. "Nasci" at the start of a sentence
            continue
        if not any(c.isupper() for c in e.text):  # e.g. "oi" tagged as an organization
            continue
        if norm(e.text) in NOT_A_PERSON or norm(e.text).rstrip(".") in TITLES:
            continue
        if etype in ("PERSON", "LOCATION") and any(c.isdigit() for c in e.text):
            continue  # "COVID-19", "Windows 11": not a person or a place
        start, end = e.start_char, e.end_char
        if "\n" in e.text:  # an entity does not cross lines (e-mail signatures)
            end = start + e.text.index("\n")
        out.append(Entity(start, end, etype, 0.45 if etype == "ORGANIZATION" else 0.6, source))
    return out


class SpacyDetector:
    name = "spacy"

    def __init__(self, nlp):
        self.nlp = nlp

    def detect(self, text, doc=None):
        return _spacy_entities(doc if doc is not None else self.nlp(text), self.name)


class SpacyTruecaseDetector:
    """spaCy relies heavily on capital letters. Known names and cities written in
    lowercase get an initial capital in a copy of the text (same offsets)."""

    name = "spacy_truecase"

    def __init__(self, nlp):
        self.nlp = nlp

    def detect(self, text, doc=None):
        chars = list(text)
        tokens = tokenize(text)
        changed = False
        i = 0
        while i < len(tokens):
            t = tokens[i]
            place = place_at(tokens, i)
            if place and not t.cap:
                end, _, common = place
                if not common or (end - i) > 1 or (i > 0 and tokens[i - 1].n in STRONG_LOCATION_PREPS):
                    for tt in tokens[i:end]:
                        if tt.n not in CONNECTORS:
                            chars[tt.start] = chars[tt.start].upper()
                            changed = True
                    i = end
                    continue
            if not t.cap and (name_strength(t.n) == "strong" or (
                    is_surname(t.n) and i > 0 and name_strength(tokens[i - 1].n)
                    and only_space_between(text, tokens[i - 1], t))):
                chars[t.start] = chars[t.start].upper()
                changed = True
            i += 1
        if not changed:
            return []
        # Only the sentences that actually changed are analysed again (much cheaper on long
        # texts such as PDF pages, where most sentences have nothing to fix).
        fixed = "".join(chars)
        windows = _changed_windows(text, fixed)
        out = []
        for (a, b), doc in zip(windows, self.nlp.pipe(fixed[a:b] for a, b in windows)):
            for e in _spacy_entities(doc, self.name):
                out.append(Entity(a + e.start, a + e.end, e.entity_type, e.score, e.source))
        return out


_BOUNDARY = re.compile(r"[.!?;]\s|\n")


def _changed_windows(original: str, fixed: str, max_len: int = 400):
    """Sentence-sized windows around every position where `fixed` differs from `original`."""
    diffs = [i for i, (a, b) in enumerate(zip(original, fixed)) if a != b]
    windows: list[list[int]] = []
    for i in diffs:
        if windows and i < windows[-1][1]:
            continue
        left = max(0, i - max_len // 2)
        starts = [m.end() for m in _BOUNDARY.finditer(original, left, i)]
        a = starts[-1] if starts else left
        m = _BOUNDARY.search(original, i, min(len(original), i + max_len // 2))
        b = m.end() if m else min(len(original), i + max_len // 2)
        if windows and a <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], b)
        else:
            windows.append([a, b])
    return [(a, b) for a, b in windows]


# --------------------------------------------------------------------------- #
# Detector: fixed formats (Brazilian documents + Presidio recognizers)
# --------------------------------------------------------------------------- #
class PatternDetector:
    name = "patterns"

    PRESIDIO_TYPES = {
        "EMAIL_ADDRESS": "EMAIL", "CREDIT_CARD": "CREDIT_CARD", "IBAN_CODE": "IBAN",
        "IP_ADDRESS": "IP", "URL": "URL", "DATE_TIME": "DATE",
    }

    def __init__(self, analyzer):
        self.analyzer = analyzer

    def detect(self, text, artifacts=None):
        import br_documents

        out = [Entity(m.start, m.end, m.entity_type, m.score, self.name) for m in br_documents.find(text)]
        results = self.analyzer.analyze(
            text=text, language="pt", score_threshold=0.35,
            entities=list(self.PRESIDIO_TYPES), nlp_artifacts=artifacts,
        )
        for r in results:
            out.append(Entity(r.start, r.end, self.PRESIDIO_TYPES[r.entity_type], max(r.score, 0.5), self.name))
        return out


# --------------------------------------------------------------------------- #
# Detector: context rules
# --------------------------------------------------------------------------- #
def _alt(words):
    return r"(?:" + "|".join(words) + r")"


STRONG_PERSON_CUES = re.compile(
    r"\b" + _alt([
        r"meu\s+nome\s+(?:é|e|eh)", r"me\s+chamo", r"chamo-me", r"nome\s+completo\s*:?",
        r"nome\s*:", r"meu\s+nome\s+completo\s+(?:é|e)", r"(?:o|a)\s+nome\s+dele\s+(?:é|e)",
        r"(?:o|a)\s+nome\s+dela\s+(?:é|e)", r"assinad[oa]\s*:?", r"atenciosamente\s*,?",
        r"att\.?\s*,?", r"abraços\s*,?", r"paciente\s*:", r"cliente\s*:", r"responsável\s*:",
        r"requerente\s*:", r"autor\s*:", r"réu\s*:", r"testemunha\s*:", r"contato\s*:",
    ]) + r"\s*", re.IGNORECASE)

# a title or a greeting followed by a capitalized word: that word is a name, even when it is
# also a city ("Sr. Vitória") or not in any list ("Oi Jalise Balcervi")
TITLE_PERSON_CUES = re.compile(
    r"(?:\b" + _alt([
        r"sr\.?", r"sra\.?", r"srta\.?", r"senhor", r"senhora", r"dona", r"dr\.?", r"dra\.?",
        r"doutor", r"doutora", r"prof\.?", r"profa\.?", r"professor", r"professora",
    ]) + r"|(?:^|(?<=[\n.!?]))\s*" + _alt([
        r"oi", r"olá", r"ola", r"e\s+aí", r"e\s+ai", r"eai", r"fala", r"alô", r"bom\s+dia", r"boa\s+tarde",
        r"boa\s+noite", r"prezad[oa]", r"car[oa]", r"querid[oa]", r"hey", r"hello", r"hi",
    ]) + r"\s*,?)\s+", re.IGNORECASE)

WEAK_PERSON_CUES = re.compile(
    r"\b" + _alt([
        r"seu",
        r"eu\s+sou\s+(?:o|a)", r"sou\s+(?:o|a)", r"chamad[oa]", r"conhecid[oa]\s+como",
        r"filh[oa]\s+de", r"esposa", r"esposo", r"marido", r"mulher", r"namorad[oa]",
        r"irmã", r"irmão", r"pai", r"mãe", r"avó", r"avô", r"tia", r"tio", r"prim[oa]",
        r"amig[oa]", r"colega", r"chefe",
    ]) + r"\s+", re.IGNORECASE)

# generic cues only count when the next word is a known first name
GENERIC_PERSON_CUES = re.compile(
    r"\b" + _alt([
        r"falei\s+com(?:\s+[oa])?", r"conversei\s+com(?:\s+[oa])?", r"liguei\s+(?:para|pra)(?:\s+[oa])?",
        r"com\s+[oa]", r"(?:para|pra)\s+[oa]", r"pel[oa]", r"d[oa]", r"[oa]", r"e",
        r"encontrei(?:\s+[oa])?", r"vi\s+[oa]", r"conheci(?:\s+[oa])?", r"segundo", r"disse",
    ]) + r"\s+", re.IGNORECASE)

LOCATION_CUES = re.compile(
    r"\b" + _alt([
        r"moro\s+(?:em|no|na)", r"morei\s+(?:em|no|na)", r"mora\s+(?:em|no|na)",
        r"moramos\s+(?:em|no|na)", r"resido\s+(?:em|no|na)", r"reside\s+(?:em|no|na)",
        r"residente\s+(?:em|no|na)", r"domiciliad[oa]\s+(?:em|no|na)", r"nasci\s+(?:em|no|na)",
        r"nascid[oa]\s+(?:em|no|na)", r"natural\s+(?:de|do|da)", r"cidade\s+(?:de|do|da)",
        r"município\s+(?:de|do|da)", r"estado\s+(?:de|do|da)", r"vim\s+(?:de|do|da)",
        r"sou\s+(?:de|do|da)", r"mudei\s+(?:para|pra)", r"mudamos\s+(?:para|pra)",
        r"bairro(?:\s+(?:de|do|da))?", r"cidade\s*:", r"naturalidade\s*:", r"local\s+de\s+nascimento\s*:",
        r"(?:fui|vou|vamos|fomos|viajei|viajou|viajamos|voltei|voltou|cheguei|chegou|chegaram|"
        r"chegamos|mudou|mudaram)\s+(?:a|à|ao|para|pra|pro|até|de|do|da|em)",
        r"estive\s+em", r"estou\s+em", r"tô\s+em", r"to\s+em", r"passei\s+(?:por|em)",
        r"morador[a]?\s+(?:de|do|da)", r"sediad[oa]\s+em", r"localizad[oa]\s+em",
    ]) + r"\s+", re.IGNORECASE)

VOCATIVE = re.compile(r"(?:^|[.!?\n]\s*)([A-ZÀ-Ú][a-zà-ú]+)\s*,\s+(?=[a-zà-ú])")

STREET = re.compile(
    r"\b(?:rua|r\.|avenida|av\.?|travessa|tv\.|alameda|al\.|praça|pça\.?|rodovia|estrada|"
    r"largo|beco|viela|vila|conjunto|cj\.?|quadra|qd\.?|sítio|fazenda|loteamento)\s+"
    r"(?:[^\W\d_][\w.'’-]*\s*){1,7}?"
    r"(?:,?\s*(?:n[º°o.]?\s*|número\s*|casa\s+)?\d{1,6}[a-zA-Z]?\b(?![.,-]\d)"
    r"(?:\s*[,-]?\s*(?:apto\.?|apartamento|ap\.?|casa|bloco|bl\.?|sala|lote|andar|torre)\s*[\w-]+)*"
    r"(?:\s*,?\s*(?:s/n|s\.\s?n\.|sem\s+n[uú]mero)\b)?)",
    re.IGNORECASE,
)
STREET_NO_NUMBER = re.compile(
    r"\b(?:Rua|R\.|Avenida|Av\.?|Travessa|Alameda|Praça|Rodovia|Estrada|Largo|Via)\s+"
    r"(?:(?:d[aoe]s?|e)\s+)?[A-ZÀ-Ú][\w'’-]*(?:\s+(?:(?:d[aoe]s?|e)\s+)?[A-ZÀ-Ú0-9][\w'’-]*)*"
    # "Rua X, s/n" / "Rua X, sem número" / "Rua X, casa 12" / "Via X, 7148"
    r"(?:\s*,?\s*(?:[Ss]/[Nn]\b|[Ss]\.\s?[Nn]\.|sem\s+n[uú]mero\b|casa\s+\d{1,6}\b|"
    r"(?:n[º°o.]\s*)?\d{1,6}[a-zA-Z]?\b(?![.,-]\d)))?"
)
# neighborhood right after an address: "Rua X, 120, Centro," / "Rua X, s/n, Vila Nova."
NEIGHBORHOOD_AFTER = re.compile(
    r"\s*[,–-]\s*((?:Bairro\s+)?[A-ZÀ-Ú][\wà-ú'’-]*(?:\s+(?:d[aoe]s?\s+)?[A-ZÀ-Ú][\wà-ú'’-]*){0,3})"
    r"(?=\s*(?:[,.;)\n]|$|\s-\s))"
)
# state abbreviations standing alone: "de SP", "em GO", "4121, PR", "Campinas/SP"
UF_ALONE = re.compile(
    r"(?:\b(?:de|em|do|da|no|na|para|pra|ao|à|ate|até|estado|UF:?)\s+|,\s*|/\s*|\s-\s)([A-Z]{2})(?![\w-])"
)
# "no Centro", "do Centro": the neighborhood every city has
CENTRO = re.compile(r"\b(?:no|do|ao|pelo|bairro)\s+(Centro)\b(?!\s+[a-zà-ú])")
COMPANY_SUFFIX = re.compile(
    r"\b(?:[A-ZÀ-Ú0-9][\w&'’.-]*\s+){0,5}?[A-ZÀ-Ú0-9][\w&'’.-]*\s+"
    r"(?:Ltda\.?|LTDA\.?|S\.?/?A\.?|EIRELI|Eireli|ME|EPP|Inc\.?|Corp\.?|Cia\.?)(?!\w)"
)
_CAPITALIZED_CHAIN = r"[A-ZÀ-Ú0-9][\w&'’-]*(?:\s+(?:d[aoe]s?\s+|e\s+)?[A-ZÀ-Ú0-9][\w&'’-]*)*"
ORG_CUE = re.compile(
    r"\b(?:empresa|trabalho\s+n[ao]|trabalha\s+n[ao]|funcionári[oa]\s+d[ao])\s+"
    r"((?:d[aoe]s?\s+)?" + _CAPITALIZED_CHAIN + r")"
)
ORG_NAME = re.compile(
    r"\b(?:Clínica|Hospital|Colégio|Escola|Universidade|Faculdade|Instituto|Banco|Igreja|Padaria|"
    r"Farmácia|Drogaria|Supermercado|Mercadinho|Mercado|Loja|Lojas|Academia|Laboratório|Construtora|"
    r"Restaurante|Pousada|Hotel|Escritório|Associação|Cooperativa|Sindicato|Distribuidora|Auto\s+Escola)"
    r"\s+(?:d[aoe]s?\s+)?" + _CAPITALIZED_CHAIN
)


class ContextDetector:
    name = "context"

    def detect(self, text):
        tokens = tokenize(text)
        stop = stopwords()
        out: list[Entity] = []

        def index_after(pos):
            for i, t in enumerate(tokens):
                if t.start >= pos:
                    return i
            return len(tokens)

        # people
        for rx, level in ((STRONG_PERSON_CUES, "strong"), (TITLE_PERSON_CUES, "title"),
                          (WEAK_PERSON_CUES, "weak"), (GENERIC_PERSON_CUES, "generic")):
            for m in rx.finditer(text):
                i = index_after(m.end())
                if i >= len(tokens) or text[m.end() : tokens[i].start].strip(" \t\n") != "":
                    continue
                if level == "generic" and name_strength(tokens[i].n) is None:
                    continue
                strong = level == "strong"
                if level == "title":
                    t0 = tokens[i]
                    if t0.n in stop or t0.n in NEVER_ENTITY or t0.n in TITLES:
                        continue
                    # "Sr. Vitória" / "Oi Jalise": capitalized word after a title or greeting is a name;
                    # in lowercase ("dona francisca") the usual checks for a weak cue apply
                    strong = t0.cap and not t0.text.isupper()
                span = self._name_from(text, tokens, i, strong, stop)
                if span:
                    a, b, score = span
                    out.append(Entity(tokens[a].start, tokens[b].end, "PERSON", score, self.name))

        # addresses (and the neighborhood written right after them)
        ufs = resources()[3]
        for rx, score in ((STREET, 0.85), (STREET_NO_NUMBER, 0.7)):
            for m in rx.finditer(text):
                out.append(Entity(m.start(), m.end(), "ADDRESS", score, self.name))
                nb = NEIGHBORHOOD_AFTER.match(text, m.end())
                if nb and nb.group(1) not in ufs and norm(nb.group(1)) not in stop:
                    out.append(Entity(nb.start(1), nb.end(1), "LOCATION", 0.7, self.name))
        for m in UF_ALONE.finditer(text):
            if m.group(1) in ufs:
                out.append(Entity(m.start(1), m.end(1), "LOCATION", 0.75, self.name))
        for m in CENTRO.finditer(text):
            out.append(Entity(m.start(1), m.end(1), "LOCATION", 0.6, self.name))

        # places
        for m in LOCATION_CUES.finditer(text):
            i = index_after(m.end())
            if i >= len(tokens) or text[m.end() : tokens[i].start].strip(" \t") != "":
                continue
            span = self._place_from(text, tokens, i, stop)
            if span:
                a, b, score = span
                end = extend_with_uf(text, tokens[b].end)
                out.append(Entity(tokens[a].start, end, "LOCATION", score, self.name))

        # organizations
        for m in COMPANY_SUFFIX.finditer(text):
            out.append(Entity(m.start(), m.end(), "ORGANIZATION", 0.8, self.name))
        for m in ORG_CUE.finditer(text):
            out.append(Entity(m.start(1), m.end(1), "ORGANIZATION", 0.6, self.name))
        for m in ORG_NAME.finditer(text):
            out.append(Entity(m.start(), m.end(), "ORGANIZATION", 0.8, self.name))

        # vocative: "Conceição, venha cá!"
        for m in VOCATIVE.finditer(text):
            if name_strength(norm(m.group(1))):
                out.append(Entity(m.start(1), m.end(1), "PERSON", 0.6, self.name))
        return out

    @staticmethod
    def _name_from(text, tokens, i, strong, stop):
        t0 = tokens[i]
        f0 = name_strength(t0.n)
        if t0.n in stop or t0.text.isdigit() or t0.n in TITLES:
            return None
        if t0.text.isupper() and len(t0.text) <= 4 and not strong:
            return None  # "o MAC", "a ONU": acronyms, not names
        if strong:
            ok = t0.cap or f0 is not None or len(t0.text) >= 3
        else:
            # weak cue: the word must look like a name
            ok = (t0.cap and (f0 is not None or is_surname(t0.n) or not t0.sentence_start)) or f0 == "strong"
            if t0.cap and place_at(tokens, i) and f0 is None:
                ok = False
        if not ok:
            return None
        j = i
        k = i + 1
        while k < len(tokens) and k - i < 7:
            t = tokens[k]
            if not only_space_between(text, tokens[k - 1], t):
                break
            if t.n in NAME_CONNECTORS and k + 1 < len(tokens) and only_space_between(text, t, tokens[k + 1]):
                nxt = tokens[k + 1]
                if nxt.cap or is_surname(nxt.n) or name_strength(nxt.n):
                    k += 1
                    continue
                break
            if (t.cap and not (t0.cap is False and t.sentence_start)) or is_surname(t.n) or name_strength(t.n):
                if t.n in stop and not t.cap:
                    break
                if t0.cap and not t.cap and not t0.text.isupper():
                    break  # "Maria Fernanda" yes; "Maria assina" no
                j = k
                k += 1
                continue
            break
        score = 0.9 if strong else (0.75 if (j > i or f0) else 0.55)
        return i, j, score

    @staticmethod
    def _place_from(text, tokens, i, stop):
        place = place_at(tokens, i)
        if place:
            return i, place[0] - 1, 0.9
        t0 = tokens[i]
        if t0.n in stop or t0.text.isdigit() or t0.n in GENERIC_PLACE_WORDS:
            return None
        if not t0.cap:
            # lowercase and not in the lists: accept only if it is not a common word
            first_names = resources()[0]
            if t0.n in first_names and first_names[t0.n][1]:
                return None
            return (i, i, 0.5) if len(t0.text) >= 4 else None
        j = i
        k = i + 1
        while k < len(tokens) and k - i < 6:
            t = tokens[k]
            if not only_space_between(text, tokens[k - 1], t):
                break
            if t.n in NAME_CONNECTORS and k + 1 < len(tokens) and tokens[k + 1].cap:
                k += 1
                continue
            if t.cap:
                j = k
                k += 1
                continue
            break
        return i, j, 0.8


# --------------------------------------------------------------------------- #
# Detector: gazetteer (IBGE lists)
# --------------------------------------------------------------------------- #
class GazetteerDetector:
    name = "gazetteer"

    def detect(self, text):
        tokens = tokenize(text)
        stop = stopwords()
        out = []
        all_caps = sum(t.text.isupper() for t in tokens) > 0.6 * max(1, len(tokens))
        i = 0
        while i < len(tokens):
            t = tokens[i]
            prev = tokens[i - 1].n if i > 0 else ""

            # cities and states
            place = place_at(tokens, i)
            if place:
                end, _, common = place
                multi = end - i > 1
                accept, score = False, 0.0
                also_name = name_strength(t.n) if not multi else None
                followed_by_name = (end < len(tokens) and tokens[end].cap and
                                    (is_surname(tokens[end].n) or name_strength(tokens[end].n)))
                parts = [x for x in tokens[i:end] if x.n not in CONNECTORS]
                if multi and common and any(name_strength(x.n) == "strong" for x in parts):
                    common = False  # "são paulo": "paulo" is a name, not a common word
                mixed_case = multi and len({x.cap for x in parts}) > 1
                if mixed_case:
                    accept = False
                elif t.cap and not all_caps:
                    if also_name and (followed_by_name or prev not in LOCATION_PREPS):
                        accept = False  # "Mariana Souza", "Vitória chegou": probably a person
                    elif t.sentence_start and common and prev not in LOCATION_PREPS:
                        accept = False
                    else:
                        accept, score = True, (0.85 if prev in LOCATION_PREPS else 0.7)
                else:
                    if multi and (not common or prev in STRONG_LOCATION_PREPS):
                        accept, score = True, 0.6
                    elif not common and not also_name and t.n not in stop and len(t.text) >= 4:
                        accept, score = True, 0.55
                    elif prev in STRONG_LOCATION_PREPS:
                        accept, score = True, 0.5
                if accept:
                    span_end = extend_with_uf(text, tokens[end - 1].end)
                    out.append(Entity(t.start, span_end, "LOCATION", score, self.name))
                    i = end
                    continue

            # people
            f = name_strength(t.n)
            acronym = t.text.isupper() and len(t.text) <= 4 and not all_caps  # "MAC", "ONU"
            if f and not acronym and t.n not in stop and t.n not in TITLES and len(t.text) > 2:
                j = self._extend_name(text, tokens, i, t.cap and not all_caps, all_caps)
                size = sum(1 for x in tokens[i : j + 1] if x.n not in CONNECTORS)
                accept, score = False, 0.0
                if t.cap or all_caps:
                    if size >= 2:
                        accept, score = True, 0.8
                    elif f == "strong" and not (all_caps and len(t.text) <= 3):
                        accept, score = True, 0.6
                    elif f == "weak" and not t.sentence_start:
                        accept, score = True, 0.45
                else:
                    if size >= 2 and f == "strong":
                        accept, score = True, 0.6
                    elif f == "strong" and t.n not in AMBIGUOUS_NAMES:
                        accept, score = True, 0.45
                if accept:
                    out.append(Entity(t.start, tokens[j].end, "PERSON", score, self.name))
                    i = j + 1
                    continue
            i += 1
        return out

    @staticmethod
    def _extend_name(text, tokens, i, capitalized, all_caps):
        """Extend a name: 'Maria Fernanda de Souza', 'joão pereira'."""
        j = i
        k = i + 1
        while k < len(tokens) and k - i < 7:
            t = tokens[k]
            if not only_space_between(text, tokens[k - 1], t):
                break
            if t.n in NAME_CONNECTORS and k + 1 < len(tokens) and only_space_between(text, t, tokens[k + 1]):
                nxt = tokens[k + 1]
                if (capitalized and nxt.cap) or is_surname(nxt.n):
                    k += 1
                    continue
                break
            if capitalized and t.cap and not t.sentence_start:
                j = k
            elif is_surname(t.n) or name_strength(t.n):
                if not capitalized and not all_caps and t.cap:
                    break
                if capitalized and not t.cap:
                    break
                j = k
            else:
                break
            k += 1
        return j


# --------------------------------------------------------------------------- #
# Optional detector: transformers NER (BERT fine-tuned for Portuguese)
# --------------------------------------------------------------------------- #
class TransformersDetector:
    """Any Hugging Face token-classification model. Labels are mapped by keyword:
    PER/PESSOA -> PERSON, LOC/LOCAL -> LOCATION, ORG/ORGANIZACAO -> ORGANIZATION."""

    name = "transformers"
    DEFAULT_MODEL = "monilouise/ner_news_portuguese"

    def __init__(self, model: str | None = None, threshold: float = 0.6):
        from transformers import pipeline  # imported only when this detector is enabled

        self.model_name = model or os.environ.get("ANONYMIZER_TRANSFORMERS_MODEL", self.DEFAULT_MODEL)
        self.pipe = pipeline("token-classification", model=self.model_name,
                             aggregation_strategy="simple", device=-1)
        self.threshold = threshold

    @staticmethod
    def _map(label: str):
        l = norm(label)
        if "per" in l or "pessoa" in l:
            return "PERSON"
        if "loc" in l or "local" in l:
            return "LOCATION"
        if "org" in l or "instituic" in l or "publico" in l:
            return "ORGANIZATION"
        return None

    def detect(self, text):
        out = []
        for chunk_start, chunk in _paragraphs(text):
            for e in self.pipe(chunk):
                etype = self._map(e.get("entity_group", ""))
                if etype and e["score"] >= self.threshold:
                    out.append(Entity(chunk_start + e["start"], chunk_start + e["end"], etype,
                                      float(e["score"]), self.name))
        return out


# --------------------------------------------------------------------------- #
# Optional detector: GLiNER
# --------------------------------------------------------------------------- #
class GlinerDetector:
    name = "gliner"
    LABELS = {"person": "PERSON", "location": "LOCATION", "address": "ADDRESS",
              "organization": "ORGANIZATION"}
    DEFAULT_MODEL = "urchade/gliner_multi_pii-v1"

    def __init__(self, model: str | None = None, threshold: float = 0.5):
        from gliner import GLiNER  # imported only when this detector is enabled

        self.model_name = model or os.environ.get("ANONYMIZER_GLINER_MODEL", self.DEFAULT_MODEL)
        self.model = GLiNER.from_pretrained(self.model_name)
        self.threshold = threshold

    def detect(self, text):
        out = []
        for chunk_start, chunk in _paragraphs(text):
            for e in self.model.predict_entities(chunk, list(self.LABELS), threshold=self.threshold):
                out.append(Entity(chunk_start + e["start"], chunk_start + e["end"], self.LABELS[e["label"]],
                                  float(e["score"]), self.name))
        return out


def _paragraphs(text, max_chars=1500):
    """Split into paragraphs (and long paragraphs into pieces) for models with a short context."""
    pos = 0
    for part in re.split(r"(\n+)", text):
        if part.strip() and not part.startswith("\n"):
            for i in range(0, len(part), max_chars):
                yield pos + i, part[i : i + max_chars]
        pos += len(part)


# --------------------------------------------------------------------------- #
# Combiner
# --------------------------------------------------------------------------- #
WEIGHTS = {"patterns": 3.0, "fields": 3.0, "context": 3.0, "secrets": 2.5, "slm": 2.0, "gliner": 2.0,
           "transformers": 2.0, "gazetteer": 1.5, "spacy": 1.0, "spacy_truecase": 1.0}


def combine(by_source: dict[str, list[Entity]], text: str,
            label_zones: list[tuple[int, int]] | None = None) -> list[Entity]:
    """Merge detections from several sources.

    1. Group overlapping spans.
    2. In each group, vote on the type: sum of source weight x confidence.
    3. The final span covers the union of the spans that voted for the winning type,
       trimmed of words that are not data ("CNPJ da Padaria X" -> "Padaria X").
    Union is deliberate: for anonymization, hiding too much is better than leaking.
    """
    everything = [e for lst in by_source.values() for e in lst if e.end > e.start]
    if label_zones:
        # a name/place/organization found inside a field label ("Endereço MAC:", "padrão ISO:")
        # is the label, not data
        def in_label(e):
            if e.entity_type not in NER_TYPES:
                return False
            return any(min(e.end, b) - max(e.start, a) >= 0.5 * (e.end - e.start) for a, b in label_zones)
        everything = [e for e in everything if not in_label(e)]
    if not everything:
        return []
    everything.sort(key=lambda e: (e.start, -e.end))
    groups: list[list[Entity]] = []
    group_end = -1
    for e in everything:
        if groups and e.start < group_end:
            groups[-1].append(e)
            group_end = max(group_end, e.end)
        else:
            groups.append([e])
            group_end = e.end

    final = []
    for g in groups:
        votes: dict[str, float] = {}
        for e in g:
            votes[e.entity_type] = votes.get(e.entity_type, 0) + WEIGHTS.get(e.source, 1.0) * e.score
        winner = max(votes, key=lambda t: (votes[t], t == "ADDRESS"))
        # a full street address swallows a location ("Rua X" is an address)
        if "ADDRESS" in votes and winner == "LOCATION" and any(
                e.entity_type == "ADDRESS" and e.source == "context" for e in g):
            winner = "ADDRESS"
        if winner == "ADDRESS":
            members = [e for e in g if e.entity_type in ("ADDRESS", "LOCATION")]
        else:
            members = [e for e in g if e.entity_type == winner]
        start = min(e.start for e in members)
        end = max(e.end for e in members)
        if winner in NER_TYPES:
            start, end = _trim(text, start, end, winner)
            if end <= start or _not_personal(text, start, end, winner, g):
                continue
        # a one-word LOCATION seen only by spaCy and not in the IBGE lists is usually a
        # button or menu item ("Clique em Salvar"): drop it
        if winner == "LOCATION" and {e.source for e in g} <= {"spacy", "spacy_truecase"}:
            tk = tokenize(text[start:end])
            if len(tk) == 1 and not place_at(tk, 0):
                continue
        score = min(1.0, max(e.score for e in members))
        sources = "+".join(sorted({e.source for e in members}))
        final.append(Entity(start, end, winner, score, sources))
        # parts of the group left outside the final span are still protected
        for e in g:
            if e.start >= end or e.end <= start:
                if not any(f.start <= e.start and e.end <= f.end for f in final):
                    final.append(Entity(e.start, e.end, e.entity_type, e.score, e.source))
    final.sort(key=lambda e: e.start)
    return _extend_people(_without_overlaps(final, text), text)


def _not_personal(text, start, end, etype, group) -> bool:
    """Spans that look like a name/place/organization but are not data about a person."""
    n = " ".join(norm(text[start:end]).split())
    if n in NEVER_ENTITY or " ".join(w for w in n.split() if w not in CONNECTORS) in NEVER_ENTITY:
        return True
    if n in PUBLIC_ENTITIES:
        return True
    tk = tokenize(text[start:end])
    if len(tk) == 1:
        # one capitalized word that opens a sentence and is an ordinary word ("Para", "Oi"),
        # unless a structured detector (fields, patterns, context) vouches for it
        first = tokenize(text[: end])[-1] if tk else None
        strong = {e.source for e in group} & {"fields", "patterns", "context"}
        if first and first.sentence_start and tk[0].n in stopwords() and not strong:
            return True
    return False


def _extend_people(entities, text):
    """Grow a PERSON span over parts of the name the detectors missed:
    "Chimenes [Oliveira]" -> "[Chimenes Oliveira]" (unknown first name before a surname),
    "dos [Santos Silva]" -> "[dos Santos Silva]" (particle that belongs to the surname)."""
    stop = stopwords()
    for idx, e in enumerate(entities):
        if e.entity_type != "PERSON":
            continue
        inner = tokenize(text[e.start:e.end])
        if not inner or not is_surname(inner[0].n):
            continue
        limit = entities[idx - 1].end if idx > 0 else 0
        before = [t for t in tokenize(text[:e.start]) if t.start >= limit][-2:]
        if before and only_space_between(text, before[-1], Token(e.start, e.end, "", "", False, False)):
            t = before[-1]
            if t.n in NAME_CONNECTORS:
                e.start = t.start  # particle
                if len(before) == 2 and only_space_between(text, before[0], t):
                    t = before[0]
                else:
                    continue
            if (t.cap and not t.text.isupper() and t.n not in stop and t.n not in NOT_DATA
                    and t.n not in NEVER_ENTITY and not place_at([t], 0) and len(t.text) >= 3):
                e.start = t.start
    return entities


def _trim(text, start, end, etype):
    """Drop words at the edges that are not part of the data."""
    tokens = tokenize(text[start:end])
    stop = stopwords()
    not_data = NOT_DATA - ADDRESS_WORDS if etype == "ADDRESS" else NOT_DATA
    a, b = 0, len(tokens) - 1

    def droppable(t):
        return t.n in not_data or (t.n in stop and not t.cap) or t.n in CONNECTORS

    while a <= b and droppable(tokens[a]):
        a += 1
    while b >= a and droppable(tokens[b]):
        b -= 1
    if a > b:
        return start, start
    new_start = start + tokens[a].start if a > 0 else start
    new_end = start + tokens[b].end if b < len(tokens) - 1 else end
    return new_start, new_end


def _without_overlaps(entities, text):
    out = []
    for e in sorted(entities, key=lambda e: (-(e.end - e.start), e.start)):
        if all(e.end <= o.start or e.start >= o.end for o in out):
            out.append(e)
    out.sort(key=lambda e: e.start)
    for e in out:  # trim spaces and punctuation at the edges
        while e.start < e.end and text[e.start] in " \t\n,;:.":
            e.start += 1
        while e.end > e.start and text[e.end - 1] in " \t\n,;:":
            e.end -= 1
    return [e for e in out if e.end > e.start]
