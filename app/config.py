"""Settings read from environment variables (see .env.example)."""
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    database_url: str
    public_url: str
    data_dir: Path
    ollama_url: str
    chat_model: str
    embed_model: str
    num_ctx: int
    enable_docs: bool


def _origin(name: str, value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.path not in ("", "/"):
        raise ConfigError(f"{name} must look like http://host:port")
    # Browsers leave the default port out of the Origin header, so leave it out too.
    default_port = ":443" if parts.scheme == "https" else ":80"
    return f"{parts.scheme}://{parts.netloc.lower().removesuffix(default_port)}"


def load_settings(env=os.environ) -> Settings:
    database_url = env.get("DATABASE_URL", "")
    if not database_url:
        raise ConfigError("DATABASE_URL is not set")
    try:
        num_ctx = int(env.get("NUM_CTX", "4096"))
    except ValueError:
        raise ConfigError("NUM_CTX must be a number") from None
    if num_ctx <= 0:
        raise ConfigError("NUM_CTX must be above 0")
    return Settings(
        database_url=database_url,
        public_url=_origin("PUBLIC_URL", env.get("PUBLIC_URL", "http://127.0.0.1:8000")),
        data_dir=Path(env.get("DATA_DIR", "data")),
        ollama_url=_origin("OLLAMA_URL", env.get("OLLAMA_URL", "http://127.0.0.1:11434")),
        chat_model=env.get("CHAT_MODEL", "gemma4:e4b-it-qat"),
        embed_model=env.get("EMBED_MODEL", "bge-m3"),
        num_ctx=num_ctx,
        enable_docs=env.get("ENABLE_DOCS", "0") == "1",
    )
