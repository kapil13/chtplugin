import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.embed import Failed, Unreachable, embed


@pytest.fixture
def ollama(monkeypatch):
    """A stand-in server. `answer` is what it replies with."""
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")  # must be ignored
    state = {"status": 200, "answer": None, "asked": None}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            state["asked"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            body = json.dumps(state["answer"]).encode()
            self.send_response(state["status"])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()


def call(state):
    return embed(["नमस्ते", "hi"], state["url"], "bge-m3", 5)


def test_sends_the_batch_and_returns_vectors(ollama):
    ollama["answer"] = {"embeddings": [[0.5] * 1024] * 2}
    assert len(call(ollama)) == 2
    assert ollama["asked"] == {"model": "bge-m3", "input": ["नमस्ते", "hi"], "truncate": False}


@pytest.mark.parametrize("status, answer, error", [
    (404, {}, Unreachable), (500, {}, Failed), (200, {}, Failed),
    (200, {"embeddings": [[0.5] * 1024]}, Failed), (200, {"embeddings": [[0.5] * 3] * 2}, Failed),
])
def test_bad_answers(ollama, status, answer, error):
    ollama.update(status=status, answer=answer)
    with pytest.raises(error):
        call(ollama)


def test_server_not_running():
    with pytest.raises(Unreachable):
        embed(["a"], "http://127.0.0.1:1", "bge-m3", 5)
