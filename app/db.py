"""Database connections and plain-SQL migrations."""
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


def connect(url: str, **kwargs) -> psycopg.Connection:
    return psycopg.connect(url, connect_timeout=5, **kwargs)


def migrate(url: str, folder: Path = MIGRATIONS) -> list[str]:
    """Apply new *.sql files in name order, all or nothing. Returns the names applied."""
    applied = []
    with connect(url) as conn:  # one transaction, committed on success
        # Two processes starting together must not migrate at once.
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('saarthiai.migrate'))")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted(folder.glob("*.sql")):
            if path.name not in done:
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
                applied.append(path.name)
    return applied
