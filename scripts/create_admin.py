"""Create an admin, or reset a password. Run from the project folder:

    python -m scripts.create_admin
"""
import getpass
import sys

from dotenv import load_dotenv

from app.auth import set_password
from app.config import load_settings
from app.db import connect, migrate


def main() -> int:
    load_dotenv(".env")
    url = load_settings().database_url
    migrate(url)
    username = input("Username: ")
    password = getpass.getpass("Password (15 characters or more): ")
    if password != getpass.getpass("Password again: "):
        print("The passwords do not match.", file=sys.stderr)
        return 1
    try:
        with connect(url) as conn:
            set_password(conn, username, password)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print("Saved.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
