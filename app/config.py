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
    admin_idle_minutes: int
    admin_max_hours: int
    max_upload_mb: int
    max_pdf_pages: int
    extract_timeout: int
    pages_per_job: int
    worker_concurrency: int
    tesseract_cmd: str
    ocr_languages: str
    embed_batch_size: int


def _origin(name: str, value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.path not in ("", "/"):
        raise ConfigError(f"{name} must look like http://host:port")
    # Browsers leave the default port out of the Origin header, so leave it out too.
    default_port = ":443" if parts.scheme == "https" else ":80"
    return f"{parts.scheme}://{parts.netloc.lower().removesuffix(default_port)}"


def _number(env, name: str, default: str, minimum: int = 1) -> int:
    try:
        value = int(env.get(name, default))
    except ValueError:
        raise ConfigError(f"{name} must be a number") from None
    if value < minimum:
        raise ConfigError(f"{name} must be at least {minimum}")
    return value


def load_settings(env=os.environ) -> Settings:
    database_url = env.get("DATABASE_URL", "")
    if not database_url:
        raise ConfigError("DATABASE_URL is not set")
    return Settings(
        database_url=database_url,
        public_url=_origin("PUBLIC_URL", env.get("PUBLIC_URL", "http://127.0.0.1:8000")),
        data_dir=Path(env.get("DATA_DIR", "data")),
        ollama_url=_origin("OLLAMA_URL", env.get("OLLAMA_URL", "http://127.0.0.1:11434")),
        chat_model=env.get("CHAT_MODEL", "gemma4:e4b-it-qat"),
        embed_model=env.get("EMBED_MODEL", "bge-m3"),
        num_ctx=_number(env, "NUM_CTX", "4096"),
        enable_docs=env.get("ENABLE_DOCS", "0") == "1",
        # OWASP session cheat sheet: 15-30 minutes idle for lower risk, 4-8 hours in total.
        admin_idle_minutes=_number(env, "ADMIN_IDLE_MINUTES", "30"),
        admin_max_hours=_number(env, "ADMIN_MAX_HOURS", "8"),
        # Starting values, not requirements. See docs/INGESTION.md for the measurements.
        max_upload_mb=_number(env, "MAX_UPLOAD_MB", "150"),
        max_pdf_pages=_number(env, "MAX_PDF_PAGES", "1000"),
        extract_timeout=_number(env, "EXTRACT_TIMEOUT_SECONDS", "300"),  # per job
        pages_per_job=_number(env, "PAGES_PER_JOB", "25"),
        worker_concurrency=_number(env, "WORKER_CONCURRENCY", "1", minimum=0),
        tesseract_cmd=env.get("TESSERACT_CMD") or "tesseract",
        ocr_languages=env.get("OCR_LANGUAGES") or "hin+eng",
        embed_batch_size=_number(env, "EMBED_BATCH_SIZE", "16"),
    )
