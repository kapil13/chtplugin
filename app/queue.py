"""A small durable job queue in PostgreSQL. A job may run more than once, so results are only
saved through `locked()`, which refuses a worker that no longer holds the job."""
from contextlib import contextmanager
from typing import NamedTuple

MAX_ATTEMPTS = 3
RETRY_SECONDS = 30  # times the attempt number
INTERRUPTED = "Processing was interrupted."


class Job(NamedTuple):
    id: int
    document_id: int
    kind: str
    first_page: int
    last_page: int
    attempts: int


class Lost(Exception):
    """The job was taken over, or its document was deleted. Save nothing."""


def add(conn, document_id: int, kind: str, first_page: int = 0, last_page: int = 0) -> None:
    conn.execute(
        "INSERT INTO jobs (document_id, kind, first_page, last_page) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT DO NOTHING",
        (document_id, kind, first_page, last_page),
    )


def claim(conn, worker: str, lease_seconds: int) -> Job | None:
    """Take the next due job. conn must be in autocommit mode."""
    # A job that keeps killing its worker must not be retried for ever.
    with conn.transaction():
        dead = conn.execute(
            "UPDATE jobs SET status = 'failed', error = %s WHERE id IN ("
            "  SELECT id FROM jobs WHERE status = 'running' AND locked_until < now() AND attempts >= %s"
            "  FOR UPDATE SKIP LOCKED) RETURNING document_id",
            (INTERRUPTED, MAX_ATTEMPTS),
        ).fetchall()
        for (document_id,) in dead:
            fail_document(conn, document_id, INTERRUPTED)
    # Ordering by page number takes turns between documents, so a small file
    # does not wait behind all of a 1,000-page one.
    row = conn.execute(
        "UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_by = %s, "
        "locked_until = now() + make_interval(secs => %s) WHERE id = ("
        "  SELECT id FROM jobs WHERE (status = 'pending' AND run_after <= now())"
        "  OR (status = 'running' AND locked_until < now() AND attempts < %s)"
        "  ORDER BY kind <> 'plan', first_page, document_id, id LIMIT 1 FOR UPDATE SKIP LOCKED"
        ") RETURNING id, document_id, kind, first_page, last_page, attempts",
        (worker, lease_seconds, MAX_ATTEMPTS),
    ).fetchone()
    return Job(*row) if row else None


@contextmanager
def locked(conn, job: Job):
    """A transaction in which the document is locked and the job is still ours."""
    with conn.transaction():
        # Always lock the document before its jobs, the same order a delete uses.
        document = conn.execute(
            "SELECT replaces_id FROM documents WHERE id = %s FOR UPDATE", (job.document_id,)
        ).fetchone()
        held = document and conn.execute(
            "SELECT 1 FROM jobs WHERE id = %s AND attempts = %s AND status = 'running' FOR UPDATE",
            (job.id, job.attempts),
        ).fetchone()
        if not held:
            raise Lost
        yield document


def done(conn, job: Job) -> None:
    conn.execute("UPDATE jobs SET status = 'done', error = NULL, locked_until = NULL WHERE id = %s",
                 (job.id,))


def again(conn, job: Job, page: int, wait_seconds: int = 0) -> None:
    """Put a job back that has not failed. `page` decides its turn among other documents."""
    conn.execute(
        "UPDATE jobs SET status = 'pending', attempts = 0, locked_until = NULL, first_page = %s, "
        "run_after = now() + make_interval(secs => %s) WHERE id = %s",
        (page, wait_seconds, job.id),
    )


def fail_document(conn, document_id: int, message: str) -> None:
    conn.execute("UPDATE documents SET status = 'failed', error = %s WHERE id = %s",
                 (message, document_id))
    # Other workers on this document lose their jobs, so they cannot change it any more.
    conn.execute("DELETE FROM jobs WHERE document_id = %s AND status <> 'failed'", (document_id,))
    conn.execute("DELETE FROM pages WHERE document_id = %s", (document_id,))


def failed(conn, job: Job, message: str, permanent: bool) -> None:
    """Queue the job again after a wait, or give up on the document."""
    with locked(conn, job):
        final = permanent or job.attempts >= MAX_ATTEMPTS
        conn.execute(
            "UPDATE jobs SET status = %s, error = %s, locked_until = NULL, "
            "run_after = now() + make_interval(secs => %s) WHERE id = %s",
            ("failed" if final else "pending", message, RETRY_SECONDS * job.attempts, job.id),
        )
        if final:
            fail_document(conn, job.document_id, message)
        else:
            conn.execute("UPDATE documents SET error = %s WHERE id = %s", (message, job.document_id))
