# Document ingestion: design, measurements and limits

## 1. Architecture

```
upload -> plan -> extract (25 pages per job, OCR for scans) -> assemble + chunk -> embed -> ready
          jobs are rows in PostgreSQL; workers run inside the API or as `python -m app.worker`
```

Retries, restarts, replacement and deletion are described in [ARCHITECTURE.md](ARCHITECTURE.md), section 6.

## 2. Technology choices

| Need | Chosen | Not chosen, and why |
|---|---|---|
| Job queue | A table in PostgreSQL (`FOR UPDATE SKIP LOCKED`) | Celery: Windows is not officially supported, and it needs a broker. RQ, Dramatiq: need a broker (normally Redis). Procrastinate: PostgreSQL based, but one more dependency for what about 100 lines do here. |
| Text | pdfium (`pypdfium2`), one process per job | PyMuPDF: AGPL or paid licence. `pdfplumber` for text: garbled Hindi in our test. |
| Tables | `pdfplumber`, only on pages with drawn lines | Docling and other model-based tools: much heavier on a CPU. Worth testing if real documents have borderless tables. |
| OCR | Tesseract, `eng+hin` | PaddleOCR: a heavier install. Worth comparing on real Hindi scans. |
| Embeddings | BGE-M3 through Ollama, behind `app/embed.py` | Not final: not yet measured. |
| Vector search | pgvector, exact search, no index | An index is added when search on real data is measured to be too slow. |

**When to add Redis or a separate queue:** if job throughput ever makes PostgreSQL the bottleneck. A job here is seconds of work, so that is far away.

## 3. Hardware

Not yet known for the models: GPU memory, embedding speed and chat speed. The test machine had no GPU and could not download models.

For reading documents only: one CPU core per worker, under 100 MB of RAM per reader process in our tests, and disk for the PDFs plus about 70 MB per 10,000 chunks in the database.

## 4. Measurements

Measured on a 2-core Linux machine, Python 3.13, PostgreSQL 16, pgvector 0.6.0, with **generated** PDFs (a table on every third page). Real documents will differ.

| Test | Result |
|---|---|
| Read 100 pages | 3.6 s |
| Read 300 pages | 9.7 s |
| Read 1,000 pages, 1 worker | 38 s (about 1,570 pages/min), 74 MB peak |
| Read 1,000 pages, 2 at once | 20 s |
| 300 pages, 165 MB of page pictures | 8 s, 65 MB peak |
| Upload that file | server peak memory did not rise |
| Join and chunk 1,000 pages | under 1 s, 60 MB |
| OCR, one core, clean or lightly damaged generated pages | 0.7 to 1.7 s per page, character errors under 0.5% |
| Save chunks with vectors | about 7,000 rows/s |
| Exact search, 10,000 / 100,000 chunks | about 40 ms / 310 ms |

A test with two worker processes, a stand-in for Ollama, 1,400 pages in three files and a worker killed with SIGKILL once during reading and once during embedding: all files finished, no chunk missing or doubled. It took about 2 minutes, mostly waiting for the killed job's lock to run out (90 s in that test).

**Estimates:** 10,000 typed pages need about 6 minutes of reading on one core. 1,000 scanned pages need about 20 to 30 minutes. A typed page gave about 3 chunks in these files.

### Windows laptop with real BGE-M3 (30 December 2026)

16 GB RAM, RTX 3050 4 GB. Uploaded through the API with one worker; **generated** PDFs with about 1.3 chunks per page. Measured at commit `0e44aa3`.

| Pages | Chunks | Reading | Embedding | Upload to ready |
|---|---|---|---|---|
| 100 | 133 | about 7 s | about 5 s | 14 s |
| 500 | 666 | about 35 s | about 29 s | 66 s |
| 1,000 | 1,333 | about 82 s | about 62 s | 147 s |

Peak memory: API server 84 MB, PDF reader 54 MB, Ollama 1.34 GB, GPU about 1.1 GB. PostgreSQL was not measured. Only about 400 MB of RAM was free at times, so other programs may have affected the times.

The server was killed with 336 of 666 chunks embedded and started again. Those 336 rows were not written again, and the document finished with 666 chunks and no duplicates. It was ready 382 s after the restart, mostly waiting for the job lock to run out.

#### Second run, same day, at commit `d9ced9b`

Same laptop and files. The pages are light (139 words each). The chat model was unloaded first, so memory while answering is not included.

| Pages | Chunks | Reading | Embedding | Upload to ready |
|---|---|---|---|---|
| 100 | 133 | 5.6 s | 4.4 s | 11.3 s |
| 500 | 666 | 28.3 s | 20.8 s | 50.1 s |
| 1,000 | 1,333 | 62.2 s | 41.3 s | 104.5 s |

Peak memory: Ollama (BGE-M3) 1.27 GB, PostgreSQL at most 196 MB (added working sets, shared memory counted more than once), API server and worker 123 MB, PDF reader 63 MB, GPU 1,376 MB of 4,096 (whole card).

Small PDFs (typed English, typed Hindi, mixed, tables, two columns, scanned, numbers) were ready in 2.2 to 3.5 s. Damaged and password-protected files failed with a reason, and a duplicate upload was refused (409). The server was killed with 304 of 666 chunks embedded: ready 374 s after the restart, 666 chunks, 666 embeddings, none written again.

#### Two columns, uploaded through the API

Two made-up PDFs with different text in each column:

- Printed by Chrome from a two-column layout (2 pages, English and Hindi): **correct order**, the whole left column then the right, each under its own heading. One Hindi heading got an extra space (`परी क्षा`).
- Written into the file row by row across both columns (1 page, English): **wrong order**. The two columns were mixed line by line, both headings joined as "Library Hostel", and no warning was shown.

**After the fix** (commit `54b84b2`), the second PDF reads in the correct order, under the headings "Library" and "Hostel", with a warning to check the text preview. The other 15 test and fixture PDFs extract exactly as before. `test_two_columns_stay_in_order` now checks the order and failed before the fix.

**Unknown:** OCR accuracy on real scans, table quality on real documents, embedding time for real documents, a kill during reading, Ollama stopping during a run.

## 5. Benchmark plan and targets

Use 5 to 10 real documents: typed English, typed Hindi, scanned Hindi, tables, two columns, and one large file. Type out a few pages correctly to compare against.

```
python -m scripts.benchmark big.pdf --workers 2 --embed --database
python -m scripts.benchmark page.pdf --truth page.txt
```

`--embed` needs `ollama pull bge-m3`. Also note peak RAM, GPU memory and CPU from Task Manager while it runs.

| Target (proposed, confirm after real tests) | |
|---|---|
| Kill a worker at any time | no missing or duplicate chunks |
| Typed pages | at least 600 per minute per worker |
| One reader process | at most 500 MB |
| Character errors on real Hindi scans | at most 5% |

## 6. Risks and trade-offs

- Generated test pages make OCR and table results look better than real ones will.
- Tables inside scans are read only when every cell has ruled borders; tables without borders are not detected. Headings are not detected on scanned pages.
- Chunk size is counted in characters and has not been tuned.
- After a crash, the job waits for its lock to run out (6 minutes with the default time limit).
- Workers on a second machine would need a shared data folder.
- The database queue is simple to run, but has fewer tools than Celery: no dashboard beyond the ingestion status endpoint.
