# SaarthiAI architecture (version 1)

Status: **draft for review**. No application code exists yet. Nothing here has been run or measured.

SaarthiAI is a self-hosted chatbot. Each organisation runs one installation on its own server. Visitors ask questions in English, Hindi, one regional language or Hinglish, and get answers from the organisation's own PDFs.

## 1. Repository today

One commit ("Initial commit") containing `README.md`. No code, dependencies or configuration.

## 2. System overview

```mermaid
flowchart LR
  V[Visitor browser] --> L[saarthi.js loader]
  L --> F[Chat iframe]
  F -->|/api/v1 public| P[Reverse proxy: HTTPS]
  A[Admin browser] -->|/api/v1/admin| P
  P --> API[FastAPI app]
  API --> DB[(PostgreSQL + pgvector)]
  API --> FS[(PDF files)]
  API --> O[Ollama: Gemma 4 E4B, BGE-M3]
  API -.later.-> S[Speech service]
```

| Component | Responsibility |
| --- | --- |
| Loader (`saarthi.js`) | Adds the floating button and the iframe. Holds no secrets |
| Chat page | Messages, language choice, sources, errors |
| Admin page | Login, documents, settings |
| FastAPI app | Public and admin APIs, document processing, retrieval, prompts, rate limits, static files |
| PostgreSQL + pgvector | Settings, documents, chunks, embeddings, conversations, admin sessions |
| Ollama | Runs the chat and embedding models. Not exposed outside the server |
| Reverse proxy (Caddy) | HTTPS in production |
| Speech service | Speech to text and text to speech, added after the text chatbot works |

## 3. Backend

One FastAPI process. No task queue, cache server or microservices in version 1.

```text
app/
  main.py          app setup, static files, security headers
  config.py        settings from environment variables
  db.py            connections and SQL migrations
  auth.py          admin login, sessions
  limits.py        rate and size limits
  api/public.py    visitor endpoints
  api/admin.py     admin endpoints
  rag/ingest.py    PDF to chunks to embeddings
  rag/retrieve.py  question rewrite and search
  rag/answer.py    prompt, streaming, sources
  llm.py           the only code that calls Ollama
web/
  widget/saarthi.js
  chat/            iframe page
  admin/           admin page
migrations/        numbered SQL files
tests/
scripts/           model tests, backup, restore
docs/
```

Libraries proposed beyond the approved plan, all small and common:

| Library | Why |
| --- | --- |
| uvicorn | Runs FastAPI |
| psycopg, pgvector | PostgreSQL access and vector type |
| pdfplumber | Text and table extraction (to be confirmed by test) |
| httpx | Calls Ollama |
| argon2-cffi | Password hashing |
| python-multipart | File uploads |
| pytest | Tests |

Migrations are plain numbered SQL files applied at startup, so no ORM or migration tool is needed.

## 4. Frontend

Plain HTML, CSS and JavaScript with no build step, served by FastAPI. Model output and file names are inserted as text, never as HTML.

## 5. Database

```mermaid
erDiagram
  admin_users ||--o{ admin_sessions : has
  documents ||--o{ chunks : contains
  conversations ||--o{ messages : contains
```

| Table | Main columns |
| --- | --- |
| `admin_users` | id, username (unique), password_hash, created_at |
| `admin_sessions` | token_hash (key), admin_id, expires_at |
| `settings` | one row: bot_name, logo, colour, welcome_message, languages[], allowed_origins[], retention_days |
| `documents` | id, filename, file_path, sha256, status (pending, processing, ready, failed), error, created_at |
| `chunks` | id, document_id (delete cascades), page, position, kind (text, table), content, embedding vector(1024) |
| `conversations` | id (random UUID), created_at, last_active_at |
| `messages` | id, conversation_id (delete cascades), role, content, sources (JSON), created_at |

There is no tenant column: one installation serves one organisation. Embeddings use cosine distance. A vector index is added only if search is measured to be slow.

## 6. Document processing

```mermaid
flowchart LR
  U[Upload] --> C[Check type and size] --> R[Row: pending] --> X[Extract text and tables] --> K[Split into chunks] --> E[BGE-M3 embeddings] --> D[Save and mark ready]
```

- Only text PDFs. A PDF with no extractable text is marked failed with a reason (no OCR).
- Old Hindi fonts can extract as garbled text. The admin can preview extracted text before trusting a document.
- Each table row is stored with its title and column headings, for example `Fee structure | Course: B.Tech CSE | Year: 2 | Fee: ...`.
- A table continuing onto the next page inherits the previous headings. Merged cells and complex layouts may still fail and need testing.
- Starting chunk size: about 500 tokens with a small overlap. Tuned by test.
- Processing runs in the background. Rows left in `processing` after a restart go back to `pending`.
- Replace: new chunks are built first, then swapped in one transaction. Search never sees a half-updated document.
- Delete: removes the file, the row and its chunks.

## 7. Question to answer (RAG)

```mermaid
sequenceDiagram
  participant W as Chat page
  participant A as FastAPI
  participant D as Database
  participant O as Ollama
  W->>A: question, conversation id
  A->>D: recent messages
  A->>O: rewrite as a full question (follow-up or Hinglish)
  A->>O: embed question
  A->>D: closest chunks
  A->>O: rules + chunks + question
  O-->>A: answer tokens
  A-->>W: stream tokens, then sources
  A->>D: save messages
```

- Follow-ups: the last few messages are used to rewrite "Aur hostel ka?" into a full question.
- The rewrite costs one extra model call. Skipping it for simple first questions is decided after timing.
- Hinglish: the reply uses the same style as the question.
- Not found: if no chunk is close enough, the app returns a fixed "not found" message without asking the model. Otherwise the model is told to answer only from the chunks. The threshold is tuned by test. This reduces invented answers but cannot guarantee none.
- Source names come from the database, not from the model's text.
- Document text is passed as quoted reference material. The model has no tools and cannot change anything.
- Model names and context length are configuration. The context length is set explicitly.

## 8. API

All paths start with `/api/v1`. Errors are `{"error": {"code": "...", "message": "..."}}` with no internal details.

| Public | Purpose |
| --- | --- |
| `GET /config` | Name, logo, colour, welcome message, languages |
| `POST /chat` | `{question, language?, conversation_id?}`, streams server-sent events: `token`, `sources`, `done`, `error` |
| `GET /health` | Alive or not, nothing more |

| Admin (session required) | Purpose |
| --- | --- |
| `POST /admin/login`, `POST /admin/logout` | Sessions |
| `GET`, `POST /admin/documents` | List, upload |
| `PUT`, `DELETE /admin/documents/{id}` | Replace, delete |
| `GET /admin/documents/{id}/text` | Preview extracted text |
| `GET`, `PUT /admin/settings` | Branding, languages, allowed sites, retention |
| `DELETE /admin/conversations` | Delete stored chats |

Voice adds `POST /speech/transcribe` and `POST /speech/synthesize` later. Developer tokens for a future SDK are not built in version 1.

## 9. Widget and iframe

```html
<script src="https://chat.college.example/saarthi.js" defer></script>
```

- The loader creates the button and an iframe pointing to `/widget` on the SaarthiAI server.
- The iframe isolates styles and scripts. It gets microphone permission only when voice is added.
- `/widget` sends `Content-Security-Policy: frame-ancestors` built from the allowed sites. With none configured, other sites cannot embed it.
- The chat page calls the API from its own origin, so no cross-origin (CORS) access is opened in version 1.

## 10. Security boundaries

| Boundary | Controls |
| --- | --- |
| Visitor (untrusted) | No login. Rate limit per IP, question length limit, can read only public settings and chat |
| Admin | Argon2 password hash; random session token stored hashed; HttpOnly, Secure, SameSite=Strict cookie; Origin check on changes; login attempts limited; first admin made by a command, no default password |
| Uploads | Admin only; PDF checked by content, size and page limits; stored under generated names |
| Internal | Database and Ollama listen only on the server; secrets in `.env`, never committed |
| Logs | No passwords, tokens or message text |

Limits of these controls: the allowed-sites list stops other websites embedding the chat, but not a program calling the public API directly; rate limits are the protection there. A conversation id works like a password to that conversation. Only public documents should be uploaded.

Rate limits are kept in memory, which suits one process. Behind the proxy, the client IP is trusted only from the proxy.

Retention: chats older than `retention_days` are deleted daily. Backups keep deleted data until the backup itself expires.

## 11. Deployment

| | Development | Organisation server |
| --- | --- | --- |
| Where | Windows laptop, no Docker | Linux with Docker Compose |
| Services | FastAPI, PostgreSQL + pgvector, Ollama installed directly | Caddy, app, database, Ollama, speech (optional) |

- Installing pgvector on Windows needs Microsoft's C++ build tools.
- Backup covers the database and PDF files together. Restore is tested before release.
- The Docker setup is tried on a second machine or a Linux virtual machine, early and again before release.
- An offline organisation needs model files copied by hand.

## 12. Build order

1. Architecture and project setup
2. Model and embedding tests (language quality, Hinglish, speed, memory)
3. Database
4. Backend and document processing
5. RAG and PDF question answering, including tables, follow-ups and "not found"
6. Chat page and admin page
7. Documented APIs
8. Loader and iframe
9. Security testing
10. Voice
11. Deployment and demo

Note: the chat and admin pages (6) need the API, so endpoints are written with steps 4 to 6. Step 7 finishes and documents them.

## 13. Testing

| Area | Test |
| --- | --- |
| Languages | 30 questions per language, at least 24 correct (proposed) |
| PDF tables | 10 table questions, at least 9 exact |
| Hinglish | 10 questions, at least 8 correct |
| Follow-ups | 10 conversations, at least 8 correct, plus topic changes |
| Missing information | 10 questions including near matches, all must say not found |
| Security | Login and authorisation, public/admin separation, rate limits, embedding restriction, file type and size, secrets and internal details in errors, PDF prompt injection, deletion and retention, backup and restore, error handling and logs |

## 14. Open decisions

| # | Decision | Current assumption, to confirm |
| --- | --- | --- |
| 1 | Regional language | None chosen |
| 2 | Demo organisation | Made-up college |
| 3 | Server hardware | Unknown; NVIDIA GPU preferred |
| 4 | Gemma model tag | `gemma4:e4b`; its Ollama download is several GB larger than first estimated, so test laptop memory first |
| 5 | Hinglish reply script | English letters, same style as the question |
| 6 | Chat retention period | None chosen |
| 7 | Upload, page and rate limits | To be set |
| 8 | Python and PostgreSQL versions | To be fixed at project setup |
| 9 | Speech to text | SraVaani 1.5 (needs a Hugging Face login); Whisper for English only if testing needs it |
| 10 | Text to speech | Test Indic Tiny TTS first; browser voice only with the organisation's approval |
| 11 | Audio conversion for browser recordings | Probably ffmpeg; decide at voice stage |
| 12 | HTTPS certificate for a server with no public domain | Organisation's IT to provide |

## 15. Not in version 1

Shared hosting for many organisations, developer SDK, visitor login, OCR, live call-style voice, Rajasthani dialects, BHASHINI.
