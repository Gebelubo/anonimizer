"""
A stand-in for the Ollama HTTP API, used by the tests (and handy to try the settings screen
without installing Ollama). It is NOT a language model: it "finds" a few fixed health terms,
and always adds one invented item that does not appear in the text, to prove that the app
ignores anything the model makes up.

    python evaluation/fake_ollama.py 11500     # then use http://localhost:11500 in the settings
"""

from __future__ import annotations

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TERMS = {"diabetes mellitus": "SAUDE", "ansiedade generalizada": "SAUDE",
         "espectro autista": "SAUDE", "Mari": "NOME"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/tags":
            return self._json({"models": [{"name": "fake-pii:1b"}]})
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path != "/api/chat":
            return self._json({"error": "not found"}, 404)
        if body.get("model") != "fake-pii:1b":
            return self._json({"error": f"model '{body.get('model')}' not found"}, 404)
        text = body["messages"][-1]["content"].split("TEXTO:", 1)[-1]
        items = [{"texto": t, "tipo": k} for t, k in TERMS.items() if re.search(rf"\b{re.escape(t)}\b", text)]
        items.append({"texto": "Fulano Inventado da Silva", "tipo": "NOME"})  # hallucination
        self._json({"model": body["model"], "message": {"role": "assistant", "content": json.dumps({"itens": items})},
                    "done": True})


def start(port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


if __name__ == "__main__":
    srv, url = start(int(sys.argv[1]) if len(sys.argv) > 1 else 11500)
    print("fake Ollama at", url)
    threading.Event().wait()
