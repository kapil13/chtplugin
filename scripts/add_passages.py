"""Give documents uploaded before passages existed their passages. Safe to run again.

    python -m scripts.add_passages
"""
from dotenv import load_dotenv

from app.config import load_settings
from app.db import connect, migrate
from app.documents import embed_passages, save_passages


def add(conn, settings) -> int:
    """Returns how many chunks were done. Each batch is committed on its own."""
    done = 0
    while True:
        batch = conn.execute(
            "SELECT c.id, c.heading, c.content FROM chunks c WHERE c.embedding IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM passages p WHERE p.chunk_id = c.id) "
            "AND btrim(c.content) <> '' ORDER BY c.id LIMIT %s", (settings.embed_batch_size,),
        ).fetchall()
        if not batch:
            return done
        rows = embed_passages(batch, settings, {})
        with conn.transaction(), conn.cursor() as cursor:
            save_passages(cursor, rows)
        done += len(batch)
        print(f"{done} chunks done", flush=True)


def main() -> None:
    load_dotenv(".env")
    settings = load_settings()
    migrate(settings.database_url)
    with connect(settings.database_url, autocommit=True) as conn:
        add(conn, settings)


if __name__ == "__main__":
    main()
