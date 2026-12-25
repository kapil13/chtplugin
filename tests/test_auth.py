import logging

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.config import load_settings
from app.db import connect, migrate
from app.main import create_app
from scripts import create_admin

PASSWORD = "correct horse battery staple"
ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture
def url(database_url):
    migrate(database_url)
    with connect(database_url) as conn:
        auth.set_password(conn, "Admin", PASSWORD)
    return database_url


def client_for(url, public_url="http://testserver"):
    app = create_app(load_settings({"DATABASE_URL": url, "PUBLIC_URL": public_url}))
    return TestClient(app, base_url=public_url, headers={"Origin": public_url})


def log_in(client, username="admin", password=PASSWORD, **kwargs):
    return client.post("/api/v1/admin/login", json={"username": username, "password": password}, **kwargs)


def sql(url, query):
    with connect(url) as conn:
        cursor = conn.execute(query)
        return cursor.fetchall() if cursor.description else None


def test_login_me_logout(url):
    client = client_for(url)
    assert client.get("/api/v1/admin/me").status_code == 401
    response = log_in(client, " ADMIN ")
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/v1/admin" in cookie
    assert "secure" not in cookie and "max-age" not in cookie
    assert response.headers["cache-control"] == "no-store"
    token = client.cookies["saarthi_admin"]
    assert client.get("/api/v1/admin/me").json() == {"username": "admin"}
    assert client.post("/api/v1/admin/logout").status_code == 200
    client.cookies.set("saarthi_admin", token)  # a copied cookie must be dead too
    assert client.get("/api/v1/admin/me").status_code == 401


def test_cookie_is_secure_on_https(url):
    response = log_in(client_for(url, "https://chat.example"))
    assert "secure" in response.headers["set-cookie"].lower()


def test_only_hashes_are_stored(url):
    client = client_for(url)
    log_in(client)
    stored = sql(url, "SELECT password_hash FROM admin_users")[0][0]
    assert stored.startswith("$argon2id$") and PASSWORD not in stored
    token_hash = sql(url, "SELECT token_hash FROM admin_sessions")[0][0]
    assert client.cookies["saarthi_admin"].encode() != bytes(token_hash)


def test_wrong_password_and_unknown_user_look_the_same(url, caplog):
    client = client_for(url)
    with caplog.at_level(logging.INFO, "saarthiai"):
        wrong = log_in(client, password="wrong-password-typed")
        unknown = log_in(client, username="nobody-typed-this")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert "failed admin login" in caplog.text
    assert "wrong-password-typed" not in caplog.text and "nobody-typed-this" not in caplog.text


def test_too_many_failures_block_even_the_right_password(url):
    client = client_for(url)
    for _ in range(5):
        assert log_in(client, password="nope").status_code == 401
    blocked = log_in(client)
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0


def test_success_resets_the_count(url):
    client = client_for(url)
    for _ in range(3):
        for _ in range(4):
            log_in(client, password="nope")
        assert log_in(client).status_code == 200


@pytest.mark.parametrize("change", [
    "UPDATE admin_sessions SET last_seen_at = now() - interval '31 minutes'",
    "UPDATE admin_sessions SET expires_at = now() - interval '1 second'",
])
def test_sessions_expire(url, change):
    client = client_for(url)
    log_in(client)
    sql(url, change)
    assert client.get("/api/v1/admin/me").status_code == 401


@pytest.mark.parametrize("origin", ["http://evil.example", "null", None])
def test_changes_need_our_own_origin(url, origin):
    client = client_for(url)
    del client.headers["Origin"]
    headers = {"Origin": origin} if origin else {}
    assert log_in(client, headers=headers).status_code == 403
    assert client.post("/api/v1/admin/logout", headers=headers).status_code == 403


def test_password_reset_ends_sessions(url):
    client = client_for(url)
    log_in(client)
    with connect(url) as conn:
        auth.set_password(conn, "admin", "a different long passphrase")
    assert client.get("/api/v1/admin/me").status_code == 401
    assert log_in(client).status_code == 401


@pytest.mark.parametrize("password", ["short", "a" * 20, "my admin password!!", "x" * 129])
def test_weak_passwords_are_refused(url, password):
    with pytest.raises(ValueError), connect(url) as conn:
        auth.set_password(conn, "admin", password)


def test_bad_input_is_not_echoed(url):
    response = log_in(client_for(url), password="s3cret" * 40)
    assert response.status_code == 422 and "s3cret" not in response.text


def test_limiter_window_passes():
    now = [0.0]
    limiter = auth.Limiter(clock=lambda: now[0])
    assert limiter.take("k", 1, 60) == 0
    assert limiter.take("k", 1, 60) > 0
    now[0] = 61
    assert limiter.take("k", 1, 60) == 0


def test_create_admin_script(database_url, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setattr("builtins.input", lambda prompt: "boss")
    monkeypatch.setattr("getpass.getpass", lambda prompt: PASSWORD)
    assert create_admin.main() == 0
    assert log_in(client_for(database_url), "boss").status_code == 200
    assert PASSWORD not in capsys.readouterr().out
