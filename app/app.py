"""
Anonymizer: desktop window with an HTML/CSS/JS interface (pywebview) and a Python
anonymization engine (Presidio + spaCy + rules). Everything runs locally.

If the native window cannot be opened, the app opens in the default browser, served
only on 127.0.0.1 (nothing is reachable from the network).
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
UI_DIR = HERE / "ui"
ICON = HERE / "icons" / "anonymizer.png"

# Colour family of each display label in the interface
GROUPS = {
    "PESSOA": "person", "LOCAL": "place", "ENDEREÇO": "place", "CEP": "place",
    "ORGANIZAÇÃO": "org", "EMAIL": "contact", "TELEFONE": "contact",
    "CPF": "doc", "CNPJ": "doc", "RG": "doc", "CNH": "doc", "PIS": "doc", "CNS": "doc",
    "TÍTULO_ELEITOR": "doc", "RENAVAM": "doc", "PROCESSO": "doc", "PLACA": "doc", "PASSAPORTE": "doc",
    "DATA": "date", "CARTÃO": "money", "IBAN": "money", "CONTA_BANCÁRIA": "money", "CHAVE_PIX": "money",
    "IP": "web", "URL": "web",
    "CREDENCIAL": "secret", "USUÁRIO": "secret", "MAC": "secret",
    "CÓDIGO": "doc", "REGISTRO_PROFISSIONAL": "doc", "CHASSI": "doc",
    "DADO_SENSÍVEL": "sensitive", "VALOR": "money", "COORDENADA": "place", "DADO_PESSOAL": "person",
}


def group_of(label: str) -> str:
    return GROUPS.get(label, "web")


def _utf16_index(text: str):
    """Python offsets (code points) -> JavaScript offsets (UTF-16 units)."""
    table = [0] * (len(text) + 1)
    acc = 0
    for i, ch in enumerate(text):
        table[i] = acc
        acc += 2 if ord(ch) > 0xFFFF else 1
    table[len(text)] = acc
    return table


class Backend:
    """Methods called by the interface. Attributes starting with _ are not exposed to JS."""

    def __init__(self):
        self._anonymizer = None
        self._error = None
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self._tmp = Path(tempfile.mkdtemp(prefix="anonymizer-"))
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        try:
            from engine import Anonymizer

            self._anonymizer = Anonymizer()
        except Exception as exc:  # noqa: BLE001
            self._error = str(exc) or exc.__class__.__name__

    # ----------------------------------------------------------------- text --
    def status(self):
        out = {"ready": self._anonymizer is not None, "error": self._error, "slm": self._slm_state()}
        return out

    def _slm_state(self):
        if self._anonymizer is None:
            return {"enabled": False}
        eng = self._anonymizer.engine
        det = eng.detectors.get("slm")
        from engine import load_config

        cfg = load_config().get("slm", {})
        return {
            "enabled": bool(cfg.get("enabled")),
            "active": det is not None,
            "model": cfg.get("model", ""),
            "error": eng.optional_errors.get("slm") or (det.last_error if det else None),
        }

    # ------------------------------------------------------------- settings --
    def get_settings(self):
        import slm
        from engine import DEFAULT_CATEGORIES, load_config

        cfg = load_config()
        return {
            "hide": {**DEFAULT_CATEGORIES, **cfg.get("hide", {})},
            "slm": {"enabled": False, "url": slm.DEFAULT_URL, "model": "", **cfg.get("slm", {})},
            "pdf": {"fast_mode": False, **cfg.get("pdf", {})},
            "suggested_models": slm.SUGGESTED_MODELS,
        }

    def save_settings(self, settings: dict):
        from engine import load_config, save_config

        cfg = load_config()
        if "hide" in settings:
            cfg["hide"] = {k: bool(v) for k, v in settings["hide"].items()}
        if "slm" in settings:
            s = settings["slm"]
            cfg["slm"] = {**cfg.get("slm", {}), "enabled": bool(s.get("enabled")),
                          "url": (s.get("url") or "").strip() or "http://localhost:11434",
                          "model": (s.get("model") or "").strip()}
        if "pdf" in settings:
            cfg["pdf"] = {**cfg.get("pdf", {}), "fast_mode": bool(settings["pdf"].get("fast_mode"))}
        save_config(cfg)
        if self._anonymizer is not None:
            with self._lock:
                self._anonymizer.engine.apply_settings(cfg)
        return {"ok": True, "slm": self._slm_state()}

    def slm_models(self, url: str):
        import slm

        try:
            return {"ok": True, "models": slm.list_models(url), "local": slm.is_local(url)}
        except slm.SLMUnavailable as exc:
            return {"ok": False, "error": str(exc), "local": slm.is_local(url)}

    def slm_test(self, url: str, model: str):
        import slm

        try:
            return slm.test_connection(url, model)
        except slm.SLMUnavailable as exc:
            return {"ok": False, "error": str(exc), "local": slm.is_local(url)}

    # ----------------------------------------------------------------- text --
    def process(self, text: str, mode: str, use_slm: bool = False):
        """use_slm=False is the instant pass while typing; the interface asks again with
        use_slm=True a moment later when the local AI is on."""
        if self._anonymizer is None:
            return None
        mode = "pseudo" if mode == "pseudo" else "total"
        with self._lock:
            res = self._anonymizer.process(text, mode, use_slm=bool(use_slm))
        src_ix, out_ix = _utf16_index(text), _utf16_index(res.text)
        inputs = [{"start": src_ix[s.start], "end": src_ix[s.end], "type": s.entity, "group": group_of(s.entity)}
                  for s in res.input_spans]
        outputs = []
        for i, s in enumerate(res.output_spans):
            original = ""
            if i < len(res.input_spans):
                src = res.input_spans[i]
                original = text[src.start:src.end]
            outputs.append({"start": out_ix[s.start], "end": out_ix[s.end], "type": s.entity,
                            "group": group_of(s.entity), "original": original})
        return {
            "source": text, "mode": mode, "text": res.text,
            "input_spans": inputs, "output_spans": outputs,
            "mapping": [{"alias": a, "original": o, "group": group_of(a.rsplit("_", 1)[0])}
                        for a, o in res.mapping.items()],
            "counts": res.counts,
            "slm_used": bool(use_slm) and "slm" in self._anonymizer.engine.detectors,
        }

    # ------------------------------------------------------------------ PDF --
    def start_pdf_bytes(self, name: str, data_base64: str, mode: str):
        """Start a PDF job from file contents (drag and drop, or the browser fallback)."""
        job_dir = self._tmp / uuid.uuid4().hex
        job_dir.mkdir()
        src = job_dir / "original.pdf"
        src.write_bytes(base64.b64decode(data_base64))
        return self._start_pdf(src, name, mode)

    def _start_pdf(self, src: Path, name: str, mode: str):
        if self._anonymizer is None:
            return {"error": "O programa ainda está carregando. Tente de novo em alguns segundos."}
        job_id = uuid.uuid4().hex[:12]
        dst = src.parent / "anonymized.pdf"
        job = {"state": "running", "page": 0, "total": 0, "message": "Abrindo o PDF…",
               "name": name, "mode": mode, "src": str(src), "dst": str(dst)}
        self._jobs[job_id] = job

        def progress(i, total, msg):
            job.update(page=i, total=total, message=msg)

        def work():
            import pdf_anonymizer

            try:
                with self._lock:
                    job["report"] = pdf_anonymizer.anonymize_pdf(
                        src, dst, self._anonymizer, "pseudo" if mode == "pseudo" else "total", progress)
                job["state"] = "done"
            except Exception as exc:  # noqa: BLE001
                job.update(state="error", message=str(exc) or exc.__class__.__name__)

        threading.Thread(target=work, daemon=True).start()
        return {"job": job_id}

    def pdf_status(self, job_id: str):
        job = self._jobs.get(job_id)
        if not job:
            return {"state": "error", "message": "Tarefa não encontrada."}
        out = {k: job[k] for k in ("state", "page", "total", "message", "name")}
        if "report" in job:
            rep = dict(job["report"])
            rep["mapping"] = [{"alias": a, "original": o, "group": group_of(a.rsplit("_", 1)[0])}
                              for a, o in rep.get("mapping", {}).items()]
            out["report"] = rep
        return out

    @staticmethod
    def _output_name(name: str) -> str:
        stem = Path(name).stem or "documento"
        return f"{stem}-anonimizado.pdf"


class NativeApi(Backend):
    """API for the native window: adds the system file dialogs."""

    def __init__(self):
        super().__init__()
        self._window = None

    def open_file(self):
        import webview

        paths = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            file_types=("Textos (*.txt;*.md;*.csv;*.log;*.json)", "Todos os arquivos (*.*)"),
        )
        if not paths:
            return None
        p = Path(paths[0])
        return {"name": p.name, "text": p.read_text(encoding="utf-8", errors="replace")}

    def save_file(self, content: str, filename: str):
        path = self._ask_save_path(filename)
        if not path:
            return False
        Path(path).write_text(content, encoding="utf-8")
        return True

    def pick_pdf(self, mode: str):
        import webview

        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=("PDF (*.pdf)",))
        if not paths:
            return None
        original = Path(paths[0])
        job_dir = self._tmp / uuid.uuid4().hex
        job_dir.mkdir()
        src = job_dir / "original.pdf"
        shutil.copyfile(original, src)  # never touch the user's file
        return self._start_pdf(src, original.name, mode)

    def save_pdf(self, job_id: str):
        job = self._jobs.get(job_id)
        if not job or job.get("state") != "done":
            return False
        path = self._ask_save_path(self._output_name(job["name"]))
        if not path:
            return False
        shutil.copyfile(job["dst"], path)
        return True

    def _ask_save_path(self, filename):
        import webview

        path = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=filename)
        if isinstance(path, (list, tuple)):
            path = path[0] if path else None
        return path


# --------------------------------------------------------------------------- #
# Native window
# --------------------------------------------------------------------------- #
def _linux_window_works() -> bool:
    """On Linux, Qt can abort the whole process if a system library is missing
    (e.g. libxcb-cursor0). Probe it in a separate process first."""
    if not sys.platform.startswith("linux"):
        return True
    probe = ("import sys\n"
             "from PyQt6.QtWidgets import QApplication\n"
             "from PyQt6.QtWebEngineWidgets import QWebEngineView\n"
             "QApplication(sys.argv[:1])\n")
    try:
        return subprocess.run([sys.executable, "-c", probe], capture_output=True, timeout=25).returncode == 0
    except Exception:  # noqa: BLE001
        return False


def run_native() -> bool:
    try:
        import webview
    except ImportError:
        return False
    if not _linux_window_works():
        print("Native window unavailable on this Linux; opening in the browser.", file=sys.stderr)
        return False

    api = NativeApi()
    window = webview.create_window(
        "Anonimizador", url=str(UI_DIR / "index.html"), js_api=api,
        width=1280, height=840, min_size=(940, 620), background_color="#E8EBEF",
    )
    api._window = window
    try:
        webview.start(icon=str(ICON) if ICON.exists() else None)
    except Exception as exc:  # noqa: BLE001
        print(f"Native window unavailable ({exc}); opening in the browser.", file=sys.stderr)
        return False
    return True


# --------------------------------------------------------------------------- #
# Fallback: default browser, served on 127.0.0.1 only
# --------------------------------------------------------------------------- #
def run_browser(port: int = 0, open_browser: bool = True):
    backend = Backend()
    allowed = {"status", "process", "pdf_status", "start_pdf_bytes", "get_settings", "save_settings",
               "slm_models", "slm_test"}

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(UI_DIR), **kw)

        def log_message(self, *_):
            pass

        def _send(self, body: bytes, ctype: str, extra=None):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/api/pdf_download/"):
                job = backend._jobs.get(self.path.rsplit("/", 1)[-1])
                if not job or job.get("state") != "done":
                    self.send_error(404)
                    return
                name = backend._output_name(job["name"])
                self._send(Path(job["dst"]).read_bytes(), "application/pdf",
                           {"Content-Disposition": f'attachment; filename="{name}"'})
                return
            super().do_GET()

        def do_POST(self):
            name = self.path.removeprefix("/api/")
            if name not in allowed:
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", 0))
            args = json.loads(self.rfile.read(length) or b"[]")
            body = json.dumps(getattr(backend, name)(*args), ensure_ascii=False).encode()
            self._send(body, "application/json; charset=utf-8")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/index.html?browser"
    print(f"Anonimizador aberto em {url}  (feche esta janela para sair)")
    if open_browser:
        webbrowser.open(url)
    server.serve_forever()


def main():
    if "--browser" in sys.argv or not run_native():
        run_browser()


if __name__ == "__main__":
    main()
