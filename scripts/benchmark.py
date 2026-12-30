"""Measure ingestion on this machine with your own PDFs.

    python -m scripts.benchmark file.pdf [...] [--workers 2] [--truth file.txt] [--embed] [--database]

--truth     correct text of the (single) PDF, to get the character error rate. Use a few pages.
--embed     time the real embedding model in Ollama
--database  time saving and exact search, using a temporary table in DATABASE_URL
"""
import argparse
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from app import documents, extract
from app.chunk import chunks
from app.config import load_settings
from app.db import connect
from app.embed import embed


def error_rate(truth: str, got: str) -> float:
    """Character error rate: edits needed / characters in the truth. Ignores spacing differences."""
    truth, got = " ".join(truth.split()), " ".join(got.split())
    row = list(range(len(got) + 1))
    for i, a in enumerate(truth, 1):
        previous, row[0] = row[0], i
        for j, b in enumerate(got, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (a != b))
    return row[-1] / max(len(truth), 1)


def peak_child_mb() -> str:
    try:
        import resource  # not on Windows
    except ImportError:
        return "not measured (use Task Manager)"
    return f"{resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024:.0f} MB"


def read(settings, path, workers):
    total = documents.run_extractor(settings, "count", path, 100_000)["pages"]
    starts = range(0, total, settings.pages_per_job)
    with ThreadPoolExecutor(workers) as pool:
        parts = pool.map(lambda first: documents.run_extractor(
            settings, "pages", path, first, min(first + settings.pages_per_job, total))["data"], starts)
        return [page for part in parts for page in part]


def timed(function, *args):
    start = time.perf_counter()
    result = function(*args)
    return result, max(time.perf_counter() - start, 1e-6)


def database_times(url, count):
    vectors = [f"[{','.join(f'{random.random():.4f}' for _ in range(1024))}]" for _ in range(count)]
    with connect(url) as conn:
        conn.execute("CREATE TEMP TABLE bench (id int, content text, embedding vector(1024))")
        with conn.cursor() as cursor:
            _, insert = timed(cursor.executemany, "INSERT INTO bench VALUES (%s, %s, %s::vector)",
                              [(n, "x" * 1500, v) for n, v in enumerate(vectors)])
        _, search = timed(lambda: conn.execute(
            "SELECT id FROM bench ORDER BY embedding <=> %s::vector LIMIT 5", (vectors[0],)).fetchall())
    return insert, search


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pdfs", nargs="+")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--truth")
    parser.add_argument("--embed", action="store_true")
    parser.add_argument("--database", action="store_true")
    args = parser.parse_args(argv)
    load_dotenv(".env")
    import os
    settings = load_settings({"DATABASE_URL": "unused", **os.environ})

    for path in args.pdfs:
        path = os.path.abspath(path)
        print(f"\n{os.path.basename(path)}")
        pages, seconds = timed(read, settings, path, args.workers)
        print(f"  read        {len(pages)} pages in {seconds:.1f} s = {len(pages) / seconds * 60:.0f} pages/min "
              f"({args.workers} at once), {sum(p['ocr'] for p in pages)} by OCR, "
              f"{sum(p['ocr_failed'] for p in pages)} OCR failures")
        print(f"  peak memory of one reader process so far: {peak_child_mb()}")
        try:
            result, seconds = timed(extract.finish, pages)
        except extract.Rejected as exc:
            print(f"  rejected: {exc}")
            continue
        pieces, chunk_seconds = timed(chunks, result["blocks"])
        print(f"  assemble    {len(result['blocks'])} blocks in {seconds:.2f} s")
        print(f"  chunk       {len(pieces)} chunks in {chunk_seconds:.2f} s")
        if args.truth:
            with open(args.truth, encoding="utf-8") as file:
                got = " ".join(" ".join([*b["heading"][-1:], b["content"]]) for b in result["blocks"])
                print(f"  character error rate {error_rate(file.read(), got):.1%}")
        if args.embed:
            size = settings.embed_batch_size
            texts = [c["content"] for c in pieces[:size * 4]]
            embed(texts[:1], settings.ollama_url, settings.embed_model, settings.extract_timeout)  # load the model
            _, seconds = timed(lambda: [embed(texts[i:i + size], settings.ollama_url, settings.embed_model,
                                              settings.extract_timeout) for i in range(0, len(texts), size)])
            rate = len(texts) / seconds
            print(f"  embed       {rate:.1f} chunks/s on {len(texts)} chunks; "
                  f"whole file about {len(pieces) / rate / 60:.1f} min (estimate)")
        if args.database:
            insert, search = database_times(settings.database_url, len(pieces))
            print(f"  database    save {len(pieces)} rows {insert:.1f} s, one exact search {search * 1000:.0f} ms")


if __name__ == "__main__":
    sys.exit(main())
