import os
import time

import pytest
from fastapi.testclient import TestClient

from app import documents
from app.config import load_settings
from app.db import connect, migrate
from app.main import create_app
from app.auth import set_password
from tests.pdfs import simple

PASSWORD = "correct horse battery staple"
API = "/api/v1/admin/documents"
PDF = {"Content-Type": "application/pdf"}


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

    def work(self):
        with connect(self.settings.database_url, autocommit=True) as conn:
            documents.recover(conn)
            return documents.process_next(conn, self.settings)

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
    assert env.work() and not env.work()
    listed = env.listing()[0]
    assert (listed["status"], listed["pages"], listed["error"]) == ("ready", 1, None)
    assert "file_path" not in listed
    assert "library opens" in env.client.get(f"{API}/{document_id}/text").json()[0]["content"]

    vector = "[" + ",".join(["0.1"] * 1024) + "]"
    env.sql(f"INSERT INTO chunks (document_id, page, position, kind, content, embedding) "
            f"VALUES ({document_id}, 1, 0, 'text', 'x', '{vector}')")
    assert env.client.delete(f"{API}/{document_id}").status_code == 200
    assert env.sql("SELECT (SELECT count(*) FROM blocks), (SELECT count(*) FROM chunks)") == [(0, 0)]
    assert env.files() == []
    assert env.client.delete(f"{API}/{document_id}").status_code == 404


@pytest.mark.parametrize("method, path", [
    ("GET", API), ("POST", API + "?filename=a.pdf"), ("PUT", API + "/1?filename=a.pdf"),
    ("GET", API + "/1/text"), ("POST", API + "/1/retry"), ("DELETE", API + "/1"),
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
    assert (row["status"], row["attempts"]) == ("failed", 1)
    assert row["error"] == "The file is damaged or not a PDF."


def test_temporary_failure_retries_three_times_then_admin_can_retry(env, monkeypatch):
    def slow(*args):
        raise documents.Temporary("Reading the PDF took too long.")

    document_id = env.upload(env.pdf("one")).json()["id"]
    with monkeypatch.context() as patch:
        patch.setattr(documents, "run_extractor", slow)
        for attempt in (1, 2, 3):
            assert env.work()
            row = env.listing()[0]
            assert row["attempts"] == attempt
            assert row["status"] == ("failed" if attempt == 3 else "pending")
            assert not env.work()  # it waits before trying again
            env.sql("UPDATE documents SET next_attempt_at = now()")
    assert env.client.post(f"{API}/{document_id}/retry").status_code == 200
    env.work()
    assert env.listing()[0]["status"] == "ready"
    assert env.client.post(f"{API}/{document_id}/retry").status_code == 409


def test_unexpected_errors_are_not_shown(env, monkeypatch):
    def broken(*args):
        raise RuntimeError("password=topsecret")

    monkeypatch.setattr(documents, "run_extractor", broken)
    env.upload(env.pdf("one"))
    env.work()
    assert env.listing()[0]["error"] == "Processing failed."


def test_extractor_does_not_get_the_database_password(env, monkeypatch):
    seen = {}

    def fake(args, **kwargs):
        seen.update(kwargs["env"])
        raise documents.subprocess.TimeoutExpired(args, 1)

    monkeypatch.setenv("DATABASE_URL", "postgresql://u:secret@h/db")
    monkeypatch.setattr(documents.subprocess, "run", fake)
    env.upload(env.pdf("one"))
    env.work()
    assert seen and "DATABASE_URL" not in seen


def test_real_timeout(database_url, tmp_path, monkeypatch):
    env = Env(database_url, tmp_path, EXTRACT_TIMEOUT_SECONDS="1")
    real = documents.subprocess.run
    monkeypatch.setattr(documents.subprocess, "run", lambda args, **kw: real(
        [args[0], "-c", "import time; time.sleep(30)"], **kw))
    env.upload(env.pdf("one"))
    env.work()
    assert env.listing()[0]["error"] == "Reading the PDF took too long."


@pytest.mark.parametrize("attempts, status", [(1, "ready"), (3, "failed")])
def test_interrupted_job_recovers_after_restart(env, attempts, status):
    env.upload(env.pdf("one"))
    env.sql(f"UPDATE documents SET status = 'processing', attempts = {attempts}")
    env.work()
    assert env.listing()[0]["status"] == status


def test_failure_while_saving_leaves_no_partial_blocks(env, monkeypatch):
    env.upload(env.pdf("one"))
    bad = {"pages": 1, "warnings": [], "blocks": [
        {"page": 1, "kind": "text", "heading": [], "content": "fine"},
        {"page": 1, "kind": "picture", "heading": [], "content": "breaks the check"},
    ]}
    monkeypatch.setattr(documents, "run_extractor", lambda *a: bad)
    env.work()
    assert env.sql("SELECT count(*) FROM blocks") == [(0,)]
    assert env.listing()[0]["status"] == "pending"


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

    def delete_then_extract(settings, path):
        result = real(settings, path)
        env.client.delete(f"{API}/{document_id}")
        return result

    monkeypatch.setattr(documents, "run_extractor", delete_then_extract)
    env.work()
    assert env.sql("SELECT (SELECT count(*) FROM documents), (SELECT count(*) FROM blocks)") == [(0, 0)]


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
