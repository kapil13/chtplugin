"""Ask every question of the documents in DATABASE_URL, with the real models, and check each answer.

    python -m scripts.evaluate_answers [--questions eval/questions.jsonl] [--out answers.md]

"answer" is a list of facts that must all appear; "|" separates accepted spellings of one fact.
The checks are simple text checks: read the answers in the report too. Follow-ups are skipped.
"""
import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from app import language
from app.answer import CITATION, answer
from app.config import load_settings
from app.db import connect
from scripts.evaluate import contains

# Pass marks agreed before the first run.
MARKS = [("correct: English", 80), ("correct: Hindi", 80), ("correct: Hinglish", 80), ("correct: tables", 90),
         ("says not found", 100), ("replies in the question's language", 95),
         ("cited page contains the answer", 90)]
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def plain(text: str) -> str:
    """Without source numbers, with Latin digits."""
    return CITATION.sub(" ", text).translate(DIGITS).casefold()


def has(text: str, spelling: str) -> bool:
    """Whole words for English letters and digits, so "4" is not found inside "14"."""
    wanted = spelling.translate(DIGITS).casefold()
    return re.search(rf"(?<![a-z0-9]){re.escape(wanted)}(?![a-z0-9])", text) is not None


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d+(?:,\d+)*", plain(text))}


def judge(question: dict, result: dict) -> dict:
    """True, False or None (does not apply) for each check of one answer."""
    reply = plain(result["answer"])
    facts = question.get("answer")
    sources = " ".join(s["content"] for s in result["sources"])
    checks = {"says not found": None, "correct": None, "cited page contains the answer": None,
              "replies in the question's language": language.detect(reply) == question["language"]}
    if facts is None:
        checks["says not found"] = not result["found"]
    else:
        checks["correct"] = result["found"] and all(any(has(reply, s) for s in f.split("|")) for f in facts)
        if result["found"]:
            checks["cited page contains the answer"] = any(
                contains(s["content"], question["evidence"]) for s in result["sources"])
    checks["unsupported numbers"] = sorted(numbers(result["answer"]) - numbers(sources + " " + question["question"])) \
        if result["found"] else []
    return checks


def scores(done: list[tuple[dict, dict]]) -> list[tuple[str, int, int, int]]:
    """(check, passed, total, pass mark in percent) from (question, checks)."""
    rows = []
    for name, mark in MARKS:
        if name.startswith("correct: "):
            group = name.removeprefix("correct: ")
            values = [c["correct"] for q, c in done if c["correct"] is not None
                      and (q["type"] == "table" if group == "tables" else q["language"] == group)]
        else:
            values = [c[name] for _, c in done if c[name] is not None]
        rows.append((name, sum(values), len(values), mark))
    return rows


def wrong(checks: dict) -> list[str]:
    reasons = [f"failed: {name}" for name, value in checks.items() if value is False]
    if checks["unsupported numbers"]:
        reasons.append(f"numbers not in the cited text: {', '.join(checks['unsupported numbers'])}")
    return reasons


def entry(q: dict, result: dict, checks: dict, seconds: float) -> list[str]:
    cited = "; ".join(f"{s['document']} p{s['page']}" for s in result["sources"]) or "none"
    expected = "not found" if q.get("answer") is None else " + ".join(q["answer"])
    lines = [f"- **{q['question']}** ({q['language']}, {q['type']}, {seconds:.1f} s)",
             f"  - expected: {expected}",
             f"  - shown: {' '.join(result['answer'].split())}",
             f"  - sources: {cited}"]
    if result["model_reply"] and result["model_reply"] != result["answer"]:
        lines.append(f"  - model said: {' '.join(result['model_reply'].split())}")
    if result.get("refused_by_check"):
        lines.append("  - refused by the second check")
    if result.get("asked_again"):
        lines.append("  - asked a second time because of the language")
    lines += [f"  - {reason}" for reason in wrong(checks)]
    return lines


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", default="eval/questions.jsonl")
    parser.add_argument("--out", default="answers.md")
    args = parser.parse_args(argv)
    load_dotenv(".env")
    settings = load_settings()
    sys.stdout.reconfigure(encoding="utf-8")
    questions = [json.loads(line) for line in Path(args.questions).read_text(encoding="utf-8").splitlines()
                 if line.strip()]
    done, entries, bad, times = [], [], [], []
    with connect(settings.database_url, autocommit=True) as conn:
        for q in (q for q in questions if q["type"] != "followup"):
            start = time.perf_counter()
            result = answer(conn, q["question"], settings)
            seconds = time.perf_counter() - start
            checks = judge(q, result)
            done.append((q, checks))
            times.append(seconds)
            lines = entry(q, result, checks, seconds)
            entries += lines
            if wrong(checks):
                bad += lines
            print(f"{len(done):3} {'ok   ' if not wrong(checks) else 'WRONG'} {seconds:5.1f}s {q['question']}",
                  flush=True)

    report = [f"Model {settings.chat_model}, {len(done)} questions, follow-ups skipped.", "",
              "| Check | Passed | Result | Pass mark | |", "|---|---|---|---|---|"]
    for name, passed, total, mark in scores(done):
        percent = 100 * passed / total if total else 0
        report.append(f"| {name} | {passed}/{total} | {percent:.0f}% | {mark}% | "
                      f"{'pass' if total and percent >= mark else 'FAIL'} |")
    report += ["", f"Seconds per question: middle {statistics.median(times):.1f}, slowest {max(times):.1f}, "
                   f"total {sum(times):.0f}.", "", "## Every wrong or doubtful answer", "", *(bad or ["none"]),
               "", "## All answers", "", *entries]
    Path(args.out).write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report[:report.index("## Every wrong or doubtful answer")]))


if __name__ == "__main__":
    main()
