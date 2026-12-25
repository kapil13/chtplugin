"""Embeddings from the local Ollama server. To use another engine, replace `embed`."""
import json
import urllib.error
import urllib.request

DIMENSIONS = 1024  # must match chunks.embedding

# Ignore system proxy settings: document text must go straight to the configured server.
_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


class Unreachable(Exception):
    """The server or model is not available. Wait for it; the document is fine."""


class Failed(Exception):
    """The server answered but could not embed these texts."""


def embed(texts: list[str], url: str, model: str, timeout: float) -> list[list[float]]:
    body = json.dumps({"model": model, "input": texts, "truncate": False}).encode()
    request = urllib.request.Request(f"{url}/api/embed", body, {"Content-Type": "application/json"})
    try:
        with _open(request, timeout=timeout) as response:
            vectors = json.load(response)["embeddings"]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise Unreachable(f"The embedding model '{model}' is not installed in Ollama.") from None
        raise Failed("The embedding service could not process this document.") from None
    except TimeoutError:
        raise Failed("The embedding service took too long.") from None
    except OSError:
        raise Unreachable("The embedding service (Ollama) cannot be reached.") from None
    except (ValueError, KeyError):
        raise Failed("The embedding service sent an unreadable answer.") from None
    if len(vectors) != len(texts) or any(len(v) != DIMENSIONS for v in vectors):
        raise Failed(f"The embedding model must give {DIMENSIONS} numbers per text.")
    return vectors
