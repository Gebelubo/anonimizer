"""
Optional detector backed by a small language model running in Ollama (https://ollama.com),
on this computer. It reads free text the way a person would and catches what rules and NER
miss: health conditions in a sentence, nicknames, codes without a label, and so on.

Only text that appears verbatim in the input is accepted from the model, so it cannot invent
data. Results are cached per paragraph: when you edit one paragraph, only that one is sent again.

The server address defaults to localhost. If you point it to another machine, the text leaves
this computer; the interface warns about it.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict

from detection import Entity

DEFAULT_URL = "http://localhost:11434"
SUGGESTED_MODELS = ["qwen2.5:3b", "llama3.2:3b", "gemma3:4b", "phi3.5"]

# what the model may answer -> internal entity type
TYPES = {
    "NOME": "PERSON", "PESSOA": "PERSON", "LOCAL": "LOCATION", "ENDERECO": "ADDRESS", "ENDEREÇO": "ADDRESS",
    "ORGANIZACAO": "ORGANIZATION", "ORGANIZAÇÃO": "ORGANIZATION", "DOCUMENTO": "INTERNAL_ID",
    "CONTATO": "PHONE", "EMAIL": "EMAIL", "TELEFONE": "PHONE", "CREDENCIAL": "SECRET", "SENHA": "SECRET",
    "CODIGO": "INTERNAL_ID", "CÓDIGO": "INTERNAL_ID", "SAUDE": "SENSITIVE", "SAÚDE": "SENSITIVE",
    "DADO_SENSIVEL": "SENSITIVE", "DADO_SENSÍVEL": "SENSITIVE", "FINANCEIRO": "MONEY", "DATA": "DATE",
    "OUTRO": "PERSONAL_DATA",
}

PROMPT = """Você é um detector de dados pessoais em textos em português do Brasil.
Liste TODOS os trechos do texto que identificam ou expõem uma pessoa:
- NOME: nomes de pessoas (inclusive apelidos, iniciais e nomes em minúsculas)
- LOCAL / ENDERECO: cidades, bairros, ruas, endereços
- ORGANIZACAO: empresas, escolas, hospitais ligados à pessoa
- DOCUMENTO / CODIGO: números de documentos, matrículas, prontuários, contratos, protocolos, placas
- CONTATO: telefones, e-mails
- CREDENCIAL: senhas, PINs, tokens, chaves, códigos de segurança ou de recuperação, usuários
- SAUDE: doenças, diagnósticos, medicamentos, deficiências, dados genéticos
- DADO_SENSIVEL: religião, etnia, orientação sexual, opinião política, filiação sindical
- FINANCEIRO: salários, rendas, saldos e valores ligados à pessoa
- DATA: datas de nascimento ou outras datas pessoais
Copie cada trecho exatamente como aparece no texto. Não explique nada.
Responda apenas com JSON no formato {"itens": [{"texto": "...", "tipo": "..."}]}.
Se não houver nada, responda {"itens": []}.

TEXTO:
"""

SCHEMA = {
    "type": "object",
    "properties": {"itens": {"type": "array", "items": {
        "type": "object",
        "properties": {"texto": {"type": "string"}, "tipo": {"type": "string"}},
        "required": ["texto", "tipo"]}}},
    "required": ["itens"],
}


class SLMUnavailable(RuntimeError):
    pass


def is_local(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def _request(url: str, path: str, payload: dict | None = None, timeout: float = 10):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url.rstrip("/") + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST" if data is not None else "GET")
    # never use a system proxy: the model server is on this machine
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        raise SLMUnavailable(f"Ollama respondeu {exc.code}: {body}") from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        raise SLMUnavailable(f"Não foi possível falar com o Ollama em {url} ({exc}).") from exc


def list_models(url: str = DEFAULT_URL) -> list[str]:
    data = _request(url, "/api/tags", timeout=5)
    return sorted(m.get("name", "") for m in data.get("models", []) if m.get("name"))


def _chunks(text: str, max_chars: int):
    """Paragraphs (split on blank lines or single newlines when long), each <= max_chars."""
    pos = 0
    for part in re.split(r"(\n\s*\n)", text):
        if part.strip() and not re.fullmatch(r"\n\s*\n", part):
            if len(part) <= max_chars:
                yield pos, part
            else:
                start = 0
                while start < len(part):
                    end = min(len(part), start + max_chars)
                    if end < len(part):
                        cut = part.rfind("\n", start, end)
                        cut = cut if cut > start + max_chars // 3 else part.rfind(" ", start, end)
                        end = cut + 1 if cut > start else end
                    yield pos + start, part[start:end]
                    start = end
        pos += len(part)


class SLMDetector:
    name = "slm"

    def __init__(self, url: str = DEFAULT_URL, model: str = "", timeout: float = 120,
                 num_ctx: int = 4096, max_chars: int = 1200):
        if not model:
            raise SLMUnavailable("Nenhum modelo escolhido para a IA local.")
        self.url, self.model = url, model
        self.timeout, self.num_ctx, self.max_chars = timeout, num_ctx, max_chars
        self._cache: OrderedDict[str, list[tuple[str, str]]] = OrderedDict()
        self._lock = threading.Lock()
        self.last_error: str | None = None

    # ------------------------------------------------------------------ model call
    def _ask(self, chunk: str) -> list[tuple[str, str]]:
        key = hashlib.sha1(f"{self.model}\0{chunk}".encode()).hexdigest()
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        payload = {
            "model": self.model, "stream": False, "keep_alive": "10m",
            "messages": [{"role": "user", "content": PROMPT + chunk}],
            "format": SCHEMA,
            "options": {"temperature": 0, "num_ctx": self.num_ctx},
        }
        try:
            data = _request(self.url, "/api/chat", payload, timeout=self.timeout)
        except SLMUnavailable as exc:
            if "format" in str(exc).lower():  # older Ollama: no JSON schema, only "json"
                payload["format"] = "json"
                data = _request(self.url, "/api/chat", payload, timeout=self.timeout)
            else:
                raise
        content = (data.get("message") or {}).get("content", "")
        items = _parse_items(content)
        with self._lock:
            self._cache[key] = items
            while len(self._cache) > 512:
                self._cache.popitem(last=False)
        return items

    def detect(self, text: str) -> list[Entity]:
        out = []
        for offset, chunk in _chunks(text, self.max_chars):
            try:
                items = self._ask(chunk)
                self.last_error = None
            except SLMUnavailable as exc:
                self.last_error = str(exc)
                return out  # keep what we have; the rest of the engine still works
            for value, kind in items:
                etype = TYPES.get(kind.strip().upper().replace(" ", "_"), "PERSONAL_DATA")
                for s, e in _occurrences(chunk, value):
                    out.append(Entity(offset + s, offset + e, etype, 0.7, self.name))
        return out


def _parse_items(content: str) -> list[tuple[str, str]]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", content, re.S)  # some models wrap the JSON in text
        if not m:
            return []
        try:
            data = json.loads(m.group())
        except json.JSONDecodeError:
            return []
    items = data.get("itens") if isinstance(data, dict) else data
    out = []
    for it in items or []:
        if isinstance(it, dict) and isinstance(it.get("texto"), str):
            out.append((it["texto"], str(it.get("tipo", "OUTRO"))))
    return out


def _occurrences(chunk: str, value: str):
    """Where `value` appears in `chunk`. Only verbatim text (case-insensitive) is accepted,
    which stops the model from inventing data."""
    value = value.strip()
    # ignore one-letter answers and answers that are basically the whole paragraph
    if len(value) < 2 or len(value) > 200 or (len(chunk) > 60 and len(value) > 0.8 * len(chunk)):
        return []
    found = [(m.start(), m.end()) for m in re.finditer(re.escape(value), chunk)]
    if not found:
        found = [(m.start(), m.end()) for m in re.finditer(re.escape(value), chunk, re.IGNORECASE)]
    return found


def test_connection(url: str, model: str) -> dict:
    """Used by the settings screen: lists models and runs one tiny detection."""
    models = list_models(url)
    result = {"ok": True, "models": models, "local": is_local(url)}
    if model:
        if model not in models and f"{model}:latest" not in models:
            return {**result, "ok": False, "error": f"O modelo {model} não está instalado. Rode: ollama pull {model}"}
        det = SLMDetector(url, model, timeout=120)
        sample = "Meu nome é Ana Souza e minha senha é abc123."
        ents = det.detect(sample)
        result["sample"] = [{"text": sample[e.start:e.end], "type": e.entity_type} for e in ents]
    return result
