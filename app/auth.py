"""Admin passwords, sessions and login limits."""
import hashlib
import secrets
import threading
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

# NIST SP 800-63B-4: at least 15 characters when the password is the only factor.
MIN_PASSWORD = 15
MAX_PASSWORD = 128
MAX_USERNAME = 64

hasher = PasswordHasher()  # argon2id with the library's recommended settings
_DUMMY_HASH = hasher.hash(secrets.token_urlsafe(16))
_hashing = threading.BoundedSemaphore(4)  # one check uses about 64 MB of memory


def normalise(username: str) -> str:
    return username.strip().casefold()


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def set_password(conn, username: str, password: str) -> None:
    """Create the admin, or reset the password and end all of that admin's sessions."""
    username = normalise(username)
    if not 0 < len(username) <= MAX_USERNAME:
        raise ValueError(f"The username must be 1 to {MAX_USERNAME} characters.")
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise ValueError(f"The password must be {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
    # shortcut: no leaked-password list (NIST also asks for one), add before release.
    if username in password.casefold() or len(set(password)) < 5:
        raise ValueError("The password is too easy to guess.")
    admin_id = conn.execute(
        "INSERT INTO admin_users (username, password_hash) VALUES (%s, %s) "
        "ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash RETURNING id",
        (username, hasher.hash(password)),
    ).fetchone()[0]
    conn.execute("DELETE FROM admin_sessions WHERE admin_id = %s", (admin_id,))


def login(conn, username: str, password: str, max_hours: int) -> str | None:
    """Return a new session token, or None if the username or password is wrong."""
    row = conn.execute(
        "SELECT id, password_hash FROM admin_users WHERE username = %s", (normalise(username),)
    ).fetchone()
    with _hashing:
        try:
            # An unknown user is checked against a dummy hash, so both cases take as long.
            hasher.verify(row[1] if row else _DUMMY_HASH, password)
        except (VerificationError, InvalidHashError):
            return None
    if not row:
        return None
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM admin_sessions WHERE expires_at <= now()")
    conn.execute(
        "INSERT INTO admin_sessions (token_hash, admin_id, expires_at) "
        "VALUES (%s, %s, now() + make_interval(hours => %s))",
        (_digest(token), row[0], max_hours),
    )
    return token


def session_admin(conn, token: str, idle_minutes: int) -> tuple[int, str] | None:
    """(id, username) for a live session, and mark it as used now."""
    return conn.execute(
        "UPDATE admin_sessions s SET last_seen_at = now() FROM admin_users u "
        "WHERE s.token_hash = %s AND u.id = s.admin_id AND s.expires_at > now() "
        "AND s.last_seen_at > now() - make_interval(mins => %s) "
        "RETURNING u.id, u.username",
        (_digest(token), idle_minutes),
    ).fetchone()


def logout(conn, token: str) -> None:
    conn.execute("DELETE FROM admin_sessions WHERE token_hash = %s", (_digest(token),))


class Limiter:
    """Sliding-window counter in memory.

    shortcut: resets on restart and is per process, move to the database if the app
    ever runs as more than one process.
    """

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.hits: dict[object, list[float]] = {}
        self.lock = threading.Lock()

    def take(self, key, limit: int, window: int) -> int:
        """Count one attempt. Returns 0 if allowed, else the seconds to wait.

        Counting before the password check stops parallel requests slipping past.
        """
        with self.lock:
            now = self.clock()
            if len(self.hits) > 1000:  # forget old keys so memory cannot grow for ever
                self.hits = {k: v for k, v in self.hits.items() if now - v[-1] < window}
            hits = [t for t in self.hits.get(key, []) if now - t < window]
            if len(hits) >= limit:
                self.hits[key] = hits
                return int(window - (now - hits[0])) + 1
            self.hits[key] = hits + [now]
            return 0

    def clear(self, key) -> None:
        with self.lock:
            self.hits.pop(key, None)
