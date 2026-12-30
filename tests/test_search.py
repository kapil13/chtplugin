import json

import pytest

from app import search
from app.db import connect, migrate


def vec(*values):
    return list(values) + [0.0] * (1024 - len(values))


@pytest.fixture
def conn(database_url):
    migrate(database_url)
    with connect(database_url) as connection:
        yield connection


def add(conn, content, vector, status="ready", model="m", heading=()):
    """One document with one chunk. Returns the chunk id."""
    number = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
    document = conn.execute(
        "INSERT INTO documents (filename, file_path, sha256, status) VALUES (%s, %s, %s, %s) RETURNING id",
        (f"{number}.pdf", f"f{number}", f"s{number}", status),
    ).fetchone()[0]
    return conn.execute(
        "INSERT INTO chunks (document_id, page, page_end, position, kind, heading, content, embedding, "
        "embed_model) VALUES (%s, 2, 3, 0, 'text', %s, %s, %s::vector, %s) RETURNING id",
        (document, list(heading), content, json.dumps(vector), model),
    ).fetchone()[0]


def test_vector_search_orders_by_similarity(conn):
    far = add(conn, "far", vec(0, 1))
    near = add(conn, "near", vec(1, 0))
    assert [i for i, _ in search.vector_ids(conn, vec(1, 0), "m", 5)] == [near, far]


def test_vector_search_skips_unready_documents_and_other_models(conn):
    for status in ("pending", "processing", "failed"):
        add(conn, status, vec(1), status=status)
    add(conn, "other model", vec(1), model="old")
    good = add(conn, "good", vec(0, 1))
    assert [i for i, _ in search.vector_ids(conn, vec(1), "m", 5)] == [good]


def test_chunk_rows_keep_order_and_carry_the_source(conn):
    first, second = add(conn, "one", vec(1)), add(conn, "two", vec(1))
    rows = search.chunk_rows(conn, [second, first])
    assert [r["content"] for r in rows] == ["two", "one"]
    assert (rows[0]["document"], rows[0]["page"], rows[0]["page_end"]) == ("1.pdf", 2, 3)
