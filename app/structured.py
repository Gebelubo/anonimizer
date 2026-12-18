"""
Detectors for structured data that general NER misses:

  fields   "Label: value" lines. The label says what the value is, so the value is hidden
           even when it has no recognisable format (PIN 7392, password, CNH with a wrong check
           digit, "Diagnóstico: CID-10 F41.1", "Estado civil: Casada"…).
  secrets  credentials and codes found anywhere in the text: known token formats (via the
           detect-secrets library), high-entropy strings, MAC addresses, vehicle chassis (VIN),
           coordinates, ICD-10 codes, professional registries (CRM/OAB…), internal identifiers
           such as PRONT-2026-83726, partially masked CPFs and lawsuit numbers.

Also `label_zones()`: the label part of "Label: value" lines, used by the combiner to drop
false positives such as "MAC" in "Endereço MAC:" or "ISO" in "no padrão ISO:".
"""

from __future__ import annotations

import math
import re
import unicodedata
from functools import lru_cache

from detection import Entity, name_strength, norm


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def fold(s: str) -> str:
    """Lowercase and strip accents keeping the same length (one output char per input char)."""
    out = []
    for c in s:
        d = unicodedata.normalize("NFD", c)
        out.append((d[0] if d else c).lower()[:1] or c)
    return "".join(out)


def entropy(s: str) -> float:
    if not s:
        return 0.0
    counts = {c: s.count(c) for c in set(s)}
    return -sum(n / len(s) * math.log2(n / len(s)) for n in counts.values())


# --------------------------------------------------------------------------- #
# Field labels: (labels, entity type). Labels are written folded (no accents, lowercase).
# --------------------------------------------------------------------------- #
FIELD_LABELS: list[tuple[str, str]] = [
    # identity
    ("nome|nome completo|nome social|nome da mae|nome do pai|nome do conjuge|nome do responsavel|"
     "responsavel|titular|paciente|cliente|segurado|beneficiario|contratante|contratado|requerente|"
     "requerido|autor|reu|testemunha|advogado|advogada|medico responsavel|medica responsavel|"
     "medico|medica|dependente|filho|filha|esposo|esposa|conjuge|aluno|aluna|colaborador|colaboradora|"
     "funcionario|funcionaria|empregado|empregada|assinatura|assinado por", "PERSON"),
    ("cpf|cpf do titular", "CPF"),
    ("rg|identidade|registro geral|documento de identidade", "RG"),
    ("cnh|carteira de motorista|carteira nacional de habilitacao|registro da cnh", "CNH"),
    ("titulo de eleitor|titulo eleitoral", "VOTER_ID"),
    ("nis|nit|pis|pasep|pis/pasep|nis/pis", "PIS"),
    ("passaporte", "PASSPORT"),
    ("cns|cartao sus|cartao do sus|cartao nacional de saude", "CNS"),
    ("renavam", "RENAVAM"),
    ("placa|placa do veiculo", "LICENSE_PLATE"),
    ("chassi|numero do chassi|vin", "VEHICLE_ID"),
    ("cnpj", "CNPJ"),
    ("processo|processo judicial|numero do processo|autos", "LEGAL_PROCESS"),
    # contact and location
    ("e-mail|email|e-mail corporativo|e-mail pessoal|email corporativo|email pessoal", "EMAIL"),
    ("telefone|telefone residencial|telefone comercial|celular|fone|whatsapp|contato", "PHONE"),
    ("endereco|endereco residencial|endereco comercial|logradouro|residencia|domicilio", "ADDRESS"),
    ("bairro|cidade|municipio|estado|uf|naturalidade|local de nascimento|localizacao|"
     "localizacao aproximada|pais de origem", "LOCATION"),
    ("cep", "CEP"),
    ("latitude|longitude|coordenadas|geolocalizacao", "COORDINATES"),
    # credentials and security
    ("senha|password|pin|codigo pin|codigo de seguranca|cvv|cvc|codigo de recuperacao|"
     "codigo de verificacao|codigo de acesso|token|api key|chave de api|chave api|secret|segredo|"
     "chave secreta|chave privada|identificador de sessao|id de sessao|session id|otp|2fa", "SECRET"),
    ("usuario|login|nome de usuario|username|user", "USERNAME"),
    ("endereco ip|ip", "IP"),
    ("endereco mac|mac", "MAC_ADDRESS"),
    ("validade|validade do cartao|vencimento do cartao", "CREDIT_CARD"),
    # internal identifiers
    ("matricula|prontuario|numero do prontuario|numero da carteirinha|carteirinha|numero do contrato|"
     "contrato|protocolo|numero de protocolo|carteira de trabalho|ctps|serie da carteira|serie|"
     "numero de inscricao|inscricao|registro|codigo do cliente|numero do cliente|apolice|"
     "numero da apolice|identificador biometrico|identificador genetico|ra|numero de matricula", "INTERNAL_ID"),
    ("crm|oab|cro|crea|coren|crp|crf|crn|registro profissional", "PROFESSIONAL_ID"),
    # banking
    ("agencia|conta|conta corrente|conta poupanca|banco", "BANK_ACCOUNT"),
    ("chave pix|pix", "PIX_KEY"),
    ("cartao|cartao de credito|cartao de debito|numero do cartao", "CREDIT_CARD"),
    # sensitive personal data (LGPD art. 5, II)
    ("diagnostico|diagnostico clinico|diagnostico psiquiatrico|cid|cid-10|doenca|condicao|"
     "condicao de saude|condicao de deficiencia|deficiencia|medicamento|medicamentos|medicacao|"
     "alergia|alergias|historico familiar|historico medico|historico de saude|"
     "historico de saude mental|saude mental|tipo sanguineo|plano de saude|informacao genetica|"
     "dados geneticos|exame|resultado do exame|tratamento|peso|altura|imc|gestacao|"
     "origem racial|origem etnica|origem racial ou etnica|raca|cor|etnia|raca/cor|"
     "religiao|conviccao religiosa|crenca|opiniao politica|filiacao partidaria|filiacao sindical|"
     "sindicato|orientacao sexual|identidade de genero|vida sexual|biometria|dados biometricos", "SENSITIVE"),
    # financial
    ("salario|salario mensal|salario bruto|salario liquido|renda|renda anual|renda mensal|"
     "patrimonio|patrimonio declarado|valor da causa|saldo|limite|divida|remuneracao|"
     "rendimento|faturamento|valor", "MONEY"),
    # other personal data
    ("data de nascimento|nascimento|data de admissao|admissao|data de demissao|idade", "DATE"),
    ("estado civil|nacionalidade|genero|sexo", "PERSONAL_DATA"),
]

# label must start the line (after a bullet) or follow ";" / "|" ; up to 4 extra words
# may sit between the known label and the colon ("Data de nascimento no padrão ISO:")
# a bullet can be any lone symbol: some PDF fonts turn "•" into a control character
_LINE_START = r"(?:^|(?<=\n)|(?<=[;|])|(?<=\s{2}))[ \t]*(?:[^\w\s]\s*|\d+[.)]\s+)?"


@lru_cache(maxsize=1)
def _field_regex():
    alts = []
    for labels, etype in FIELD_LABELS:
        for lbl in labels.split("|"):
            alts.append((lbl, etype))
    alts.sort(key=lambda x: -len(x[0]))  # longest first
    group = "|".join(re.escape(lbl).replace(r"\ ", r"\s+") for lbl, _ in alts)
    rx = re.compile(_LINE_START + r"(?P<label>(?:" + group + r"))(?P<extra>(?:\s+[^\W\d][\w\-/().]*){0,4}?)"
                    r"[ \t]*(?:\([^)\n]{0,20}\))?[ \t]*[:=][ \t]*(?P<value>[^\n]*)", re.MULTILINE)
    lookup = {}
    for lbl, etype in alts:
        lookup.setdefault(" ".join(lbl.split()), etype)
    return rx, lookup


_NEXT_LABEL = re.compile(r"[;|]\s*[\w\s]{2,30}:|\s{3,}[\w\s]{2,30}:")
# where a value of each kind ends inside its line
_END_SHORT = re.compile(r",\s|\s[-–—]\s|\.\s|;|\(|\s{3,}")  # names, numbers, codes
_END_ADDRESS = re.compile(r",\s*CEP\b|\.\s|;", re.IGNORECASE)  # addresses keep their commas
_END_LONG = re.compile(r"\.\s|;")  # descriptions (health, sensitive)
_END_SECRET = re.compile(r"\s")  # passwords and tokens have no spaces
LONG_VALUE_TYPES = {"SENSITIVE"}


class FieldDetector:
    name = "fields"

    def detect(self, text: str) -> list[Entity]:
        folded = fold(text)
        rx, lookup = _field_regex()
        out = []
        pos = 0
        while True:
            m = rx.search(folded, pos)
            if not m:
                break
            # the next search starts where this value ends, so a second field on the same
            # line ("Login: x | Senha: y") is still found
            pos = m.start("value") + 1
            label = " ".join(m.group("label").split())
            etype = lookup.get(label)
            if not etype:
                continue
            v_start, v_end = m.start("value"), m.end("value")
            value = text[v_start:v_end]
            # stop at the next "Label:" on the same line, then where this kind of value ends
            nxt = _NEXT_LABEL.search(value)
            if nxt:
                v_end = v_start + nxt.start()
                value = text[v_start:v_end]
            end_rx = _END_ADDRESS if etype == "ADDRESS" else _END_LONG if etype in LONG_VALUE_TYPES \
                else _END_SECRET if etype == "SECRET" else _END_SHORT
            if end_rx is not None:
                stop = end_rx.search(value)
                if stop and stop.start() > 0:
                    v_end = v_start + stop.start()
            # trim spaces and a final period/semicolon
            while v_end > v_start and text[v_end - 1] in " \t.;,":
                v_end -= 1
            while v_start < v_end and text[v_start] in " \t":
                v_start += 1
            if v_end - v_start < 1 or v_end - v_start > 160:
                continue
            out.append(Entity(v_start, v_end, etype, 0.9, self.name))
            pos = max(pos, v_end)
        return out


# Any short "Label:" at the start of a line, known or not
_GENERIC_LABEL = re.compile(r"(?m)^[ \t]*(?:[^\w\s]\s*|\d+[.)]\s+)?([^\W\d_][^:\n]{0,40}?)\s*:(?=\s|$)")


def label_zones(text: str) -> list[tuple[int, int]]:
    """Spans of field labels, where a detected name/place is the label and not data.

    Known labels from FIELD_LABELS count at any length ("Data de nascimento no padrão ISO:").
    Unknown labels count only when short (up to 4 words) and without a first name in them, so
    "Maria: oi" (a chat) and "a professora daniela mandou por email:" (a sentence) stay detectable.
    """
    zones = []
    rx, _ = _field_regex()
    folded = fold(text)
    for m in rx.finditer(folded):
        zones.append((m.start("label"), m.end("extra") if m.group("extra") else m.end("label")))
    for m in _GENERIC_LABEL.finditer(text):
        words = m.group(1).split()
        if len(words) > 4 or any(name_strength(norm(w)) for w in words):
            continue
        zones.append((m.start(1), m.end(1)))
    return zones


# --------------------------------------------------------------------------- #
# Secrets and codes
# --------------------------------------------------------------------------- #
def _context(text, start, pattern, window=30):
    return re.search(pattern, text[max(0, start - window):start], re.IGNORECASE) is not None


@lru_cache(maxsize=1)
def _known_secret_regexes():
    """Token formats from detect-secrets (Yelp, Apache-2.0): AWS, GitHub, GitLab, Slack, Stripe,
    OpenAI, JWT, private keys… The IPv4 plugin is skipped (Presidio handles IPs)."""
    try:
        from detect_secrets.core.plugins.util import get_mapping_from_secret_type_to_class
        from detect_secrets.plugins.base import RegexBasedDetector
    except ImportError:
        return []
    out = []
    for name, cls in get_mapping_from_secret_type_to_class().items():
        if issubclass(cls, RegexBasedDetector) and "IP" not in name:
            out.extend(cls.denylist)
    return out


RE_TOKEN = re.compile(r"(?<![\w@./-])[A-Za-z0-9_\-+/=]{16,}(?![\w@-])")
RE_PREFIXED_KEY = re.compile(r"\b(?:[a-z]{1,10}_)?(?:sk|pk|rk|api|key|tok|token|sess|secret)_[A-Za-z0-9_\-]{6,}\b", re.I)
RE_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
RE_VIN = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")
RE_COORD_PAIR = re.compile(r"-?\d{1,3}\.\d{4,}\s*,\s*-?\d{1,3}\.\d{4,}")
RE_COORD = re.compile(r"(?<![\w.])-?\d{1,3}\.\d{4,}(?![\w.])")
RE_ICD = re.compile(r"\b(?:CID(?:-10)?\s*:?\s*)?[A-TV-Z]\d{2}(?:\.\d{1,2})?\b")
RE_PROF = re.compile(r"\b(?:CRM|OAB|CRO|CREA|COREN|CRP|CRF|CRN|CRMV)\s*[-/]?\s*[A-Z]{2}\s*[-/:]?\s*(?:n[º°o.]?\s*)?(?:\d{1,3}(?:\.\d{3})+|\d{3,7})\b")
RE_INTERNAL = re.compile(r"\b[A-Z]{2,8}(?:-[A-Z0-9]*\d[A-Z0-9]*){1,3}\b")
RE_MASKED_CPF = re.compile(r"(?<![\w.])[\d*]{3}\.[\d*]{3}\.[\d*]{3}-[\d*]{2}(?![\w])")
RE_MASKED_CARD = re.compile(r"(?:\*{4}[\s-]?){2,3}\d{4}\b")
RE_CNJ_PARTIAL = re.compile(r"(?<![\w.])\d{7}-\d{2}\.\d{4}(?:\.\d\.\d{2}\.\d{4})?(?![\w])")
# a secret introduced in a sentence: "seu código de verificação é 482913", "a senha é abc123"
RE_CUED_SECRET = re.compile(
    r"\b(?:c[óo]digo\s+(?:de\s+)?(?:verifica[çc][ãa]o|seguran[çc]a|acesso|confirma[çc][ãa]o|recupera[çc][ãa]o|ativa[çc][ãa]o)|"
    r"senha|pin|otp|token)\s*(?:[ée]|=|:)?\s*(?:o\s+|a\s+)?([^\s,;]{4,})", re.IGNORECASE)
_WORDY = re.compile(r"^[a-zà-ú]+$")  # "forte", "segura": a word, not a secret

# a code introduced in a sentence: "matriculado sob o número 2026-78429", "protocolo nº 88123"
RE_CUED_CODE = re.compile(
    r"\b(?:sob\s+o\s+n(?:úmero|umero|º|°)|n[º°]\.?|número|numero|matrícula|matricula|protocolo|"
    r"registro|inscrição|inscricao|prontuário|prontuario|contrato|apólice|apolice|pedido|"
    r"ordem\s+de\s+serviço|chamado|ticket)\s*:?\s*(?:n[º°.]?\s*)?([A-Z0-9][A-Z0-9./-]{3,})", re.IGNORECASE)
NOT_INTERNAL = {"COVID", "CID", "ISO", "MP", "SARS", "H1N1", "UTF", "RGB", "USB", "HDMI", "PDF"}


class SecretDetector:
    name = "secrets"

    def detect(self, text: str) -> list[Entity]:
        out: list[Entity] = []

        def add(s, e, t, score):
            out.append(Entity(s, e, t, score, self.name))

        for rx in _known_secret_regexes():
            for m in rx.finditer(text):
                add(m.start(), m.end(), "SECRET", 0.95)
        for m in RE_PREFIXED_KEY.finditer(text):
            add(m.start(), m.end(), "SECRET", 0.85)
        for m in RE_TOKEN.finditer(text):
            tok = m.group()
            if tok.isdigit() or not re.search(r"\d", tok) or not re.search(r"[A-Za-z]", tok):
                continue
            hexish = re.fullmatch(r"[0-9a-fA-F]+", tok) is not None
            if (hexish and entropy(tok) >= 3.0) or (not hexish and len(tok) >= 20 and entropy(tok) >= 3.6):
                add(m.start(), m.end(), "SECRET", 0.75)
        for m in RE_MAC.finditer(text):
            add(m.start(), m.end(), "MAC_ADDRESS", 0.9)
        for m in RE_VIN.finditer(text):
            v = m.group()
            if sum(c.isalpha() for c in v) >= 2 and sum(c.isdigit() for c in v) >= 3:
                add(m.start(), m.end(), "VEHICLE_ID", 0.9 if _context(text, m.start(), r"chassi|vin") else 0.6)
        for m in RE_COORD_PAIR.finditer(text):
            add(m.start(), m.end(), "COORDINATES", 0.85)
        for m in RE_COORD.finditer(text):
            if _context(text, m.start(), r"lat|long|lng|coordenad|geoloc|gps"):
                add(m.start(), m.end(), "COORDINATES", 0.85)
        for m in RE_ICD.finditer(text):
            if m.group().upper().startswith("CID") or _context(text, m.start(), r"\bcid\b|diagn", 20):
                add(m.start(), m.end(), "SENSITIVE", 0.85)
        for m in RE_PROF.finditer(text):
            add(m.start(), m.end(), "PROFESSIONAL_ID", 0.9)
        for m in RE_INTERNAL.finditer(text):
            prefix = m.group().split("-")[0]
            if prefix in NOT_INTERNAL or sum(c.isdigit() for c in m.group()) < 4:
                continue
            add(m.start(), m.end(), "INTERNAL_ID", 0.8)
        for m in RE_CUED_SECRET.finditer(text):
            val = m.group(1).rstrip(".")
            if not _WORDY.match(val) and re.search(r"\d", val):
                add(m.start(1), m.start(1) + len(val), "SECRET", 0.8)
        for m in RE_CUED_CODE.finditer(text):
            code = m.group(1).rstrip(".-/")
            if sum(c.isdigit() for c in code) >= 4:
                add(m.start(1), m.start(1) + len(code), "INTERNAL_ID", 0.75)
        for m in RE_MASKED_CPF.finditer(text):
            if "*" in m.group():
                add(m.start(), m.end(), "CPF", 0.85)
        for m in RE_MASKED_CARD.finditer(text):
            add(m.start(), m.end(), "CREDIT_CARD", 0.85)
        for m in RE_CNJ_PARTIAL.finditer(text):
            add(m.start(), m.end(), "LEGAL_PROCESS", 0.8)
        return out
