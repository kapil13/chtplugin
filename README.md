# chtplugin

SaarthiAI: a self-hosted multilingual chatbot that organisations add to their website. It answers from their own PDF documents.

**Status:** early development. Configuration, database schema and a health check exist. There is no chat yet.

- [Architecture](docs/ARCHITECTURE.md)

## Development setup (Windows, no Docker)

Needs Python 3.10 or newer, PostgreSQL with [pgvector](https://github.com/pgvector/pgvector#windows), and [Ollama](https://ollama.com/download/windows).

In PowerShell, from the repository folder:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
createdb -U postgres saarthiai
copy .env.example .env    # then put your database password in .env
uvicorn app.main:create_app --factory --env-file .env
```

Open http://127.0.0.1:8000/api/v1/health. It should show `{"status":"ok"}`. Database tables are created at startup.

## Tests

Database tests create and drop their own temporary databases. Without `TEST_DATABASE_URL` they are skipped.

```powershell
$env:TEST_DATABASE_URL = "postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/postgres"
pytest
```

## Model check

```powershell
ollama pull gemma4:e4b-it-qat
ollama pull bge-m3
python scripts/model_check.py --chat gemma4:e4b-it-qat
```

If it is too slow or runs out of memory, try `gemma4:e2b-it-qat`.
