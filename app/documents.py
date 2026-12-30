"""Stored PDFs and the background job that extracts them. The documents table is the job list."""
import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from app.config import Settings
from app.db import connect

log = logging.getLogger("saarthiai")
ROOT = Path(__file__).resolve().parent.parent
MAX_ATTEMPTS = 3
RETRY_SECONDS = 30  # times the attempt number
ORPHAN_AGE = 3600  # leave recent files alone: an upload may still be in progress


class Temporary(Exception):
    """Worth trying again. The message is shown to the admin."""


class Permanent(Exception):
    """Trying again cannot help. The message is shown to the admin."""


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


def run_extractor(settings: Settings, path: Path) -> dict:
    """Extract in a separate process, so a hostile PDF cannot hang or crash the app."""
    # The process that opens untrusted files does not get the database password.
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    try:
        done = subprocess.run(
            [sys.executable, "-m", "app.extract", str(path), str(settings.max_pdf_pages)],
            cwd=ROOT, env=env, capture_output=True, timeout=settings.extract_timeout,
        )
    except subprocess.TimeoutExpired:
        raise Temporary("Reading the PDF took too long.") from None
    if done.returncode:
        log.error("extractor failed: %s", done.stderr.decode(errors="replace")[-2000:])
        raise Temporary("The PDF reader stopped unexpectedly.")
    result = json.loads(done.stdout)
    if "rejected" in result:
        raise Permanent(result["rejected"])
    return result


def recover(conn) -> None:
    """Rows left 'processing' were interrupted. Call only while holding the worker lock."""
    conn.execute(
        "UPDATE documents SET status = CASE WHEN attempts >= %s THEN 'failed' ELSE 'pending' END, "
        "error = 'Processing was interrupted.' WHERE status = 'processing'",
        (MAX_ATTEMPTS,),
    )


def claim(conn):
    """The oldest document that is due, marked as processing: (id, file, attempts) or None."""
    return conn.execute(
        "UPDATE documents SET status = 'processing', attempts = attempts + 1 WHERE id = ("
        "  SELECT id FROM documents WHERE status = 'pending' AND next_attempt_at <= now()"
        "  ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"
        ") RETURNING id, file_path, attempts"
    ).fetchone()


def save(conn, settings: Settings, document_id: int, result: dict) -> None:
    """All blocks, the status and the replacement change together, or not at all."""
    old_file = None
    with conn.transaction():
        row = conn.execute(
            "SELECT replaces_id FROM documents WHERE id = %s FOR UPDATE", (document_id,)
        ).fetchone()
        if not row:
            return  # deleted while we were reading it
        conn.execute("DELETE FROM blocks WHERE document_id = %s", (document_id,))
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO blocks (document_id, position, page, kind, heading, content) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                [(document_id, n, b["page"], b["kind"], b["heading"], b["content"])
                 for n, b in enumerate(result["blocks"])],
            )
        conn.execute(
            "UPDATE documents SET status = 'ready', error = NULL, pages = %s, warnings = %s "
            "WHERE id = %s",
            (result["pages"], result["warnings"], document_id),
        )
        if row[0]:
            old = conn.execute(
                "DELETE FROM documents WHERE id = %s RETURNING file_path", (row[0],)
            ).fetchone()
            old_file = old and old[0]
    if old_file:
        remove_file(settings, old_file)


def process_next(conn, settings: Settings) -> bool:
    """Process one due document. False if there was none. conn must be in autocommit mode."""
    job = claim(conn)
    if not job:
        return False
    document_id, name, attempts = job
    try:
        save(conn, settings, document_id, run_extractor(settings, folder(settings) / name))
        log.info("document %s processed", document_id)
    except Exception as exc:
        final = isinstance(exc, Permanent) or attempts >= MAX_ATTEMPTS
        message = str(exc) if isinstance(exc, (Permanent, Temporary)) else "Processing failed."
        if message == "Processing failed.":
            log.exception("document %s failed", document_id)
        conn.execute(
            "UPDATE documents SET status = %s, error = %s, "
            "next_attempt_at = now() + make_interval(secs => %s) WHERE id = %s",
            ("failed" if final else "pending", message, RETRY_SECONDS * attempts, document_id),
        )
    return True


class Worker(threading.Thread):
    """One document at a time. A database lock allows only one worker, even with two processes."""

    def __init__(self, settings: Settings):
        super().__init__(name="documents", daemon=True)
        self.settings = settings
        self.stopping = threading.Event()

    def run(self):
        while not self.stopping.is_set():
            try:
                with connect(self.settings.database_url, autocommit=True) as conn:
                    self.work(conn)
            except Exception:
                log.exception("document worker error, retrying")
                self.stopping.wait(10)

    def work(self, conn):
        while not conn.execute("SELECT pg_try_advisory_lock(hashtext('saarthiai.worker'))").fetchone()[0]:
            if self.stopping.wait(10):
                return
        remove_orphans(conn, self.settings)
        while not self.stopping.is_set():
            recover(conn)  # also picks up a job whose failure could not be recorded
            if not process_next(conn, self.settings):
                self.stopping.wait(2)

    def stop(self):
        self.stopping.set()
        self.join(timeout=10)
