"""The chat model in the local Ollama server."""
import json
import urllib.error
import urllib.request

from app.embed import Failed, Unreachable

MAX_ANSWER_TOKENS = 512

# Ignore system proxy settings: document text must go straight to the configured server.
_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def chat(system: str, user: str, url: str, model: str, num_ctx: int, timeout: float) -> str:
    body = json.dumps({
        "model": model, "stream": False, "think": False,
        # Fail if the prompt does not fit, instead of dropping part of it silently.
        "truncate": False, "shift": False,
        "options": {"num_ctx": num_ctx, "temperature": 0, "num_predict": MAX_ANSWER_TOKENS},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }).encode()
    request = urllib.request.Request(f"{url}/api/chat", body, {"Content-Type": "application/json"})
    try:
        with _open(request, timeout=timeout) as response:
            return json.load(response)["message"]["content"].strip()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise Unreachable(f"The chat model '{model}' is not installed in Ollama.") from None
        raise Failed("The chat model could not answer.") from None
    except TimeoutError:
        raise Failed("The chat model took too long.") from None
    except OSError:
        raise Unreachable("The chat service (Ollama) cannot be reached.") from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Failed("The chat model sent an unreadable answer.") from None
