"""Serve the review page and keep every decision on disk.

A reviewer's work must not depend on one browser's storage: the page posts its decisions after
every change, the server writes them atomically and appends each save to a log, so nothing a
native speaker did is lost when a tab, browser or cache is reset. The HTML is read on every
request, so a regenerated page shows up on reload with all decisions in place.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .i18n import msg


def _write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def serve(html: Path, state_dir: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    state_path = state_dir / "review_state.json"
    decisions_path = state_dir / "decisions.json"
    log_path = state_dir / "review_log.jsonl"

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path in ("/", "/review.html"):
                self._send(200, html.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/state":
                body = state_path.read_bytes() if state_path.exists() else b"{}"
                self._send(200, body, "application/json; charset=utf-8")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/state":
                self._send(404, b"not found", "text/plain")
                return
            try:
                data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                state, export = data["state"], data["export"]
            except (ValueError, KeyError) as e:
                self._send(400, str(e).encode(), "text/plain")
                return
            _write_atomic(state_path, state)
            _write_atomic(decisions_path, export)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                    "state": state}, ensure_ascii=False) + "\n")
            self._send(200, b'{"ok":true}', "application/json")

        def log_message(self, *args) -> None:
            pass

    print(msg("serving", host=host, port=port, directory=state_dir), flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()
