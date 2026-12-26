import json
import socket
import threading
import urllib.request
from functools import partial
from http.server import ThreadingHTTPServer

import pytest

import locqa.review_server as rs


@pytest.fixture
def review_servers(monkeypatch):
    servers = []

    class Capture(ThreadingHTTPServer):
        def __init__(self, addr, handler):
            super().__init__(("127.0.0.1", 0), handler)
            servers.append(self)

        def serve_forever(self, *a, **k):
            threading.Thread(target=partial(ThreadingHTTPServer.serve_forever, self), daemon=True).start()

    monkeypatch.setattr(rs, "ThreadingHTTPServer", Capture)
    try:
        yield servers
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
            with socket.socket() as check:
                check.settimeout(1)
                assert check.connect_ex(server.server_address) != 0


def test_decisions_survive_on_disk(tmp_path, review_servers):
    html = tmp_path / "review.html"
    html.write_text("<!doctype html><title>t</title>", encoding="utf-8")
    rs.serve(html, tmp_path / "state")
    base = f"http://127.0.0.1:{review_servers[0].server_address[1]}"
    assert json.loads(urllib.request.urlopen(base + "/state").read()) == {}
    body = json.dumps({"state": {"reviewer": "native", "decisions": {"k": {"action": "accept"}}},
                       "export": {"reviewer": "native", "decisions": [{"key": "k", "action": "accept"}]}}).encode()
    req = urllib.request.Request(base + "/state", data=body, headers={"Content-Type": "application/json"})
    assert urllib.request.urlopen(req).status == 200
    assert json.loads(urllib.request.urlopen(base + "/state").read())["decisions"]["k"]["action"] == "accept"
    assert json.loads((tmp_path / "state" / "decisions.json").read_text())["decisions"][0]["key"] == "k"
    assert len((tmp_path / "state" / "review_log.jsonl").read_text().splitlines()) == 1
    assert urllib.request.urlopen(base + "/").read().startswith(b"<!doctype html>")
