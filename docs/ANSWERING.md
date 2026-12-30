# Answering: how it works and what was measured

`app/answer.py` answers from the documents. It can be run from the command line; no web address calls it yet.

```
python -m scripts.ask "Library book late ho jaye to kitna fine hai?"
```

## How it works

1. The code detects English, Hindi (Devanagari) or Hinglish.
2. Meaning search returns the best 5 chunks ([RETRIEVAL.md](RETRIEVAL.md)). Keyword search is not used: in testing it pushed a right chunk out of the top 5.
3. The chat model (`CHAT_MODEL`, temperature 0) is told to answer only from those numbered chunks, in that language, or reply `NOT_FOUND`.
4. File names and pages come from the database, by source number. A reply with no valid source number is shown as "not found".
5. A second request gives the model only the question and the cited chunks, and asks whether they answer exactly that. Anything but YES is shown as "not found".
6. If the answer is in the wrong language, the model is asked once more. The new wording is used only if the language is right and the sources are the same.

7. Amounts and dates must be written as the cited chunk writes them (`app/numbers.py`). If not, the model is asked once more; if it still fails, no number is shown, only the file and page.
8. Number words that pass are then turned into digits in code (बत्तीस हजार to 32,000, साढ़े नौ बजे to 9:30). When that is not certain, the words stay.

A prompt that does not fit `NUM_CTX` is an error; nothing is cut off silently. Five chunks of 1,600 Hindi characters are about 2,100 tokens.

## How to test

```
python -m scripts.evaluate_answers --out answers.md
```

The checks are simple text checks, so read the answers in the report too.

## Results (30 December 2026)

`gemma4:e4b-it-qat`, the made-up test PDFs, follow-ups skipped. Before = the first version (combined search, one request). After = the three changes above (steps 2, 5 and 6). Both ran on the same 94 questions; 25 of them were written and committed before the changes.

| Check | Before | After | Pass mark |
|---|---|---|---|
| Correct, English | 17/18 | 18/18 | 80% |
| Correct, Hindi | 10/10 | 9/10 | 80% |
| Correct, Hinglish | 11/11 | 10/11 | 80% |
| Correct, tables | 8/8 | 8/8 | 90% |
| Says not found | 47/55 | 54/55 (**still fails**) | 100% |
| Replies in the question's language | 90/94 | 93/94 | 95% |
| Cited page contains the answer | 38/38 | 38/38 | 90% |

On the 25 new trick questions, "not found" went from 20 to 24.

### Still wrong

| Question | What happens |
|---|---|
| Library card ki late fee kitni hai? | Gives the late-book fine; the second check said YES |
| Hostel ki saalana fees kitni hai? | Writes "battar hazaar" for बत्तीस (32) thousand. Number words are not caught by the number check. Right before the change |
| क्या परीक्षा कक्ष में मोबाइल फोन ले जा सकते हैं? | The second check refuses a right answer ("bringing a phone is forbidden"). Right before the change |
| Counselling me kitne photo le jaane hain? | Right answer in English, also on the second attempt |

## Results with the copy rule

Same date and models. The 94 questions above, and 18 new questions on amounts and dates (`eval/number_questions.jsonl`, asked with `eval/numbers_notice.txt` loaded too). Marking now accepts the document's words or the correct digits.

| Check | 94 questions | 18 number questions, before the rule | with the rule | Pass mark |
|---|---|---|---|---|
| Correct, English | 18/18 | 1/5 | 3/5 | 80% |
| Correct, Hindi | 9/10 | 3/6 | 6/6 | 80% |
| Correct, Hinglish | 9/11 (10/11 before) | 1/7 | 2/7 | 80% |
| Says not found | 54/55 | none asked | none asked | 100% |
| Replies in the question's language | 89/94 (93/94 before) | 18/18 | 17/18 | 95% |
| Amounts and dates copied as written | 37/39 | 15/15 | 11/15 | 100% |

**It does not pass.** No wrong number was shown, but 6 questions got "please check the page" although the answer is in the document: the model wrote Hindi numbers in English letters (`battis hazaar`) or as digits (`8 baje` for आठ बजे), which the rule does not accept.

With questions that have an answer, the middle time went from 6.5 s to 8.8 s.

## Time and memory

Laptop with 16 GB RAM and RTX 3050 4 GB.

| Seconds per question, middle value | Before | After |
|---|---|---|
| Answered questions | 5.1 | 6.5 |
| "Not found" questions | 2.8 | 2.5 |

- Slowest: 31.3 s (the first one, which loads the model).
- Loading from fully cold, including the embedding model, took about 95 s in one try.
- The model does not fit the GPU: 6.2 GB, of which 1.5 GB on the GPU. Free RAM fell to 250-500 MB with other programs open.

## Not built

Follow-up questions, chat memory, the public web address and rate limits.
