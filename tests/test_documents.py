import os
import threading
import time

import pytest
from fastapi.testclient import TestClient

from scripts import add_passages
from app import documents, extract, queue
from app.config import load_settings
from app.db import connect, migrate
from app.main import create_app
from app.auth import set_password
from tests.pdfs import line, new_pdf, simple

PASSWORD = "correct horse battery staple"
API = "/api/v1/admin/documents"
PDF = {"Content-Type": "application/pdf"}


def fake_embed(texts, url, model, timeout):
    """Stands in for Ollama. Says nothing about real speed or quality."""
    return [[0.1] * 1024 for _ in texts]


@pytest.fixture(autouse=True)
def embedder(monkeypatch):
    monkeypatch.setattr(documents, "embed", fake_embed)


class Env:
    def __init__(self, url, tmp_path, **extra):
        self.tmp = tmp_path
        self.settings = load_settings({"DATABASE_URL": url, "PUBLIC_URL": "http://testserver",
                                       "DATA_DIR": str(tmp_path / "data"), **extra})
        migrate(url)
        with connect(url) as conn:
            set_password(conn, "admin", PASSWORD)
        self.app = create_app(self.settings)
        self.client = TestClient(self.app, headers={"Origin": "http://testserver"})
        self.client.post("/api/v1/admin/login", json={"username": "admin", "password": PASSWORD})

    def pdf(self, text):
        return simple(self.tmp / "in.pdf", text).read_bytes()

    def upload(self, data, name="a.pdf"):
        return self.client.post(API, params={"filename": name}, content=data, headers=PDF)

    def replace(self, document_id, data):
        return self.client.put(f"{API}/{document_id}", params={"filename": "new.pdf"}, content=data, headers=PDF)

    def conn(self):
        return connect(self.settings.database_url, autocommit=True)

    def step(self, worker="w"):
        with self.conn() as conn:
            return documents.run_one(conn, self.settings, worker)

    def work(self):
        """Run jobs until none is due. Returns their kinds in order."""
        kinds = []
        while job := self.step():
            kinds.append(job.kind)
        return kinds

    def sql(self, query):
        with connect(self.settings.database_url) as conn:
            cursor = conn.execute(query)
            return cursor.fetchall() if cursor.description else None

    def files(self):
        return list(documents.folder(self.settings).iterdir())

    def listing(self):
        return self.client.get(API).json()


@pytest.fixture
def env(database_url, tmp_path):
    return Env(database_url, tmp_path)


def test_upload_process_preview_delete(env):
    response = env.upload(env.pdf("The library opens at 8 am."), "..\\..\\evil\u202e/Guide.pdf")
    assert response.status_code == 201
    document_id = response.json()["id"]
    assert env.listing()[0]["status"] == "pending"
    assert env.listing()[0]["filename"] == "Guide.pdf"
    assert env.work() == ["plan", "extract", "assemble", "embed"] and env.work() == []
    listed = env.listing()[0]
    assert (listed["status"], listed["pages"], listed["error"]) == ("ready", 1, None)
    assert "file_path" not in listed
    assert "library opens" in env.client.get(f"{API}/{document_id}/text").json()[0]["content"]

    assert env.sql("SELECT count(*) FROM chunks") == [(1,)]
    assert env.client.delete(f"{API}/{document_id}").status_code == 200
    assert env.sql("SELECT (SELECT count(*) FROM blocks), (SELECT count(*) FROM chunks)") == [(0, 0)]
    assert env.files() == []
    assert env.client.delete(f"{API}/{document_id}").status_code == 404


@pytest.mark.parametrize("method, path", [
    ("GET", API), ("POST", API + "?filename=a.pdf"), ("PUT", API + "/1?filename=a.pdf"),
    ("GET", API + "/1/text"), ("GET", API.replace("documents", "ingestion")), ("POST", API + "/1/retry"), ("DELETE", API + "/1"),
])
def test_every_endpoint_needs_login(env, method, path):
    stranger = TestClient(env.app, headers={"Origin": "http://testserver"})
    assert stranger.request(method, path, content=b"%PDF-", headers=PDF).status_code == 401
    assert env.files() == []


def test_upload_needs_our_origin(env):
    response = env.client.post(API, params={"filename": "a.pdf"}, content=b"%PDF-",
                               headers={**PDF, "Origin": "http://evil.example"})
    assert response.status_code == 403


def test_bad_uploads_leave_nothing(database_url, tmp_path):
    env = Env(database_url, tmp_path, MAX_UPLOAD_MB="1")
    assert env.upload(b"MZ this is a program").status_code == 415
    assert env.upload(b"").status_code == 415
    big = b"%PDF-" + b"0" * (1024 * 1024)
    assert env.upload(big).status_code == 413
    assert env.upload(iter([big[:500_000], big[500_000:]])).status_code == 413
    wrong_type = env.client.post(API, params={"filename": "a.pdf"}, content=b"%PDF-")
    assert wrong_type.status_code == 415
    assert env.files() == [] and env.listing() == []


def test_upload_may_be_larger_than_other_requests(env):
    assert env.upload(b"%PDF-" + b"0" * 200_000).status_code == 201


def test_same_file_twice_is_refused(env):
    data = env.pdf("one")
    first = env.upload(data).json()["id"]
    again = env.upload(data, "other name.pdf")
    assert again.status_code == 409 and f"document {first}" in again.text
    assert len(env.files()) == 1


def test_damaged_pdf_fails_at_once_with_a_reason(env):
    env.upload(b"%PDF-1.7\ngarbage")
    env.work()
    row = env.listing()[0]
    assert row["status"] == "failed"
    assert env.sql("SELECT count(*) FROM jobs WHERE status = 'pending'") == [(0,)]
    assert row["error"] == "The file is damaged or not a PDF."


def due(env):
    env.sql("UPDATE jobs SET run_after = now()")


def test_temporary_failure_retries_three_times_then_admin_can_retry(env, monkeypatch):
    def slow(*args):
        raise documents.Temporary("Reading the PDF took too long.")

    document_id = env.upload(env.pdf("one")).json()["id"]
    with monkeypatch.context() as patch:
        patch.setattr(documents, "run_extractor", slow)
        for attempt in (1, 2, 3):
            assert env.step().attempts == attempt
            assert env.listing()[0]["status"] == ("failed" if attempt == 3 else "pending")
            assert env.step() is None  # it waits before trying again
            due(env)
    assert env.client.post(f"{API}/{document_id}/retry").status_code == 200
    env.work()
    assert env.listing()[0]["status"] == "ready"
    assert env.client.post(f"{API}/{document_id}/retry").status_code == 409


def test_unexpected_errors_are_not_shown(env, monkeypatch):
    def broken(*args):
        raise RuntimeError("password=topsecret")

    monkeypatch.setattr(documents, "run_extractor", broken)
    env.upload(env.pdf("one"))
    env.step()
    assert env.listing()[0]["error"] == "Processing failed."


def test_extractor_does_not_get_the_database_password(env, monkeypatch):
    seen = {}

    def fake(args, **kwargs):
        seen.update(kwargs["env"])
        raise documents.subprocess.TimeoutExpired(args, 1)

    monkeypatch.setenv("DATABASE_URL", "postgresql://u:secret@h/db")
    monkeypatch.setattr(documents.subprocess, "run", fake)
    env.upload(env.pdf("one"))
    env.step()
    assert seen and "DATABASE_URL" not in seen


def test_real_timeout(database_url, tmp_path, monkeypatch):
    env = Env(database_url, tmp_path, EXTRACT_TIMEOUT_SECONDS="1")
    real = documents.subprocess.run
    monkeypatch.setattr(documents.subprocess, "run", lambda args, **kw: real(
        [args[0], "-c", "import time; time.sleep(30)"], **kw))
    env.upload(env.pdf("one"))
    env.step()
    assert env.listing()[0]["error"] == "Reading the PDF took too long."


def many_pages(env, pages, label="a"):
    pdf = new_pdf()
    for n in range(pages):
        if n:
            pdf.add_page()
        pdf.set_y(60)  # below the header area, where repeated lines are removed
        line(pdf, f"This is page number {n} of file {label}.")
    pdf.output(str(env.tmp / "many.pdf"))
    return (env.tmp / "many.pdf").read_bytes()


def contents(env):
    return [row[0] for row in env.sql("SELECT content FROM blocks ORDER BY document_id, position")]


@pytest.fixture
def parts(database_url, tmp_path):
    return Env(database_url, tmp_path, PAGES_PER_JOB="2")


def test_large_file_is_processed_in_parts_with_progress(parts):
    parts.upload(many_pages(parts, 5))
    assert parts.step().kind == "plan" and parts.step().kind == "extract"
    row = parts.listing()[0]
    assert (row["status"], row["stage"], row["parts_done"], row["parts_total"], row["pages"]) == (
        "processing", "extract", 1, 3, 5)
    assert parts.work() == ["extract", "extract", "assemble", "embed"]
    assert parts.listing()[0]["stage"] is None
    text = " ".join(contents(parts))
    assert [text.count(f"page number {n} ") for n in range(5)] == [1] * 5
    assert parts.sql("SELECT count(*) FROM pages") == [(0,)]


def test_only_the_failed_part_is_done_again(parts, monkeypatch):
    real, calls = documents.run_extractor, []

    def flaky(settings, command, path, *numbers):
        calls.append((command, *numbers[:1]))
        if (command, numbers[0]) == ("pages", 2) and calls.count(("pages", 2)) == 1:
            raise documents.Temporary("The PDF reader stopped unexpectedly.")
        return real(settings, command, path, *numbers)

    monkeypatch.setattr(documents, "run_extractor", flaky)
    parts.upload(many_pages(parts, 5))
    parts.work()
    due(parts)
    parts.work()
    assert parts.listing()[0]["status"] == "ready"
    assert [c for c in calls if c[0] == "pages"] == [("pages", 0), ("pages", 2), ("pages", 4), ("pages", 2)]


def test_a_small_file_does_not_wait_for_a_large_one(parts):
    large = parts.upload(many_pages(parts, 10, "large")).json()["id"]
    small = parts.upload(many_pages(parts, 1, "small")).json()["id"]
    finished = []
    while job := parts.step():
        if job.kind == "embed":
            finished.append(job.document_id)
    assert finished == [small, large]


def take(env, worker):
    with env.conn() as conn:
        return queue.claim(conn, worker, 600)


def expire(env):
    env.sql("UPDATE jobs SET locked_until = now() - interval '1 second' WHERE status = 'running'")


def test_a_dead_workers_job_is_taken_over(env):
    env.upload(env.pdf("one"))
    take(env, "dead")
    assert env.step() is None  # still locked
    expire(env)
    env.work()
    assert env.listing()[0]["status"] == "ready"


def test_a_job_that_keeps_killing_workers_gives_up(env):
    env.upload(env.pdf("one"))
    for _ in range(3):
        assert take(env, "dead")
        expire(env)
    assert env.step() is None
    row = env.listing()[0]
    assert (row["status"], row["error"]) == ("failed", "Processing was interrupted.")


def test_a_slow_worker_cannot_save_after_losing_its_job(env):
    env.upload(env.pdf("one"))
    env.step()  # plan
    slow = take(env, "slow")
    expire(env)
    env.work()  # another worker does the job and finishes the document
    with env.conn() as conn, pytest.raises(queue.Lost):
        documents.extract_part(conn, env.settings, slow)
    assert contents(env) == ["one"]
    assert env.sql("SELECT count(*) FROM pages") == [(0,)]


def test_a_failed_document_cannot_be_changed_by_other_workers(parts):
    parts.upload(many_pages(parts, 4))
    parts.step()  # plan
    first, second = take(parts, "a"), take(parts, "b")
    with parts.conn() as conn:
        queue.failed(conn, first, "The file is damaged.", permanent=True)
        with pytest.raises(queue.Lost):
            documents.extract_part(conn, parts.settings, second)
    row = parts.listing()[0]
    assert (row["status"], row["error"]) == ("failed", "The file is damaged.")
    assert parts.step() is None


def test_chunks_are_saved_once_with_their_pages(parts):
    parts.upload(many_pages(parts, 3))
    parts.work()
    rows = parts.sql("SELECT position, page, page_end, content, embedding FROM chunks ORDER BY position")
    assert [r[:3] for r in rows] == [(0, 1, 3)] and rows[0][4] is not None
    assert rows[0][3].count("page number 1 ") == 1


def test_waits_for_the_embedding_service_without_failing(env, monkeypatch):
    def down(*args):
        raise documents.Unreachable("The embedding service (Ollama) cannot be reached.")

    monkeypatch.setattr(documents, "embed", down)
    env.upload(env.pdf("one"))
    env.work()
    for _ in range(5):  # more than the retry limit
        due(env)
        assert env.work() == ["embed"]
    row = env.listing()[0]
    assert row["status"] == "processing" and row["error"].startswith("Waiting:")
    assert (row["stage"], row["chunks_done"], row["chunks_total"]) == ("embed", 0, 1)
    monkeypatch.setattr(documents, "embed", fake_embed)
    due(env)
    env.work()
    assert (env.listing()[0]["status"], env.listing()[0]["error"]) == ("ready", None)


def test_finished_batches_are_not_embedded_again(database_url, tmp_path, monkeypatch):
    env = Env(database_url, tmp_path, EMBED_BATCH_SIZE="1")
    env.upload(env.pdf("one"))
    env.work()
    env.sql("INSERT INTO chunks (document_id, page, position, kind, content) "
            "SELECT document_id, 1, 1, 'text', 'two' FROM chunks")
    env.sql("UPDATE chunks SET embedding = NULL")
    env.sql("UPDATE documents SET status = 'processing'")
    env.sql("UPDATE jobs SET status = 'pending', attempts = 0 WHERE kind = 'embed'")
    sent, broken = [], [False, True, False]

    def flaky(texts, *args):
        if broken.pop(0):
            raise documents.Failed("The embedding service could not process this document.")
        sent.extend(texts)
        return fake_embed(texts, *args)

    monkeypatch.setattr(documents, "embed", flaky)
    env.work()
    due(env)
    env.work()
    assert sent == ["one", "two"]
    assert env.listing()[0]["status"] == "ready"


def test_ingestion_status_shows_stuck_work(env):
    url = API.replace("documents", "ingestion")
    env.upload(env.pdf("one"))
    env.sql("UPDATE jobs SET run_after = now() - interval '90 seconds'")
    status = env.client.get(url).json()
    assert status["documents"] == {"pending": 1}
    assert status["jobs"] == [{"kind": "plan", "status": "pending", "count": 1}]
    assert status["oldest_waiting_seconds"] >= 90 and status["expired_locks"] == 0
    env.work()
    assert env.client.get(url).json()["jobs"] == []


def test_failure_while_saving_leaves_no_partial_blocks(env, monkeypatch):
    env.upload(env.pdf("one"))
    bad = {"pages": 1, "warnings": [], "blocks": [
        {"page": 1, "kind": "text", "heading": [], "content": "fine"},
        {"page": 1, "kind": "picture", "heading": [], "content": "breaks the check"},
    ]}
    monkeypatch.setattr(extract, "finish", lambda pages: bad)
    env.work()
    assert contents(env) == []
    assert env.listing()[0]["status"] == "processing"
    monkeypatch.undo()
    due(env)
    env.work()
    assert contents(env) == ["one"]


def test_several_workers_at_once_make_no_duplicates(parts):
    for label in "abc":
        parts.upload(many_pages(parts, 6, label))
    threads = [threading.Thread(target=parts.work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    parts.work()
    assert [d["status"] for d in parts.listing()] == ["ready"] * 3
    text = " ".join(contents(parts))
    for label in "abc":
        assert [text.count(f"page number {n} of file {label}.") for n in range(6)] == [1] * 6
    assert parts.sql("SELECT count(*) FROM jobs WHERE status <> 'done'") == [(0,)]


def test_replacement_keeps_the_old_one_until_ready(env):
    old = env.upload(env.pdf("old fee")).json()["id"]
    assert env.replace(old, env.pdf("too early")).status_code == 409
    env.work()
    new = env.replace(old, env.pdf("new fee")).json()["id"]
    assert env.client.get(f"{API}/{old}/text").status_code == 200
    assert env.replace(old, env.pdf("third")).status_code == 409
    env.work()
    assert [d["id"] for d in env.listing()] == [new]
    assert env.sql("SELECT content FROM blocks") == [("new fee",)]
    assert len(env.files()) == 1


def test_failed_replacement_keeps_the_old_one_and_can_be_replaced(env):
    old = env.upload(env.pdf("old fee")).json()["id"]
    env.work()
    env.replace(old, b"%PDF-1.7\ngarbage")
    env.work()
    assert env.sql("SELECT content FROM blocks") == [("old fee",)]
    assert env.replace(old, env.pdf("new fee")).status_code == 201
    env.work()
    assert env.sql("SELECT content FROM blocks") == [("new fee",)]
    assert len(env.listing()) == 1 and len(env.files()) == 1


def test_replace_unknown_document(env):
    assert env.replace(999, env.pdf("x")).status_code == 404
    assert env.files() == []


def test_deleted_while_processing(env, monkeypatch):
    document_id = env.upload(env.pdf("one")).json()["id"]
    real = documents.run_extractor

    def delete_then_extract(settings, *args):
        result = real(settings, *args)
        env.client.delete(f"{API}/{document_id}")
        return result

    monkeypatch.setattr(documents, "run_extractor", delete_then_extract)
    env.work()
    assert env.sql("SELECT (SELECT count(*) FROM documents), (SELECT count(*) FROM jobs), "
                   "(SELECT count(*) FROM blocks)") == [(0, 0, 0)]


def test_old_orphan_files_are_removed(env):
    folder = documents.folder(env.settings)
    (folder / "old.pdf").write_bytes(b"x")
    os.utime(folder / "old.pdf", (time.time() - 7200,) * 2)
    (folder / "new.pdf").write_bytes(b"x")
    with connect(env.settings.database_url) as conn:
        documents.remove_orphans(conn, env.settings)
    assert [p.name for p in env.files()] == ["new.pdf"]


def test_background_worker_processes_uploads(env):
    env.upload(env.pdf("one"))
    with env.client:  # runs startup and shutdown, so the worker thread works
        deadline = time.time() + 30
        while env.listing()[0]["status"] != "ready" and time.time() < deadline:
            time.sleep(0.2)
    assert env.listing()[0]["status"] == "ready"


def test_passages_are_stored_once_and_can_be_added_later(env):
    env.upload(env.pdf("The fee is 5 rupees. The gate shuts at nine."))
    env.work()
    query = "SELECT position, content FROM passages ORDER BY position"
    expected = [(0, "The fee is 5 rupees."), (1, "The gate shuts at nine.")]
    assert env.sql(query) == expected
    env.sql("DELETE FROM passages")  # as for a document uploaded before passages
    with env.conn() as conn:
        assert add_passages.add(conn, env.settings) == 1
        assert add_passages.add(conn, env.settings) == 0
    assert env.sql(query) == expected
    env.client.delete(f"{API}/{env.listing()[0]['id']}")
    assert env.sql(query) == []
