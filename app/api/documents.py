"""Admin endpoints for PDFs. The PDF is the raw request body, so login is checked before it is read."""
import hashlib
import logging
import unicodedata
import uuid

import psycopg
from fastapi import Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from app import documents, queue
from app.api.admin import private, require_admin
from app.db import connect

log = logging.getLogger("saarthiai")
COLUMNS = ("id", "filename", "size_bytes", "status", "error", "warnings", "pages",
           "replaces_id", "created_at")
PROGRESS = ("stage", "parts_done", "parts_total", "chunks_done", "chunks_total")


def clean_filename(name: str) -> str:
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf") or c in "\u200c\u200d")
    return name.strip()[:200] or "document.pdf"


async def receive(request: Request) -> tuple[str, str, int]:
    """Stream the body to a new file. Returns (file name, sha256, size)."""
    settings = request.app.state.settings
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/pdf":
        raise HTTPException(415, "Send a PDF with Content-Type: application/pdf.")
    limit = settings.max_upload_mb * 1024 * 1024
    name = f"{uuid.uuid4().hex}.pdf"
    path = documents.folder(settings) / name
    digest, size, head, complete = hashlib.sha256(), 0, b"", False
    try:
        with path.open("xb") as out:
            async for part in request.stream():
                size += len(part)
                if size > limit:
                    raise HTTPException(413, f"The file is larger than {settings.max_upload_mb} MB.")
                head = (head + part)[:1024]
                digest.update(part)
                await run_in_threadpool(out.write, part)
        if b"%PDF-" not in head:
            raise HTTPException(415, "The file is not a PDF.")
        complete = True
    finally:
        if not complete:
            documents.remove_file(settings, name)
    return name, digest.hexdigest(), size


def add(settings, filename: str, name: str, sha256: str, size: int, replaces: int | None) -> dict:
    try:
        with connect(settings.database_url) as conn:
            old_file = None
            if replaces is not None:
                old = conn.execute(
                    "SELECT status FROM documents WHERE id = %s FOR UPDATE", (replaces,)
                ).fetchone()
                if not old:
                    raise HTTPException(404, "No such document.")
                if old[0] in ("pending", "processing"):
                    raise HTTPException(409, "Wait until this document is processed, or delete it.")
                waiting = conn.execute(
                    "SELECT id, status, file_path FROM documents WHERE replaces_id = %s", (replaces,)
                ).fetchone()
                if waiting:
                    if waiting[1] != "failed":
                        raise HTTPException(409, "A replacement is already being processed.")
                    conn.execute("DELETE FROM documents WHERE id = %s", (waiting[0],))
                    old_file = waiting[2]
            row = conn.execute(
                "INSERT INTO documents (filename, file_path, sha256, size_bytes, replaces_id) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (sha256) DO NOTHING RETURNING id",
                (filename, name, sha256, size, replaces),
            ).fetchone()
            if not row:
                same = conn.execute("SELECT id FROM documents WHERE sha256 = %s", (sha256,)).fetchone()
                raise HTTPException(409, f"This file is already uploaded (document {same[0]}).")
            queue.add(conn, row[0], "plan")  # in the same transaction, so no upload is forgotten
    except psycopg.errors.UniqueViolation:  # two replacements at the same moment
        documents.remove_file(settings, name)
        raise HTTPException(409, "A replacement is already being processed.") from None
    except BaseException:
        documents.remove_file(settings, name)
        raise
    if old_file:
        documents.remove_file(settings, old_file)
    log.info("document %s uploaded", row[0])
    return {"id": row[0], "status": "pending"}


@private.post("/documents", status_code=201)
async def upload(request: Request, filename: str, admin=Depends(require_admin)):
    saved = await receive(request)
    return await run_in_threadpool(add, request.app.state.settings, clean_filename(filename), *saved, None)


@private.put("/documents/{document_id}", status_code=201)
async def replace(document_id: int, request: Request, filename: str, admin=Depends(require_admin)):
    saved = await receive(request)
    return await run_in_threadpool(
        add, request.app.state.settings, clean_filename(filename), *saved, document_id
    )


@private.get("/documents")
def list_documents(request: Request):
    with connect(request.app.state.settings.database_url) as conn:
        rows = conn.execute(
            f"SELECT {', '.join('d.' + c for c in COLUMNS)}, "
            "min(j.kind) FILTER (WHERE j.status IN ('pending', 'running', 'failed')), "
            "count(j.id) FILTER (WHERE j.kind = 'extract' AND j.status = 'done'), "
            "count(j.id) FILTER (WHERE j.kind = 'extract'), "
            "(SELECT count(embedding) FROM chunks c WHERE c.document_id = d.id), "
            "(SELECT count(*) FROM chunks c WHERE c.document_id = d.id) "
            "FROM documents d LEFT JOIN jobs j ON j.document_id = d.id "
            "GROUP BY d.id ORDER BY d.id DESC"
        ).fetchall()
    return [dict(zip(COLUMNS + PROGRESS, row)) for row in rows]


@private.get("/documents/{document_id}/text")
def preview(document_id: int, request: Request):
    """What was extracted, so the admin can check it, especially Hindi."""
    with connect(request.app.state.settings.database_url) as conn:
        if not conn.execute("SELECT 1 FROM documents WHERE id = %s", (document_id,)).fetchone():
            raise HTTPException(404, "No such document.")
        rows = conn.execute(
            "SELECT page, kind, heading, content FROM blocks WHERE document_id = %s ORDER BY position",
            (document_id,),
        ).fetchall()
    return [dict(zip(("page", "kind", "heading", "content"), row)) for row in rows]


@private.get("/ingestion")
def ingestion_status(request: Request):
    """Is work moving? Counts only, no document content."""
    with connect(request.app.state.settings.database_url) as conn:
        documents_by_status = dict(conn.execute("SELECT status, count(*) FROM documents GROUP BY status"))
        jobs = conn.execute(
            "SELECT kind, status, count(*) FROM jobs WHERE status <> 'done' GROUP BY 1, 2 ORDER BY 1, 2"
        ).fetchall()
        oldest, stuck = conn.execute(
            "SELECT extract(epoch FROM now() - min(run_after) FILTER (WHERE status = 'pending' AND run_after <= now()))::int, "
            "count(*) FILTER (WHERE status = 'running' AND locked_until < now()) FROM jobs"
        ).fetchone()
    return {
        "documents": documents_by_status,
        "jobs": [{"kind": k, "status": s, "count": n} for k, s, n in jobs],
        "oldest_waiting_seconds": oldest,  # keeps growing if no worker is running
        "expired_locks": stuck,
    }


@private.post("/documents/{document_id}/retry")
def retry(document_id: int, request: Request):
    with connect(request.app.state.settings.database_url) as conn:
        row = conn.execute(
            "UPDATE documents SET status = 'pending', error = NULL "
            "WHERE id = %s AND status = 'failed' RETURNING id",
            (document_id,),
        ).fetchone()
        if not row:
            raise HTTPException(409, "Only a failed document can be retried.")
        conn.execute("DELETE FROM jobs WHERE document_id = %s", (document_id,))
        queue.add(conn, document_id, "plan")
    return {"id": document_id, "status": "pending"}


@private.delete("/documents/{document_id}")
def delete(document_id: int, request: Request):
    """Removes the row, its blocks and chunks (by cascade) and the file."""
    settings = request.app.state.settings
    with connect(settings.database_url) as conn:
        row = conn.execute(
            "DELETE FROM documents WHERE id = %s RETURNING file_path", (document_id,)
        ).fetchone()
    if not row:
        raise HTTPException(404, "No such document.")
    documents.remove_file(settings, row[0])
    log.info("document %s deleted", document_id)
    return {}
