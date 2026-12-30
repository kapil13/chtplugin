import pytest

from app.config import ConfigError, load_settings

BASE = {"DATABASE_URL": "postgresql://x@localhost/db"}


def test_defaults():
    s = load_settings(BASE)
    assert s.public_url == "http://127.0.0.1:8000"
    assert s.num_ctx == 4096
    assert s.enable_docs is False


def test_public_url_is_normalised():
    assert load_settings({**BASE, "PUBLIC_URL": "HTTPS://Chat.Example/"}).public_url == "https://chat.example"


@pytest.mark.parametrize("given, origin", [
    ("https://chat.example:443", "https://chat.example"),
    ("http://chat.example:80", "http://chat.example"),
    ("http://chat.example:443", "http://chat.example:443"),
])
def test_default_port_is_dropped(given, origin):
    assert load_settings({**BASE, "PUBLIC_URL": given}).public_url == origin


@pytest.mark.parametrize("env", [
    {},
    {**BASE, "NUM_CTX": "many"},
    {**BASE, "NUM_CTX": "0"},
    {**BASE, "PUBLIC_URL": "chat.example"},
    {**BASE, "PUBLIC_URL": "http://chat.example/path"},
])
def test_bad_values_are_rejected(env):
    with pytest.raises(ConfigError):
        load_settings(env)


def test_ocr_reads_english_first_by_default():
    # With Hindi first, Tesseract misread many numbers in English text ("100" as "00").
    assert load_settings(BASE).ocr_languages == "eng+hin"
