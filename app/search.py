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


def passage_rows(conn, vector: list[float], model: str, skip: list[int], limit: int) -> list[dict]:
    """The best-matching sentences from chunks not already chosen, at most one a chunk.

    Each comes with the sentence after it, where a question's answer often is.
    """
    wanted = json.dumps(vector)
    rows = conn.execute(
        "WITH best AS (SELECT p.chunk_id, p.position, p.content, p.embedding <=> %s::vector AS distance "
        f"{FROM} JOIN passages p ON p.chunk_id = c.id "
        "WHERE p.embed_model = %s AND NOT c.id = ANY(%s) ORDER BY distance, p.id LIMIT 50) "
        "SELECT b.chunk_id, d.filename, c.page, c.page_end, c.heading, b.content, n.content "
        "FROM best b JOIN chunks c ON c.id = b.chunk_id JOIN documents d ON d.id = c.document_id "
        "LEFT JOIN passages n ON n.chunk_id = b.chunk_id AND n.position = b.position + 1 "
        "ORDER BY b.distance, b.chunk_id, b.position",
        (wanted, model, skip),
    ).fetchall()
    found, seen = {}, set()
    for chunk, filename, page, page_end, heading, text, after in rows:
        content = f"{text}\n{after}" if after else text
        if chunk in found or any(text in other for other in seen):  # repeats must not fill every place
            continue
        seen.add(content)
        found[chunk] = {"id": chunk, "document": filename, "page": page, "page_end": page_end,
                        "heading": heading, "content": content}
        if len(found) == limit:
            break
    return list(found.values())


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
