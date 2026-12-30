"""Find the chunks that best match a question. Only `ready` documents are searched."""
import json

RRF_K = 60  # the usual constant for reciprocal rank fusion
CANDIDATES = 20  # taken from each method before merging

# A failed or half-processed document can still have chunks, so every query joins on status.
FROM = "FROM chunks c JOIN documents d ON d.id = c.document_id AND d.status = 'ready'"


def vector_ids(conn, vector: list[float], model: str, limit: int) -> list[tuple[int, float]]:
    """(chunk id, cosine similarity), closest first. Exact search: no index yet."""
    wanted = json.dumps(vector)
    return conn.execute(
        f"SELECT c.id, 1 - (c.embedding <=> %s::vector) {FROM} WHERE c.embed_model = %s "
        "ORDER BY c.embedding <=> %s::vector, c.id LIMIT %s",
        (wanted, model, wanted, limit),
    ).fetchall()


def keyword_ids(conn, question: str, limit: int) -> list[tuple[int, float]]:
    """(chunk id, score) for chunks sharing any word with the question. Rare words count more.

    The `simple` setting keeps Hindi words whole and does no stemming. ts_rank is not used: it
    cannot tell a rare word from "the" or "है".
    """
    # shortcut: splits every chunk into words on each search; add an indexed column if it gets slow.
    return conn.execute(
        "WITH c AS MATERIALIZED (SELECT c.id, tsvector_to_array(to_tsvector('simple', "
        f"array_to_string(c.heading, ' ') || ' ' || c.content)) AS words {FROM}), "
        "q AS (SELECT unnest(tsvector_to_array(to_tsvector('simple', %s))) AS word), "
        "df AS (SELECT word, count(*) AS n FROM q JOIN c ON word = ANY(c.words) GROUP BY word) "
        "SELECT c.id, sum(ln(1 + (SELECT count(*) FROM c)::float8 / df.n)) AS score "
        "FROM df JOIN c ON df.word = ANY(c.words) GROUP BY c.id ORDER BY score DESC, c.id LIMIT %s",
        (question, limit),
    ).fetchall()


def chunk_rows(conn, ids: list[int]) -> list[dict]:
    """The chunks with these ids, in the same order, with what an answer needs to cite them."""
    keys = ("id", "document", "page", "page_end", "heading", "content")
    rows = conn.execute(
        f"SELECT c.id, d.filename, c.page, c.page_end, c.heading, c.content {FROM} WHERE c.id = ANY(%s)",
        (ids,),
    ).fetchall()
    found = {row[0]: dict(zip(keys, row)) for row in rows}
    return [found[i] for i in ids if i in found]


def fuse(*rankings: list[int]) -> list[int]:
    """Reciprocal rank fusion: merge ranked id lists without comparing their different scores."""
    score = {}
    for ranking in rankings:
        for place, item in enumerate(ranking, 1):
            score[item] = score.get(item, 0) + 1 / (RRF_K + place)
    return sorted(score, key=lambda item: (-score[item], item))


def search(conn, question: str, vector: list[float], model: str, k: int = 5) -> list[dict]:
    """The k best chunks for a question and its embedding."""
    meaning = [i for i, _ in vector_ids(conn, vector, model, CANDIDATES)]
    words = [i for i, _ in keyword_ids(conn, question, CANDIDATES)]
    return chunk_rows(conn, fuse(meaning, words)[:k])
