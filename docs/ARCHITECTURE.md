# SaarthiAI architecture (version 1)

Status: **in development**. Built so far: admin login, PDF upload and extraction, and the model check script. No model has been run or measured.

SaarthiAI is a self-hosted chatbot. Each organisation runs one installation on its own server. Visitors ask questions in English, Hindi, one regional language or Hinglish, and get answers from the organisation's own PDFs.

## 1. Repository today

`app/` (config, database, FastAPI app, admin login, documents, extraction), `migrations/`, `scripts/model_check.py` and `tests/`. The layout in section 3 is the target; the other files are not written yet.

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
| python-dotenv | Lets uvicorn read `.env` |
| psycopg, pgvector | PostgreSQL access and vector type |
| pypdfium2, pillow | PDF text (see section 6) and hidden-text check |
| pdfplumber | Table borders only |
| httpx | Calls Ollama |
| argon2-cffi | Password hashing |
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
| `documents` | id, filename, file_path, sha256, status (pending, processing, ready, failed), error, attempts, replaces_id, created_at |
| `chunks` | id, document_id (delete cascades), page, position, kind (text, table), content, embedding vector(1024) |
| `conversations` | id, token_hash (unique), created_at, last_active_at |
| `messages` | id, conversation_id (delete cascades), role, content, sources (JSON), created_at |

There is no tenant column: one installation serves one organisation. Embeddings use cosine distance. A vector index is added only if search is measured to be slow.

## 6. Document processing

```mermaid
flowchart LR
  U[Upload] --> R[Plan job] --> W[One job per 25 pages] --> X[Assemble job] --> B[Embed job, then ready]
  W -->|cannot be read| F[failed, with a reason]
```

Upload (admin only) sends the PDF as the raw request body, so login is checked before the file is read. It is streamed to disk under a random name, checked for size and the PDF header, and refused if the same bytes are already stored (SHA-256).

`ready` means every chunk has an embedding.

### Chunks

Blocks under the same heading are joined up to about 1,600 characters and cut between sentences (including the Hindi `।`), repeating one sentence. Tables are cut between rows and never mixed with text. Each chunk keeps its heading and first and last page. The size is a starting value, to be tuned when search can be measured.

### Extraction

- **Text comes from pdfium.** In our test, `pdfplumber` text extraction garbled Hindi made by LibreOffice, and pdfium read it almost perfectly (some spaces between words were lost). `pdfplumber` is used only to find table borders.
- Headings are found by size or bold and stored with each block. Repeated page headers and footers are dropped.
- Some PDFs store two columns row by row across the page. When a wide gap repeats on 3 or more lines and both sides read like sentences, the left side is read first and the admin is told to check the text preview. With short cells the row order is kept, with a warning.
- Each table row is stored with its column names. A table that continues on the next page keeps them.
- Words that draw nothing (white, transparent, under 2 pt, off the page) are removed.
- Scanned pages (almost no typed text, pictures over half the page) are rendered at 200 dpi and read with Tesseract (`eng+hin`). The admin is told how many pages used OCR. Tables are read only when every cell has ruled borders; other ruled layouts stay as text with a warning. Headings are not detected on these pages.
- Refused with a reason: damaged, password-protected, too many pages, no text found, scanned while OCR is not installed, old Hindi fonts, badly garbled Hindi.
- Warnings for the admin: pages without text, some garbled words, removed hidden text, text that looks like instructions to an AI.

The extractor runs as a separate process with a time limit and without the database password. On Linux it also has a memory limit.

Known limits: tables without borders are read as plain text; merged cells, three or more columns, a right column stored before the left, scanned columns and rotated pages may come out wrong; a table without borders that has long text in its cells may be read column by column; two separate tables with equal column counts across a page break are joined; hidden-text removal is not a security boundary. **Real documents from the organisation still need to be checked in the text preview.**

### Background processing and recovery

The `jobs` table in PostgreSQL is the queue, so no extra service is needed. An upload adds one `plan` job in the same transaction. Planning adds one `extract` job per 25 pages; when all are done, one `assemble` job builds the blocks and chunks, and one `embed` job embeds them 16 at a time.

- Workers take jobs with `FOR UPDATE SKIP LOCKED`, so two never take the same one. Jobs are taken in page order, so a small file does not wait behind a large one.
- A taken job is locked for a limited time (the job time limit plus 60 seconds). If the worker dies or is restarted, another takes the job after that time. A job taken 3 times without finishing fails.
- A job can run more than once, but saves its result only while the worker still holds it, in one transaction. So there are no duplicate or half-saved results.
- Temporary failures (time limit, crash, database error) are tried 3 times, waiting longer each time. Only the failed part is repeated. Permanent ones fail at once.
- The document list shows the current stage and how many parts and chunks are done. `GET /api/v1/admin/ingestion` shows open jobs, how long the oldest has waited and expired locks. Each job writes one log line with document, stage, attempt, result and seconds.
- If Ollama or the model is not available, the document waits and shows why; it does not fail. Finished batches are kept.
- Embeddings come from Ollama (`bge-m3`, 1024 numbers), chosen for now and not yet measured on our hardware. Each chunk records its model. Changing the model means processing the documents again, and a different vector size needs a migration.
- Replace: the old document stays until the new one is `ready`. Delete: removes the row, its jobs, pages, blocks, chunks and file. Files left behind by a crash are removed when a worker starts.
- Workers run inside the app (`WORKER_CONCURRENCY`), or on their own with `python -m app.worker`, on the same machine or one that shares the data folder.

Limits are settings. The starting values are 150 MB, 1,000 pages, 25 pages per job and 300 seconds per job; see [INGESTION.md](INGESTION.md).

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

### Embeddings with BGE-M3

Version 1 runs BGE-M3 through Ollama. Ollama's library lists it as [`bge-m3`](https://ollama.com/library/bge-m3) (about 1.2 GB, inputs up to 8192 tokens), served by `POST /api/embed`. **It has not been run for this project yet.**

```text
ollama pull bge-m3
POST {OLLAMA_URL}/api/embed
{"model": "bge-m3", "input": ["chunk 1", "chunk 2"], "truncate": false}
-> {"embeddings": [[...1024 numbers], [...]]}
```

- Only `llm.py` calls it: in batches during document processing, and once per question.
- `truncate: false` makes an oversized chunk an error instead of being cut silently.
- The app checks that each vector has 1024 numbers, matching `vector(1024)`.
- Only dense vectors are used. BGE-M3's sparse and multi-vector modes are not used.
- Changing the embedding model means processing every document again.
- Fallback if the model test shows poor results through Ollama: run `BAAI/bge-m3` inside the app with `sentence-transformers`. That adds PyTorch, so it needs approval first.

## 8. API

All paths start with `/api/v1`. Errors are `{"error": {"code": "...", "message": "..."}}` with no internal details.

| Public | Purpose |
| --- | --- |
| `GET /config` | Name, logo, colour, welcome message, languages |
| `POST /chat` | `{question, language?, conversation_token?}`, streams server-sent events: `meta` (token), `token`, `sources`, `done`, `error` |
| `GET /health` | Alive or not, nothing more |

| Admin (session required) | Purpose |
| --- | --- |
| `POST /admin/login`, `POST /admin/logout` | Sessions |
| `GET`, `POST /admin/documents` | List, upload |
| `PUT`, `DELETE /admin/documents/{id}` | Replace, delete |
| `POST /admin/documents/{id}/retry` | Try a failed document again |
| `GET /admin/documents/{id}/text` | Preview extracted text |
| `GET`, `PUT /admin/settings` | Branding, languages, allowed sites, retention |
| `DELETE /admin/conversations` | Delete stored chats |

Voice adds `POST /speech/transcribe` and `POST /speech/synthesize` later. Developer tokens for a future SDK are not built in version 1.

## 9. Widget and iframe

The website adds one line:

```html
<script src="https://chat.college.example/saarthi.js" defer></script>
```

**What `/saarthi.js` does**

1. FastAPI serves it, filling in the button colour and bot name. The script then needs no cross-origin request.
2. It reads its own address (`document.currentScript.src`) to know the SaarthiAI server.
3. It adds one floating button to the page.
4. On the first click it creates an iframe pointing to `{server}/widget`. Later clicks show or hide it.
5. It accepts only a "close" message from that iframe, after checking the message's origin and source window.

**What `/widget` does**

1. FastAPI returns the chat page with `Content-Security-Policy: frame-ancestors 'self' <allowed sites>`, built from the settings on every request (not cached).
2. The browser refuses to show the page inside any site that is not listed. With no site listed, only the SaarthiAI server itself can show it.
3. The page loads `/api/v1/config`, then sends questions to `/api/v1/chat` on its own origin.

```text
College page -> loads saarthi.js -> button -> iframe /widget -> /api/v1/chat
```

A website with its own Content Security Policy must allow the SaarthiAI address in `script-src` and `frame-src`. Microphone permission is added to the iframe only at the voice stage.

## 10. Security boundaries

| Boundary | Controls |
| --- | --- |
| Visitor (untrusted) | No login. Limits below. Can read only public settings and chat |
| Admin | See admin login below |
| Uploads | Admin only; PDF checked by content, size and page limits; stored under generated names |
| Internal | Database and Ollama listen only on the server; secrets in `.env`, never committed |
| Logs | No passwords, tokens or message text |
| Telemetry | FastAPI's built-in telemetry is switched off |

### Admin login

| Control | Value | Basis |
| --- | --- | --- |
| Password | argon2id; 15 to 128 characters | [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b/authenticators): 15 minimum for password-only login |
| Session | Random token, only its SHA-256 stored; HttpOnly, SameSite=Strict cookie, Secure on HTTPS | |
| Session end | 30 minutes idle, 8 hours total, logout, password reset. Configurable | [OWASP session cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) ranges |
| Failed logins | 5 per address in 15 minutes; 100 per username in an hour | Our choice; NIST caps failures at 100 |
| Cross-site requests | Changes need `Origin` equal to `PUBLIC_URL` | |
| First admin | `python -m scripts.create_admin`, no default password | |

Known gaps: no leaked-password list (NIST requires one) and no second factor. Login counts are kept in memory, so a restart clears them. Someone who knows the username can block that login for up to an hour. Behind a proxy on another address, uvicorn must be told to trust it (`FORWARDED_ALLOW_IPS`), or all visitors share one address.

### Direct API misuse

The chat API is public because visitors have no login. **Anyone can call it with a script, and version 1 cannot fully prevent that.** It limits the damage:

| Control | Starting value (to confirm) |
| --- | --- |
| Requests per IP on `/chat` | 10 a minute, 200 a day |
| Answers generated at once | 2, with a short queue, then "busy" |
| Question length | 1,000 characters |
| Request body size | 16 KB for chat |
| Answer length and time | Capped |

- **Origin check:** `/chat` rejects a request whose `Origin` is not the SaarthiAI server's own address. This stops other websites' browser code. A script can fake the header, so it is not authentication.
- **Two different checks:** `frame-ancestors` controls which websites can show the widget. The `Origin` check controls which browser pages can call the API.
- **No CORS** is opened in version 1.
- Limits are kept in memory, which suits one process. The client IP is taken from the proxy header only when the request comes from the trusted proxy.
- Visitors behind one shared network share an IP limit.

### Conversation security

- The server creates the token with Python's `secrets.token_urlsafe(32)` (256 random bits). The browser never chooses it.
- The database stores only its SHA-256 hash.
- It travels in the request body over HTTPS, never in a URL, and is not logged.
- The chat page keeps it in `sessionStorage`, so closing the tab drops it.
- It expires after 24 hours without use (to confirm). An unknown or expired token starts a new conversation without saying why.
- No public endpoint returns chat history, so a stolen token can only continue that chat. A follow-up could still reveal earlier context.

Only public documents should be uploaded.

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

### Development laptop (16 GB RAM, RTX 3050 4 GB VRAM)

**Not tested.** Ollama lists these [download sizes](https://ollama.com/library/gemma4/tags):

| Model | Size | Against 4 GB VRAM |
| --- | --- | --- |
| `gemma4:e4b` (Q4_K_M) | 6.6 GB | Does not fit |
| `gemma4:e4b-it-qat` | 6.1 GB | Does not fit |
| `gemma4:e2b-it-qat` | 4.3 GB | Slightly over |

None fits fully in the GPU. Ollama can place part of a model in system RAM, which is slower. So E4B may run but may be too slow.

Plan:

1. Test `gemma4:e4b-it-qat` with a 4096-token context.
2. If too slow or out of memory, use `gemma4:e2b-it-qat` for development, and check Hindi and Hinglish quality again.
3. Run BGE-M3 on the CPU (`num_gpu: 0`) so the chat model keeps the GPU.
4. If both are too slow, keep developing with E2B and test quality on a stronger machine.

The model name is configuration, so switching needs no code change. `scripts/model_check.py` measures speed on any machine.

### Organisation server

**Provisional estimates, not based on any test.** They become requirements only after benchmarks.

| | Minimum | Recommended |
| --- | --- | --- |
| Use | Text chat, few users at once | Text and voice, several users at once |
| CPU | 8 cores | 8 to 16 cores |
| RAM | 16 GB | 32 GB |
| GPU | NVIDIA with 8 GB VRAM | NVIDIA with 16 GB VRAM |
| Disk | 50 GB SSD | 100 GB SSD |

To confirm them: measure time to first words and total time with 1, 5 and 10 users at once, plus peak RAM and VRAM. A CPU-only server is for demos until measured.

## 12. Build order

1. Admin login and sessions (done)
2. PDF upload, validation and document management, including duplicates (done)
3. Ingestion with job status, retries and recovery (done)
4. Text and table extraction that keeps headings (done, needs checking on real documents)
5. Chunking that keeps document structure
6. Embeddings behind a replaceable interface
7. Hybrid retrieval: keyword and vector search
8. Reranking, only if a benchmark shows it helps
9. Grounded answers with sources and refusal
10. Conversation memory and follow-ups

Chat page, admin page, widget, security testing, voice and deployment follow. The evaluation set (English, Hindi, Hinglish) is started before step 7, so retrieval choices are measured.

Known work for later steps:

- `chunks.embedding` is fixed at 1024 numbers and does not record its model. A model with another size needs a migration (step 6).
- PostgreSQL has `english` and `hindi` text search settings, but Hinglish in English letters matches neither well (step 7).
- The first migration creates the `vector` extension, which normally needs a database superuser. Decide the app's database user before deployment.
- Each request opens a new database connection. Add a pool if load tests show a need.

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
| 4 | Gemma model | Test `gemma4:e4b-it-qat`; fall back to `gemma4:e2b-it-qat` on the laptop |
| 5 | Hinglish reply script | English letters, same style as the question |
| 6 | Chat retention period | None chosen; stored as empty, nothing is deleted |
| 7 | Upload, page and rate limits | Rate limits in section 10; upload 150 MB and 1,000 pages |
| 8 | Python and PostgreSQL versions | To be fixed at project setup |
| 9 | Speech to text | SraVaani 1.5 (needs a Hugging Face login); Whisper for English only if testing needs it |
| 10 | Text to speech | Test Indic Tiny TTS first; browser voice only with the organisation's approval |
| 11 | Audio conversion for browser recordings | Probably ffmpeg; decide at voice stage |
| 12 | HTTPS certificate for a server with no public domain | Organisation's IT to provide |

| 13 | Conversation expiry | 24 hours without use |
| 14 | Server hardware tables | Provisional until benchmarked |
| 15 | Embedding route | BGE-M3 through Ollama |

## 15. Not in version 1

Shared hosting for many organisations, developer SDK, visitor login, OCR, live call-style voice, Rajasthani dialects, BHASHINI.
