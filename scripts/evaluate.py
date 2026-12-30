"""Measure retrieval against the documents in DATABASE_URL, with the real embedding model.

    python -m scripts.evaluate [--questions eval/questions.jsonl] [--out results.md]

A chunk is correct when it contains every "evidence" string of the question.
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from app import search
from app.config import load_settings
from app.db import connect
from app.embed import embed

TOPS = (1, 3, 5)


def contains(text: str, evidence: list[str]) -> bool:
    return all(part in text for part in evidence)


def rank_of(rows: list[dict], evidence: list[str]) -> int | None:
    """Place (from 1) of the first correct chunk, or None."""
    return next((n for n, row in enumerate(rows, 1) if contains(row["content"], evidence)), None)


def table(results: list[tuple[str, str, int | None]]) -> list[str]:
    """Markdown rows of top-1/3/5 counts from (method, question type, rank)."""
    lines = ["| Method | Type | Questions | Top 1 | Top 3 | Top 5 |", "|---|---|---|---|---|---|"]
    methods = list(dict.fromkeys(m for m, _, _ in results))
    kinds = list(dict.fromkeys(k for _, k, _ in results))
    for method in methods:
        for kind in [*kinds, "all"]:
            # "followup as asked" is shown on its own: rewriting follow-ups is not built yet.
            ranks = [r for m, k, r in results
                     if m == method and (k == kind or kind == "all" and k != "followup as asked")]
            hits = [sum(1 for r in ranks if r and r <= top) for top in TOPS]
            lines.append(f"| {method} | {kind} | {len(ranks)} | " + " | ".join(map(str, hits)) + " |")
    return lines


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", default="eval/questions.jsonl")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    load_dotenv(".env")
    settings = load_settings()
    questions = [json.loads(line) for line in Path(args.questions).read_text(encoding="utf-8").splitlines()
                 if line.strip()]

    def vector_of(text):
        return embed([text], settings.ollama_url, settings.embed_model, settings.extract_timeout)[0]

    results, misses, absent, times = [], [], [], []
    best = {"answerable": [], "not found": []}  # highest similarity per question
    with connect(settings.database_url) as conn:
        ready = [r[0] for r in conn.execute(f"SELECT c.content {search.FROM}")]
        documents = conn.execute("SELECT count(*) FROM documents WHERE status = 'ready'").fetchone()[0]
        vector_of("warm up")  # the first call loads the model
        for q in questions:
            evidence = q.get("evidence")
            if evidence and not any(contains(text, evidence) for text in ready):
                absent.append(q["question"])  # an ingestion or question-list fault, not a search miss
                continue
            asked = [(q["type"], q["question"])]
            if q["type"] == "followup":
                asked = [("followup as asked", q["question"]), ("followup rewritten", q["standalone"])]
            for kind, text in asked:
                start = time.perf_counter()
                vector = vector_of(text)
                middle = time.perf_counter()
                hybrid = search.search(conn, text, vector, settings.embed_model)
                end = time.perf_counter()
                times.append((middle - start, end - middle))
                meaning = search.vector_ids(conn, vector, settings.embed_model, 5)
                if kind != "followup as asked":
                    best["answerable" if evidence else "not found"].append((meaning[0][1], text))
                if not evidence:
                    continue
                words = [i for i, _ in search.keyword_ids(conn, text, 5)]
                for method, rows in (("meaning", search.chunk_rows(conn, [i for i, _ in meaning])),
                                     ("keyword", search.chunk_rows(conn, words)),
                                     ("combined", hybrid)):
                    rank = rank_of(rows, evidence)
                    results.append((method, kind, rank))
                    if method == "combined" and not rank:
                        misses.append(f"{kind}: {text} (top result: {rows[0]['document']} p{rows[0]['page']})"
                                      if rows else f"{kind}: {text} (nothing found)")

    lines = [f"Searched {len(ready)} chunks from {documents} ready documents, model {settings.embed_model}.",
             "", *table(results), "", "Missed by combined search (not in top 5):",
             *[f"- {m}" for m in misses or ["none"]], "",
             "Skipped, expected text is in no ready chunk:", *[f"- {a}" for a in absent or ["none"]], "",
             "Best similarity per question:", "", "| Questions | Lowest | Middle | Highest |", "|---|---|---|---|"]
    for name, values in best.items():
        if values:
            numbers = [v for v, _ in values]
            lines.append(f"| {name} | {min(numbers):.3f} | {statistics.median(numbers):.3f} | {max(numbers):.3f} |")
    lines += ["", "Each not-found question:",
              *[f"- {value:.3f} {text}" for value, text in sorted(best["not found"], reverse=True)],
              "", "Lowest answerable questions:",
              *[f"- {value:.3f} {text}" for value, text in sorted(best["answerable"])[:5]]]
    if times:
        lines += ["", "Time per question (middle / slowest): "
                  f"embedding {statistics.median(t[0] for t in times) * 1000:.0f} / {max(t[0] for t in times) * 1000:.0f} ms, "
                  f"combined search {statistics.median(t[1] for t in times) * 1000:.0f} / {max(t[1] for t in times) * 1000:.0f} ms"]
    report = "\n".join(lines) + "\n"
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
