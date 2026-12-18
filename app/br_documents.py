"""
Brazilian personal documents: find candidates with regular expressions, confirm them
with the check-digit validators from `brutils` (MIT), and use nearby keywords to tell
apart numbers that share a format (CPF, PIS, CNH and RENAVAM all have 11 digits).

brutils only validates; it does not search text. Finding is done here.
Everything is offline: brutils functions that call web APIs (CEP lookup) are not used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import brutils


@dataclass
class Match:
    start: int
    end: int
    entity_type: str
    score: float


def digits(s: str) -> str:
    return re.sub(r"\D", "", s)


# --------------------------------------------------------------------------- #
# Validators missing from brutils
# --------------------------------------------------------------------------- #
def is_valid_cns(number: str) -> bool:
    """Cartão Nacional de Saúde (SUS), 15 digits, weighted sum mod 11."""
    d = digits(number)
    if len(d) != 15 or d[0] not in "126789":
        return False
    return sum(int(c) * w for c, w in zip(d, range(15, 0, -1))) % 11 == 0


def luhn_ok(number: str) -> bool:
    """Check digit of payment cards."""
    d = [int(c) for c in digits(number)][::-1]
    return bool(d) and sum(x if i % 2 == 0 else (x * 2 - 9 if x > 4 else x * 2) for i, x in enumerate(d)) % 10 == 0


def is_valid_rg_sp(number: str) -> bool:
    """RG from São Paulo has a check digit (others states do not, so they are format-only)."""
    s = re.sub(r"[^\dxX]", "", number).upper()
    if len(s) != 9:
        return False
    total = sum(int(c) * w for c, w in zip(s[:8], range(2, 10)))
    dv = 11 - total % 11
    expected = "X" if dv == 10 else ("0" if dv == 11 else str(dv))
    return s[8] == expected


# --------------------------------------------------------------------------- #
# Keywords that must appear shortly before a number to disambiguate it
# --------------------------------------------------------------------------- #
CONTEXT = {
    "CPF": r"cpf|c\.p\.f|contribuinte",
    "CNPJ": r"cnpj|c\.n\.p\.j|empresa|raz[aã]o social",
    "PIS": r"pis|pasep|nit|nis|pis/pasep",
    "CNH": r"cnh|habilita[cç][aã]o|carteira de motorista|registro nacional",
    "RENAVAM": r"renavam",
    "VOTER_ID": r"t[ií]tulo|eleitor|eleitoral",
    "CNS": r"cns|sus|cart[aã]o nacional de sa[uú]de|cart[aã]o do sus",
    "RG": r"\brg\b|r\.g\.|identidade|registro geral|ssp",
    "CEP": r"cep|c\.e\.p|endere[cç]o",
    "PASSPORT": r"passaporte|passport",
    "LICENSE_PLATE": r"placa|ve[ií]culo|carro|moto|autom[oó]vel",
    "PHONE": r"tel|fone|celular|cel\b|whats|zap|contato|ligar|liga",
    "BANK_ACCOUNT": r"ag[eê]ncia|ag\.|conta|c/c|cc\b|banco",
    "CREDIT_CARD": r"cart[aã]o|cr[eé]dito|d[eé]bito|visa|master|elo\b|amex|hipercard|pagamento",
}
CONTEXT_RE = {k: re.compile(v, re.IGNORECASE) for k, v in CONTEXT.items()}
WINDOW = 40  # characters before the number that are inspected


def has_context(text: str, start: int, entity_type: str) -> bool:
    return bool(CONTEXT_RE[entity_type].search(text[max(0, start - WINDOW) : start]))


# --------------------------------------------------------------------------- #
# Patterns
# --------------------------------------------------------------------------- #
B = r"(?<![\w.\-/])"  # left boundary: not inside a longer token
E = r"(?![\w\-/]|\.\d)"  # right boundary

RE_LEGAL_PROCESS = re.compile(B + r"\d{7}-?\d{2}\.?\d{4}\.?\d\.?\d{2}\.?\d{4}" + E)
RE_CNPJ = re.compile(B + r"(?:\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}|\d{14})" + E)
RE_CNS = re.compile(B + r"(?:\d{3}\s\d{4}\s\d{4}\s\d{4}|\d{15})" + E)
RE_VOTER = re.compile(B + r"(?:\d{4}\s\d{4}\s\d{4}|\d{12})" + E)
RE_CPF = re.compile(B + r"(?:\d{3}\.\d{3}\.\d{3}-\d{2}|\d{3}\s\d{3}\s\d{3}\s\d{2}|\d{11})" + E)
RE_PIS = re.compile(B + r"\d{3}\.\d{5}\.\d{2}-\d" + E)
# other groupings of the same 11 digits seen in forms ("123.4567.890-1"); no other
# Brazilian document is written this way
RE_PIS_LOOSE = re.compile(B + r"\d{3}\.\d{4}\.\d{3}-\d" + E)
# card numbers grouped as printed on the card: 4-4-4-4 (Visa/Master/Elo) or 4-6-5 (Amex)
RE_CARD = re.compile(B + r"(?:\d{4}([ .-])\d{4}\1\d{4}\1\d{4}|\d{4}([ .-])\d{6}\2\d{5})" + E)
# "(DD) NNNN-NNNN" / "(DD) NNNNN-NNNN": the parentheses and the dash make it a phone even
# when the first digit does not follow the current numbering plan (old mobiles, typos)
RE_PHONE_FORMATTED = re.compile(r"(?<![\w])\(([1-9][1-9])\)\s?\d{4,5}-\d{4}(?![\w])")
RE_CEP = re.compile(B + r"(?:\d{5}-\d{3}|\d{2}\.\d{3}-\d{3})" + E)
RE_CEP_DIGITS = re.compile(B + r"\d{8}" + E)
RE_RG = re.compile(B + r"\d{1,2}\.\d{3}\.\d{3}-?[\dxX]" + E)
RE_RG_DIGITS = re.compile(B + r"\d{7,9}[xX]?" + E)
RE_PLATE = re.compile(r"(?<![\w])[A-Z]{3}-?\d[A-Z0-9]\d{2}(?![\w])")
RE_PASSPORT = re.compile(r"(?<![\w])[A-Z]{2}\d{6}(?![\w])")
RE_PHONE = re.compile(
    r"(?<![\w+])(?:\+?55[\s.-]?)?(?:\(?0?\d{2}\)?[\s.-]?)?(?:9[\s.]?\d{4}|[2-5]\d{3})[\s.-]?\d{4}(?![\w])"
)
RE_BANK = re.compile(
    r"\b(?:ag[eê]ncia|ag\.?)\s*:?\s*(\d{3,5}(?:-\d)?)|\b(?:conta(?:\s+corrente|\s+poupan[cç]a)?|c/c|cc)\s*:?\s*(?:n[º°o.]?\s*)?(\d{3,12}-?[\dxX])",
    re.IGNORECASE,
)
RE_PIX_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)


# standards and codes that look like an old plate (ABC-1234)
NOT_PLATE_PREFIXES = {"ISO", "NBR", "RFC", "ABN", "IEC", "DIN", "CID", "MIL", "SAE", "ANS", "IEE"}


def find(text: str) -> list[Match]:
    """All Brazilian documents in `text`. Overlaps are resolved by the caller."""
    out: list[Match] = []
    taken: list[tuple[int, int]] = []

    def free(s, e):
        return all(e <= a or s >= b for a, b in taken)

    def add(s, e, t, score):
        out.append(Match(s, e, t, score))
        taken.append((s, e))

    # longest formats first, so a 20-digit lawsuit number is not read as a CPF
    for m in RE_LEGAL_PROCESS.finditer(text):
        if brutils.is_valid_legal_process(digits(m.group())):
            add(m.start(), m.end(), "LEGAL_PROCESS", 0.95)

    for m in RE_CNS.finditer(text):
        if free(*m.span()) and is_valid_cns(m.group()):
            add(m.start(), m.end(), "CNS", 0.9 if has_context(text, m.start(), "CNS") else 0.6)

    for m in RE_CNPJ.finditer(text):
        if free(*m.span()) and brutils.is_valid_cnpj(digits(m.group())):
            formatted = not m.group().isdigit()
            add(m.start(), m.end(), "CNPJ", 0.95 if formatted or has_context(text, m.start(), "CNPJ") else 0.75)

    for m in RE_VOTER.finditer(text):
        if free(*m.span()) and brutils.is_valid_voter_id(digits(m.group())):
            if has_context(text, m.start(), "VOTER_ID"):
                add(m.start(), m.end(), "VOTER_ID", 0.9)

    for m in RE_PIS.finditer(text):
        if free(*m.span()) and brutils.is_valid_pis(digits(m.group())):
            add(m.start(), m.end(), "PIS", 0.9)
    for m in RE_PIS_LOOSE.finditer(text):
        if free(*m.span()):
            add(m.start(), m.end(), "PIS", 0.85 if has_context(text, m.start(), "PIS") else 0.6)

    # Luhn is not required: a mistyped card number is still a card number
    for m in RE_CARD.finditer(text):
        if free(*m.span()):
            ok = luhn_ok(digits(m.group()))
            add(m.start(), m.end(), "CREDIT_CARD", 0.9 if ok or has_context(text, m.start(), "CREDIT_CARD") else 0.7)

    # A number in the exact format right after its keyword is hidden even when the check
    # digit is wrong: a typo in a document is still personal data.
    for rx, kind in ((RE_PIS, "PIS"), (RE_CNPJ, "CNPJ"), (RE_CPF, "CPF")):
        for m in rx.finditer(text):
            if free(*m.span()) and not m.group().isdigit() and has_context(text, m.start(), kind):
                add(m.start(), m.end(), kind, 0.6)

    # 11 digits: CPF unless a keyword says otherwise
    for m in RE_CPF.finditer(text):
        if not free(*m.span()):
            continue
        d = digits(m.group())
        s = m.start()
        for kind, ok in (("RENAVAM", brutils.is_valid_renavam), ("CNH", brutils.is_valid_cnh), ("PIS", brutils.is_valid_pis)):
            if has_context(text, s, kind) and not has_context(text, s, "CPF") and ok(d):
                add(s, m.end(), kind, 0.9)
                break
        else:
            if brutils.is_valid_cpf(d):
                formatted = not m.group().isdigit()
                add(s, m.end(), "CPF", 0.95 if formatted or has_context(text, s, "CPF") else 0.8)

    for m in RE_CEP.finditer(text):
        if free(*m.span()):
            add(m.start(), m.end(), "CEP", 0.9 if has_context(text, m.start(), "CEP") else 0.75)
    for m in RE_CEP_DIGITS.finditer(text):
        if free(*m.span()) and has_context(text, m.start(), "CEP"):
            add(m.start(), m.end(), "CEP", 0.8)

    for m in RE_RG.finditer(text):
        if free(*m.span()):
            ctx = has_context(text, m.start(), "RG")
            add(m.start(), m.end(), "RG", 0.9 if ctx or is_valid_rg_sp(m.group()) else 0.6)
    for m in RE_RG_DIGITS.finditer(text):
        if free(*m.span()) and has_context(text, m.start(), "RG"):
            add(m.start(), m.end(), "RG", 0.8)

    for m in RE_PLATE.finditer(text):
        if m.group()[:3] in NOT_PLATE_PREFIXES:
            continue
        if free(*m.span()) and brutils.is_valid_license_plate(m.group().replace("-", "")):
            add(m.start(), m.end(), "LICENSE_PLATE", 0.9 if has_context(text, m.start(), "LICENSE_PLATE") else 0.6)

    for m in RE_PASSPORT.finditer(text):
        if free(*m.span()) and has_context(text, m.start(), "PASSPORT"):
            add(m.start(), m.end(), "PASSPORT", 0.9)

    for m in RE_PHONE.finditer(text):
        if not free(*m.span()):
            continue
        d = digits(m.group())
        if d.startswith("55") and len(d) in (12, 13):
            d = d[2:]
        if d.startswith("0") and len(d) in (11, 12):
            d = d[1:]
        ctx = has_context(text, m.start(), "PHONE")
        if len(d) in (10, 11) and brutils.is_valid_phone(d):
            add(m.start(), m.end(), "PHONE", 0.9 if ctx or not m.group().isdigit() else 0.6)
        elif len(d) in (8, 9) and ("-" in m.group() or " " in m.group().strip()) and ctx:
            add(m.start(), m.end(), "PHONE", 0.7)  # number without area code

    for m in RE_PHONE_FORMATTED.finditer(text):
        if free(*m.span()):
            add(m.start(), m.end(), "PHONE", 0.85)

    for m in RE_BANK.finditer(text):
        g = 1 if m.group(1) else 2
        if free(m.start(g), m.end(g)):
            add(m.start(g), m.end(g), "BANK_ACCOUNT", 0.85)

    for m in RE_PIX_UUID.finditer(text):
        if free(*m.span()):
            add(m.start(), m.end(), "PIX_KEY", 0.85)

    return out
