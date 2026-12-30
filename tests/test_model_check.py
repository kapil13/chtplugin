"""Runs the script against a fake Ollama. No real model is involved."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts import model_check


class FakeOllama(BaseHTTPRequestHandler):
    dimensions = 1024

    def reply(self, *objects):
        self.send_response(200)
        self.end_headers()
        for o in objects:
            self.wfile.write(json.dumps(o).encode() + b"\n")

    def do_GET(self):
        self.reply({"models": [{"name": "m", "size": 6e9, "size_vram": 3e9}]})

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/api/embed":
            self.reply({"embeddings": [[0.0] * self.dimensions] * 2})
        else:
            self.reply({"message": {"content": "answer"}},
                       {"done": True, "eval_count": 10, "eval_duration": 2e9})

    def log_message(self, *args):
        pass


@pytest.fixture
def url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    FakeOllama.dimensions = 1024


def test_reports_timings(url, capsys):
    assert model_check.main(["--url", url]) == 0
    out = capsys.readouterr().out
    assert "5.0 tokens/s" in out and "3.0 GB of it on the GPU" in out


def test_wrong_embedding_size_fails(url):
    FakeOllama.dimensions = 8
    assert model_check.main(["--url", url]) == 1


def test_unreachable_ollama_fails_cleanly(capsys):
    assert model_check.main(["--url", "http://127.0.0.1:1"]) == 1
    assert "Failed:" in capsys.readouterr().err
