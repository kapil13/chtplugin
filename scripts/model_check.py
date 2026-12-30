"""Measure the models on this machine. Needs only Python and a running Ollama.

    python scripts/model_check.py --chat gemma4:e4b-it-qat --embed bge-m3

Prints timings and answers. A person who knows the language must judge the answers.
"""
import argparse
import json
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

QUESTIONS = {
    "English": "Name three documents usually needed for college admission.",
    "Hindi": "कॉलेज में प्रवेश के लिए आमतौर पर कौन से तीन दस्तावेज़ चाहिए?",
    "Hinglish": "BTech admission ke liye kaun se documents chahiye?",
}


def call(url, path, body=None, timeout=600):
    data = None if body is None else json.dumps(body).encode()
    return urlopen(Request(url + path, data=data, headers={"Content-Type": "application/json"}), timeout=timeout)


def ask(url, model, question, num_ctx):
    body = {
        "model": model,
        "messages": [{"role": "user", "content": question}],
        "think": False,
        "options": {"num_ctx": num_ctx},
    }
    start = time.perf_counter()
    first, parts, last = None, [], {}
    with call(url, "/api/chat", body) as response:
        for line in response:
            last = json.loads(line)
            if "error" in last:
                raise RuntimeError(last["error"])
            text = last.get("message", {}).get("content", "")
            if text:
                first = first or time.perf_counter() - start
                parts.append(text)
    if not last.get("done"):
        raise RuntimeError("the answer stopped early")
    seconds = last.get("eval_duration", 0) / 1e9
    return {
        "first_words_s": round(first, 1) if first else None,
        "total_s": round(time.perf_counter() - start, 1),
        "tokens_per_s": round(last.get("eval_count", 0) / seconds, 1) if seconds else None,
        "answer": "".join(parts),
    }


def embed(url, model):
    body = {"model": model, "input": ["admission fee", "प्रवेश शुल्क"], "truncate": False,
            "options": {"num_gpu": 0}}  # keep the small GPU for the chat model
    start = time.perf_counter()
    with call(url, "/api/embed", body) as response:
        vectors = json.load(response)["embeddings"]
    return [len(v) for v in vectors], round(time.perf_counter() - start, 1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    parser.add_argument("--chat", default="gemma4:e4b-it-qat")
    parser.add_argument("--embed", default="bge-m3")
    parser.add_argument("--num-ctx", type=int, default=4096)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows console

    try:
        sizes, seconds = embed(args.url, args.embed)
        ok = sizes == [1024, 1024]
        print(f"Embeddings: {args.embed}, sizes {sizes} ({'OK' if ok else 'WRONG, expected 1024'}), {seconds}s")
        # The first question includes loading the model.
        for language, question in QUESTIONS.items():
            r = ask(args.url, args.chat, question, args.num_ctx)
            print(f"\n{language}: first words {r['first_words_s']}s, total {r['total_s']}s, "
                  f"{r['tokens_per_s']} tokens/s\n{r['answer']}")
        with call(args.url, "/api/ps") as response:
            for m in json.load(response).get("models", []):
                print(f"\nLoaded: {m['name']}: {m.get('size', 0) / 1e9:.1f} GB, "
                      f"{m.get('size_vram', 0) / 1e9:.1f} GB of it on the GPU")
    except (URLError, OSError, RuntimeError, KeyError, ValueError) as exc:
        detail = exc.read().decode(errors="replace") if hasattr(exc, "read") else exc
        print(f"Failed: {detail}", file=sys.stderr)
        return 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
