import shutil

import psycopg
import pytest

from app.db import MIGRATIONS, connect, migrate

VECTOR = "[" + ",".join(["0.1"] * 1024) + "]"


def add_document(conn):
    return conn.execute(
        "INSERT INTO documents (filename, file_path, sha256) VALUES ('a.pdf', 'a', 'x') RETURNING id"
    ).fetchone()[0]


def add_chunk(conn, document_id, vector):
    conn.execute(
        "INSERT INTO chunks (document_id, page, position, kind, content, embedding) "
        "VALUES (%s, 1, 0, 'text', 'hello', %s)",
        (document_id, vector),
    )


def test_no_retention_period_is_assumed(database_url):
    migrate(database_url)
    with connect(database_url) as conn:
        assert conn.execute("SELECT retention_days FROM settings").fetchone()[0] is None


def test_migrate_runs_once(database_url):
    assert migrate(database_url) == sorted(p.name for p in MIGRATIONS.glob("*.sql"))
    assert migrate(database_url) == []
    with connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM settings").fetchone()[0] == 1


def test_failed_migration_leaves_nothing(database_url, tmp_path):
    shutil.copy(MIGRATIONS / "001_initial.sql", tmp_path)
    (tmp_path / "002_bad.sql").write_text("SELECT * FROM missing_table;")
    with pytest.raises(psycopg.errors.UndefinedTable):
        migrate(database_url, tmp_path)
    with connect(database_url) as conn:
        assert conn.execute("SELECT to_regclass('settings')").fetchone()[0] is None


def test_deleting_a_document_deletes_its_chunks(database_url):
    migrate(database_url)
    with connect(database_url) as conn:
        document_id = add_document(conn)
        add_chunk(conn, document_id, VECTOR)
        conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))
        assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 0


def test_wrong_vector_size_is_rejected(database_url):
    migrate(database_url)
    with pytest.raises(psycopg.errors.DataException):
        with connect(database_url) as conn:
            add_chunk(conn, add_document(conn), "[1,2,3]")


def test_only_one_settings_row(database_url):
    migrate(database_url)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with connect(database_url) as conn:
            conn.execute("INSERT INTO settings DEFAULT VALUES")
