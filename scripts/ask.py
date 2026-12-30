"""Ask one question of the documents in DATABASE_URL.

    python -m scripts.ask "Library book late ho jaye to kitna fine hai?"
"""
import sys

from dotenv import load_dotenv

from app.answer import answer
from app.config import load_settings
from app.db import connect


def main(argv=None) -> None:
    question = " ".join(sys.argv[1:] if argv is None else argv).strip()
    if not question:
        sys.exit(__doc__)
    load_dotenv(".env")
    settings = load_settings()
    with connect(settings.database_url) as conn:
        result = answer(conn, question, settings)
    sys.stdout.reconfigure(encoding="utf-8")  # Windows console
    print(result["answer"])
    for s in result["sources"]:
        pages = f"page {s['page']}" if s["page"] == s["page_end"] else f"pages {s['page']}-{s['page_end']}"
        print(f"  [{s['number']}] {s['document']}, {pages}")


if __name__ == "__main__":
    main()
