import dataclasses

from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app


def settings(url, **extra):
    return load_settings({"DATABASE_URL": url, **extra})


def test_health_after_startup_migration(database_url):
    with TestClient(create_app(settings(database_url))) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-content-type-options"] == "nosniff"


def test_health_hides_database_details():
    broken = create_app(settings("postgresql://user:topsecret@127.0.0.1:1/none"))
    response = TestClient(broken).get("/api/v1/health")  # no startup, database unreachable
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "unavailable"
    assert "topsecret" not in response.text and "127.0.0.1" not in response.text


def test_errors_share_one_shape(database_url):
    app = create_app(settings(database_url))

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret detail")

    client = TestClient(app)
    missing = client.get("/nothing")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    crashed = client.get("/boom")
    assert crashed.status_code == 500
    assert "secret detail" not in crashed.text
    assert crashed.headers["x-content-type-options"] == "nosniff"


def test_docs_are_off_unless_enabled(database_url):
    off = create_app(settings(database_url))
    assert TestClient(off).get("/api/v1/openapi.json").status_code == 404
    on = create_app(dataclasses.replace(off.state.settings, enable_docs=True))
    assert TestClient(on).get("/api/v1/openapi.json").status_code == 200


def test_large_bodies_are_refused():
    app = create_app(settings("postgresql://x@127.0.0.1:1/none"))

    @app.post("/echo")
    def echo(body: dict):
        return {}

    client = TestClient(app)
    big = b'{"a": "' + b"x" * (64 * 1024) + b'"}'
    headers = {"Content-Type": "application/json"}
    assert client.post("/echo", content=big, headers=headers).status_code == 413
    chunked = client.post("/echo", content=iter([big[:40000], big[40000:]]), headers=headers)
    assert chunked.status_code == 413
    assert chunked.json()["error"]["code"] == "too_large"
