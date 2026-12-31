# Answering: how it works and what was measured

`app/answer.py` answers from the documents. It can be run from the command line; no web address calls it yet.

```
python -m scripts.ask "Library book late ho jaye to kitna fine hai?"
```

## How it works

1. The code detects English, Hindi (Devanagari) or Hinglish.
2. Meaning search returns the best 5 chunks ([RETRIEVAL.md](RETRIEVAL.md)), plus up to 3 single sentences or table rows (with the line after each) from other chunks, so one fact among many is still found. Keyword search is not used.
3. The chat model (`CHAT_MODEL`, temperature 0) is told to answer only from those numbered chunks, in that language, or reply `NOT_FOUND`.
4. File names and pages come from the database, by source number. A reply with no valid source number is shown as "not found".
5. A second request gives the model only the question and the cited chunks, and asks what was asked, what the text states, and whether they are the same. Anything but a YES verdict is shown as "not found".
6. If the answer is in the wrong language, the model is asked to translate it. The translation is used only if the language is right and every number and source number is unchanged.

7. Every amount and date must have the same value as one in the cited chunk (`app/numbers.py`): 8 matches आठ, but 72,000 does not match बत्तीस हजार. If not, the model is asked once more; if it still fails, no number is shown, only the file and page.
8. Number words that pass are then turned into digits 0-9 in code, as are Hindi digits and spoken times (half past one to 1:30) (बत्तीस हजार to 32,000, साढ़े नौ बजे to 9:30). When that is not certain, the words stay.

9. A Hinglish question that ends in "not found" is rewritten in Devanagari by the model and tried once more (steps 2 to 5). The reply stays in Hinglish.

A prompt that does not fit `NUM_CTX` is an error; nothing is cut off silently. Five chunks of 1,600 Hindi characters are about 2,100 tokens.

Documents uploaded before the passage search need this once: `python -m scripts.add_passages`.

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

## Results with value matching

The first copy rule compared spelling and held back right answers. Comparing values instead, on the same 94 questions and on 30 number questions (12 of them written before this change). "Before" is the spelling rule.

| Check | 94: before | 94: after | 30: before | 30: after | Pass mark |
|---|---|---|---|---|---|
| Correct, English | 18/18 | 18/18 | 4/9 | 4/9 | 80% |
| Correct, Hindi | 9/10 | 9/10 | 9/9 | 9/9 | 80% |
| Correct, Hinglish | 9/11 | 11/11 | 3/12 | 5/12 | 80% |
| Says not found | 54/55 | 54/55 | none asked | none asked | 100% |
| Replies in the question's language | 89/94 | 89/94 | 26/30 | 29/30 | 95% |
| Amounts and dates copied as written | 37/39 | 39/39 | 16/21 | 20/21 | 100% |

**It still does not pass.** On the number questions:

- Search did not put the notice in the top 20 for the laboratory deposit, library security deposit and grievance office (Hinglish), and ranked it 8th for sports day (English). The notice is one chunk holding many unrelated facts.
- The second check refused right answers (canteen closing time, hostel gate, sports day, examination fee). The examination fee questions are also unclear: the fee table has exam fees too.
- One hostel fee answer mixed scripts (`bत्तीस thousand`) and was held back.
- Two right answers are marked wrong: the dinner question's expected answer lacks digits, and one reply wrote "21 August" for इक्कीस अगस्त. The expected answers were not changed after the run.

## Results with passage search, translation and the new check

31 December 2026. "Before" is the code with value matching. The new PDFs (`eval/generic/`: hospital, company, government, mixed, scanned) were written and committed before the changes and not used to design them.

| Check | 94 before | 94 after | 30 numbers before | after | 44 new before | after | Pass mark |
|---|---|---|---|---|---|---|---|
| Correct, English | 18/18 | 18/18 | 4/9 | 7/9 | 12/13 | 12/13 | 80% |
| Correct, Hindi | 9/10 | 10/10 | 9/9 | 9/9 | 9/9 | 9/9 | 80% |
| Correct, Hinglish | 11/11 | 10/11 | 5/12 | 9/12 (**fails**) | 11/12 | 10/12 | 80% |
| Says not found | 54/55 | 54/55 (**fails**) | none | none | 10/10 | 10/10 | 100% |
| Replies in the question's language | 89/94 | 94/94 | 29/30 | 30/30 | 41/44 | 42/44 | 95% |
| Amounts and dates accepted | 39/39 | 39/40 (**fails**) | 20/21 | 28/29 (**fails**) | 32/32 | 31/32 (**fails**) | 100% |
| Seconds, answered question (middle) | 8.6 | 15.4 | 10.1 | 15.0 | 9.3 | 16.3 | |

- On the new PDFs, 39 of 44 passed every check both before and after. English pages: 22/22 after.
- The new check sometimes writes matching "asked" and "stated" lines and still says NO (community hall rent, also when asked in Hindi).
- Kachra gaadi (Hinglish) is not found; the same question in Devanagari is answered.
- Two "hostel fee" answers were held back: the model spelled बत्तीस in a way the code does not read.
- "Naya library card" fees: the lost-card price is now given for a new card.
- The locker deposit fails because the text read from that PDF joins two words (राशिचार).
- On the old questions alone, the new check wording refused 1 of 64 right answers (old wording 7) and let through 1 of 9 wrong ones (old 1).

### Second try in Hindi script

All 53 Hinglish questions again. One more became right (kachra gaadi); "not found" stayed at 17 of 18; no answer that was found before changed. "samudayik bhawan ka kiraya" is now answered. A question the documents cannot answer takes roughly 10 to 20 s longer, because it is searched twice. "Community hall" is still not found: the model wrote it as कम्युनिटी हॉल, not सामुदायिक भवन.

**Upload is slower.** Each 16 chunks now take about 15.5 s to embed instead of about 6 s. 100 pages: 55 s before, 138 s after. 500 and 1,000 pages were not measured after (the laptop went into standby); from the same rate expect about 11 and 23 minutes, against 4.6 and 9.3 before.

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
