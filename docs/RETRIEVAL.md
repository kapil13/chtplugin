# Retrieval: how it works and what was measured

Search is in `app/search.py`. Answering uses its meaning search only ([ANSWERING.md](ANSWERING.md)); no web address calls it yet.

## How it works

Only chunks of `ready` documents are searched.

| Part | How |
|---|---|
| Meaning search | Cosine similarity of BGE-M3 embeddings, exact search, no index |
| Keyword search | PostgreSQL `simple` text search, any word of the question, rarer words count more |
| Combined (`search`) | Reciprocal rank fusion of the top 20 from each; returns the best 5 |

The `simple` setting keeps Hindi words whole (checked on PostgreSQL 18, UTF-8). It does no stemming, so "close" does not match "closes". `ts_rank` is not used because it cannot tell a rare word from "the" or "है".

## How to measure

Needs the documents in the database and Ollama running:

```
python -m scripts.evaluate --out results.md
```

The questions are in `eval/questions.jsonl`, written for the made-up test PDFs. A chunk is correct when it contains the question's expected text.

## Results (30 December 2026)

Windows laptop, real BGE-M3, 2,147 chunks from 10 generated PDFs, 44 answerable and 10 unanswerable questions.

| Method | Right chunk first | In top 3 | In top 5 |
|---|---|---|---|
| Meaning only | 43 | 44 | 44 |
| Keyword only | 36 | 39 | 39 |
| Combined | 39 | 42 | 44 |

- Follow-up questions as asked, not counted above: meaning search put 4 of 5 in the top 5, combined 5 of 5. Rewritten as full questions, all were found. Rewriting is not built.
- Time per question, middle value: 86 ms to embed, 287 ms to search.
- A score limit cannot decide "not found": unanswerable questions scored 0.411 to 0.667 in similarity, answerable ones 0.353 to 0.744.

## What this does not show

- The PDFs are generated. The small ones have only a few chunks each and the large ones are repetitive, so real documents will probably score lower.
- Meaning search alone ranked better than combined here. Whether keyword search helps on real documents is not known.
- Reranking was not tried: there is no miss in the top 5 for it to fix.
- Search time grows with the number of chunks, because keyword search splits every chunk into words each time.
