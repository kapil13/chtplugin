"""Stored PDFs and the stages that process them: plan, extract (in page parts), assemble, embed."""
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from psycopg.types.json import Jsonb

from app import extract, queue
from app.chunk import chunks, passages
from app.config import Settings
from app.embed import Failed, Unreachable, embed

log = logging.getLogger("saarthiai")
ROOT = Path(__file__).resolve().parent.parent
ORPHAN_AGE = 3600  # leave recent files alone: an upload may still be in progress


class Temporary(Exception):
    """Worth trying again. The message is shown to the admin."""


def folder(settings: Settings) -> Path:
    path = settings.data_dir.resolve() / "documents"
    path.mkdir(parents=True, exist_ok=True)
    return path


def remove_file(settings: Settings, name: str) -> None:
    try:
        (folder(settings) / name).unlink(missing_ok=True)
    except OSError:  # Windows refuses while the file is open. remove_orphans gets it later.
        log.warning("could not delete %s yet", name)


def remove_orphans(conn, settings: Settings) -> None:
    """Delete files that no row points to, left by a crash or a locked file."""
    known = {row[0] for row in conn.execute("SELECT file_path FROM documents")}
    for path in folder(settings).iterdir():
        if path.name not in known and time.time() - path.stat().st_mtime > ORPHAN_AGE:
            remove_file(settings, path.name)


def run_extractor(settings: Settings, *args) -> dict:
    """Open the PDF in a separate process, so a hostile file cannot hang or crash the worker."""
    # The process that opens untrusted files does not get the database password.
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    env.update(TESSERACT_CMD=settings.tesseract_cmd, OCR_LANGUAGES=settings.ocr_languages)
    try:
        done = subprocess.run(
            [sys.executable, "-m", "app.extract", *map(str, args)],
            cwd=ROOT, env=env, capture_output=True, timeout=settings.extract_timeout,
        )
    except subprocess.TimeoutExpired:
        raise Temporary("Reading the PDF took too long.") from None
    if done.returncode:
        log.error("extractor failed: %s", done.stderr.decode(errors="replace")[-2000:])
        raise Temporary("The PDF reader stopped unexpectedly.")
    result = json.loads(done.stdout)
    if "rejected" in result:
        raise extract.Rejected(result["rejected"])
    return result


def file_of(conn, settings: Settings, document_id: int) -> Path:
    row = conn.execute("SELECT file_path FROM documents WHERE id = %s", (document_id,)).fetchone()
    if not row:
        raise queue.Lost
    return folder(settings) / row[0]


def plan(conn, settings: Settings, job: queue.Job) -> None:
    """Check the file and queue one job per group of pages."""
    path = file_of(conn, settings, job.document_id)
    pages = run_extractor(settings, "count", path, settings.max_pdf_pages)["pages"]
    with queue.locked(conn, job):
        conn.execute("UPDATE documents SET status = 'processing', pages = %s, error = NULL "
                     "WHERE id = %s", (pages, job.document_id))
        for first in range(0, pages, settings.pages_per_job):
            queue.add(conn, job.document_id, "extract", first, min(first + settings.pages_per_job, pages))
        queue.done(conn, job)


def extract_part(conn, settings: Settings, job: queue.Job) -> None:
    path = file_of(conn, settings, job.document_id)
    data = run_extractor(settings, "pages", path, job.first_page, job.last_page)["data"]
    with queue.locked(conn, job):
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO pages (document_id, page, data) VALUES (%s, %s, %s) "
                "ON CONFLICT (document_id, page) DO UPDATE SET data = EXCLUDED.data",
                [(job.document_id, job.first_page + n, Jsonb(page)) for n, page in enumerate(data)],
            )
        queue.done(conn, job)
        conn.execute("UPDATE documents SET error = NULL WHERE id = %s", (job.document_id,))
        # The document lock makes sure exactly one worker sees the last part finish.
        if not conn.execute("SELECT 1 FROM jobs WHERE document_id = %s AND kind = 'extract' "
                            "AND status <> 'done'", (job.document_id,)).fetchone():
            queue.add(conn, job.document_id, "assemble")


def assemble(conn, settings: Settings, job: queue.Job) -> None:
    """Turn the pages into blocks. Blocks, status and replacement change together, or not at all."""
    pages = [row[0] for row in conn.execute(
        "SELECT data FROM pages WHERE document_id = %s ORDER BY page", (job.document_id,))]
    result = extract.finish(pages)
    with queue.locked(conn, job) as (replaces,):
        conn.execute("DELETE FROM blocks WHERE document_id = %s", (job.document_id,))
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO blocks (document_id, position, page, kind, heading, content) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                [(job.document_id, n, b["page"], b["kind"], b["heading"], b["content"])
                 for n, b in enumerate(result["blocks"])],
            )
        conn.execute("DELETE FROM chunks WHERE document_id = %s", (job.document_id,))
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO chunks (document_id, page, page_end, position, kind, heading, content) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                [(job.document_id, c["page"], c["page_end"], n, c["kind"], c["heading"], c["content"])
                 for n, c in enumerate(chunks(result["blocks"]))],
            )
        conn.execute("DELETE FROM pages WHERE document_id = %s", (job.document_id,))
        conn.execute("UPDATE documents SET warnings = %s WHERE id = %s",
                     (result["warnings"], job.document_id))
        queue.done(conn, job)
        queue.add(conn, job.document_id, "embed")


def with_heading(heading: list[str], text: str) -> str:
    return " > ".join(heading) + "\n" + text if heading else text


def embed_passages(batch: list[tuple], settings: Settings, known: dict) -> list[tuple]:
    """Rows for the passages table, from (chunk id, heading, content) rows.

    `known` maps texts already embedded to their vectors: a one-sentence chunk costs nothing more.
    """
    parts = [(chunk, n, text, with_heading(heading, text))
             for chunk, heading, content in batch for n, text in enumerate(passages(content))]
    new = list(dict.fromkeys(full for *_, full in parts if full not in known))
    size, vectors = settings.embed_batch_size, dict(known)
    for first in range(0, len(new), size):
        group = new[first:first + size]
        vectors.update(zip(group, embed(group, settings.ollama_url, settings.embed_model,
                                        settings.extract_timeout)))
    return [(chunk, n, text, json.dumps(vectors[full]), settings.embed_model) for chunk, n, text, full in parts]


def save_passages(cursor, rows: list[tuple]) -> None:
    cursor.executemany(
        "INSERT INTO passages (chunk_id, position, content, embedding, embed_model) "
        "VALUES (%s, %s, %s, %s::vector, %s) ON CONFLICT (chunk_id, position) DO NOTHING", rows)


def embed_part(conn, settings: Settings, job: queue.Job) -> None:
    """Embed one batch of chunks, then go back in the queue. Finished batches are never redone."""
    batch = conn.execute(
        "SELECT id, heading, content FROM chunks WHERE document_id = %s AND embedding IS NULL "
        "ORDER BY position LIMIT %s", (job.document_id, settings.embed_batch_size),
    ).fetchall()
    texts = [with_heading(heading, content) for _, heading, content in batch]
    vectors = embed(texts, settings.ollama_url, settings.embed_model,
                    settings.extract_timeout) if batch else []
    parts = embed_passages(batch, settings, dict(zip(texts, vectors)))
    old_file = None
    with queue.locked(conn, job) as (replaces,):
        with conn.cursor() as cursor:
            cursor.executemany(
                "UPDATE chunks SET embedding = %s::vector, embed_model = %s WHERE id = %s",
                [(json.dumps(vector), settings.embed_model, row[0]) for row, vector in zip(batch, vectors)],
            )
            save_passages(cursor, parts)  # with its chunk, so a retry neither loses nor repeats any
        conn.execute("UPDATE documents SET error = NULL WHERE id = %s", (job.document_id,))
        left = conn.execute("SELECT min(page) FROM chunks WHERE document_id = %s AND embedding IS NULL",
                            (job.document_id,)).fetchone()[0]
        if left is None:
            queue.done(conn, job)
            old_file = ready(conn, job.document_id, replaces)
        else:
            queue.again(conn, job, left - 1)
    if old_file:
        remove_file(settings, old_file)


def ready(conn, document_id: int, replaces: int | None) -> str | None:
    """Mark ready and remove the document it replaces. Returns that file, to delete after commit."""
    conn.execute("UPDATE documents SET status = 'ready', error = NULL WHERE id = %s", (document_id,))
    if not replaces:
        return None
    old = conn.execute("DELETE FROM documents WHERE id = %s RETURNING file_path", (replaces,)).fetchone()
    return old and old[0]


STAGES = {"plan": plan, "extract": extract_part, "assemble": assemble, "embed": embed_part}


def lease_seconds(settings: Settings) -> int:
    return settings.extract_timeout + 60  # longer than any step is allowed to take


def run_one(conn, settings: Settings, worker: str = "worker") -> queue.Job | None:
    """Run the next due job. None if there was nothing to do. conn must be in autocommit mode."""
    job = queue.claim(conn, worker, lease_seconds(settings))
    if not job:
        return None
    started, outcome = time.monotonic(), "done"
    try:
        try:
            STAGES[job.kind](conn, settings, job)
        except queue.Lost:
            raise
        except Unreachable as exc:
            outcome = "waiting"
            with queue.locked(conn, job):
                queue.again(conn, job, job.first_page, wait_seconds=queue.RETRY_SECONDS)
                conn.execute("UPDATE documents SET error = %s WHERE id = %s",
                             (f"Waiting: {exc}", job.document_id))
        except (extract.Rejected, Temporary, Failed) as exc:
            outcome = "failed"
            queue.failed(conn, job, str(exc), permanent=isinstance(exc, extract.Rejected))
        except Exception:
            outcome = "error"
            log.exception("document %s: %s failed", job.document_id, job.kind)
            queue.failed(conn, job, "Processing failed.", permanent=False)
    except queue.Lost:
        outcome = "lost"
    log.info("job=%s document=%s kind=%s first_page=%s attempt=%s outcome=%s seconds=%.2f",
             job.id, job.document_id, job.kind, job.first_page, job.attempts, outcome,
             time.monotonic() - started)
    return job
