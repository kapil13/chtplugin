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


def test_keyword_search_finds_whole_hindi_words(conn):
    fees = add(conn, "छात्रावास की वार्षिक फीस बत्तीस हजार रुपये है।", vec(1))
    add(conn, "पुस्तकालय सुबह खुलता है।", vec(1))
    assert [i for i, _ in search.keyword_ids(conn, "फीस कितनी", 5)] == [fees]
    # A word cut at a vowel sign would match this single letter.
    assert search.keyword_ids(conn, "फ", 5) == []


def test_keyword_search_ranks_the_rare_word_above_common_ones(conn):
    common = add(conn, "the the the the hostel", vec(1))
    rare = add(conn, "the badminton coach", vec(1))
    add(conn, "the library", vec(1))
    assert [i for i, _ in search.keyword_ids(conn, "the badminton", 5)][:2] == [rare, common]


def test_keyword_search_reads_headings_and_skips_unready_documents(conn):
    add(conn, "failed", vec(1), status="failed", heading=["Kabaddi"])
    good = add(conn, "practice on Wednesday", vec(1), heading=["Kabaddi"])
    assert [i for i, _ in search.keyword_ids(conn, "kabaddi?", 5)] == [good]
    assert search.keyword_ids(conn, "?", 5) == []


def test_fuse_prefers_what_both_methods_rank_well():
    assert search.fuse([1, 2, 3], [2, 4])[0] == 2
    assert search.fuse([], []) == []


def test_search_merges_both_methods(conn):
    both = add(conn, "badminton coach", vec(1, 0))
    words_only = add(conn, "badminton kit", vec(0, 1), model="old")
    meaning_only = add(conn, "shuttle trainer", vec(1, 1))
    found = [r["id"] for r in search.search(conn, "badminton coach", vec(1, 0), "m")]
    assert found[0] == both and set(found) == {both, words_only, meaning_only}


def add_passages(conn, chunk, *sentences):
    for n, (text, vector) in enumerate(sentences):
        conn.execute("INSERT INTO passages (chunk_id, position, content, embedding, embed_model) "
                     "VALUES (%s, %s, %s, %s::vector, 'm')", (chunk, n, text, json.dumps(vector)))


def test_a_sentence_finds_its_chunk_and_brings_the_next_one(conn):
    top = add(conn, "already chosen", vec(1))
    add_passages(conn, top, ("already chosen", vec(1)))
    one = add(conn, "Many facts.", vec(0, 1), heading=["Notice"])
    add_passages(conn, one, ("Q: fee?", vec(1)), ("A: 5 rupees.", vec(0, 1)), ("Other.", vec(1)))
    copy = add(conn, "Many facts.", vec(0, 1))
    add_passages(conn, copy, ("Q: fee?", vec(1)), ("A: 5 rupees.", vec(0, 1)))
    hidden = add(conn, "x", vec(1), status="failed")
    add_passages(conn, hidden, ("hidden", vec(1)))
    rows = search.passage_rows(conn, vec(1), "m", [top], 3)
    assert [(r["id"], r["content"], r["heading"], r["page"]) for r in rows] == [
        (one, "Q: fee?\nA: 5 rupees.", ["Notice"], 2)]
