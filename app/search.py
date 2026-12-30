"""Find the chunks that best match a question. Only `ready` documents are searched."""
import json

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


def chunk_rows(conn, ids: list[int]) -> list[dict]:
    """The chunks with these ids, in the same order, with what an answer needs to cite them."""
    keys = ("id", "document", "page", "page_end", "heading", "content")
    rows = conn.execute(
        f"SELECT c.id, d.filename, c.page, c.page_end, c.heading, c.content {FROM} WHERE c.id = ANY(%s)",
        (ids,),
    ).fetchall()
    found = {row[0]: dict(zip(keys, row)) for row in rows}
    return [found[i] for i in ids if i in found]
