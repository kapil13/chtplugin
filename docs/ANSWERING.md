# Answering: how it works and what was measured

`app/answer.py` answers from the documents. It can be run from the command line; no web address calls it yet.

```
python -m scripts.ask "Library book late ho jaye to kitna fine hai?"
```

## How it works

1. The code detects English, Hindi (Devanagari) or Hinglish.
2. Search returns the best 5 chunks ([RETRIEVAL.md](RETRIEVAL.md)).
3. The chat model (`CHAT_MODEL`, temperature 0) is told to answer only from those numbered chunks, in that language, or reply `NOT_FOUND`.
4. File names and pages come from the database, by source number. A reply with no valid source number is shown as "not found".

A prompt that does not fit `NUM_CTX` is an error; nothing is cut off silently. Five chunks of 1,600 Hindi characters are about 2,100 tokens.

## How to test

```
python -m scripts.evaluate_answers --out answers.md
```

The checks are simple text checks, so read the answers in the report too.

## First results (30 December 2026)

`gemma4:e4b-it-qat`, 69 questions (follow-ups skipped), the made-up test PDFs.

| Check | Passed | Pass mark | |
|---|---|---|---|
| Correct, English | 17/18 | 80% | pass |
| Correct, Hindi | 10/10 | 80% | pass |
| Correct, Hinglish | 11/11 | 80% | pass |
| Correct, tables | 8/8 | 90% | pass |
| Says not found | 27/30 (90%) | 100% | **fail** |
| Replies in the question's language | 65/69 (94.2%) | 95% | **fail** |
| Cited page contains the answer | 38/38 | 90% | pass |

### What went wrong

| Question | What happened |
|---|---|
| What is the fine for losing a library book? | Gave the late-book fine |
| Naya library card banwane ki fees kitni hai? | Gave the lost-card replacement fee, in English |
| Offline application ki last date kya hai? | Gave the online application date |
| What time does the hostel gate close? | Said not found: combined search did not put the right chunk in the top 5 |
| Counselling me kitne photo le jaane hain? | Right answer, in English |
| Library kitne din ke liye book deti hai? | Right answer, in English |
| Store record A-0042 ka password word kya hai? | Right answer, in English |

For the hostel question, meaning search alone ranks the right chunk first.

The number check also listed one right answer: it wrote "8" and "9" where the Hindi source has "आठ" and "नौ". It is reported only and does not change an answer.

## Time and memory

Laptop with 16 GB RAM and RTX 3050 4 GB.

- Per question: middle value 4.3 s, slowest 31.1 s (the first one, which loads the model).
- Loading from fully cold, including the embedding model, took about 95 s in one try.
- The model does not fit the GPU: 6.2 GB, of which 1.5 GB on the GPU. Free RAM fell to 250-500 MB with other programs open.

## Not built

Follow-up questions, chat memory, the public web address and rate limits.
