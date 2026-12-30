from scripts.evaluate import rank_of, table
from scripts.evaluate_answers import judge, scores, wrong


def test_rank_needs_every_evidence_string():
    rows = [{"content": "Course: BA | Seats: 45"}, {"content": "Course: BCA | Seats: 45"}]
    assert rank_of(rows, ["BCA", "Seats: 45"]) == 2
    assert rank_of(rows, ["MBA"]) is None


def test_table_counts_hits_and_keeps_unrewritten_followups_out_of_the_total():
    lines = table([("combined", "english", 1), ("combined", "english", 4),
                   ("combined", "followup as asked", None)])
    assert "| combined | english | 2 | 1 | 1 | 2 |" in lines
    assert "| combined | all | 2 | 1 | 1 | 2 |" in lines


def result(answer, found=True, content="Fine is 5 rupees, card 150 rupees."):
    sources = [{"content": content}] if found else []
    return {"answer": answer, "found": found, "sources": sources}


FINE = {"question": "What is the fine?", "language": "English", "type": "english",
        "answer": ["5|five"], "evidence": ["5 rupees"]}


def test_judge_answerable():
    checks = judge(FINE, result("The fine is 5 rupees [1]."))
    assert checks["correct"] and checks["cited page contains the answer"] and not wrong(checks)
    assert judge(FINE, result("The fine is 150 rupees [5]."))["correct"] is False  # not "5" in 150 or [5]
    not_copied = {**result("Main amount copy nahi kar saka. page 5"), "copy_failed": True}
    assert judge(FINE, not_copied)["correct"] is False
    assert judge(FINE, not_copied)["amounts and dates copied as written"] is False
    assert judge(FINE, result("Fine 5 rupees hai [1]."))["replies in the question's language"] is False


def test_judge_trick_question_must_be_not_found():
    trick = {"question": "Fine for a lost book?", "language": "English", "type": "trick"}
    assert judge(trick, result("It is 150 rupees [1]."))["says not found"] is False
    checks = judge(trick, result("I could not find this in the documents.", found=False))
    assert checks["says not found"] and not wrong(checks)
    assert ("says not found", 1, 1, 100) in scores([(trick, checks)])


def test_judge_accepts_digits_and_ignores_copied_words_for_language():
    fee = {"question": "Fees?", "language": "Hinglish", "type": "number",
           "answer": ["बत्तीस हजार|32000"], "evidence": ["बत्तीस हजार"]}
    for shown in ("Fees 32,000 rupaye hai [1].", "Fees बत्तीस हजार rupaye hai [1]."):
        checks = judge(fee, result(shown, content="फीस बत्तीस हजार रुपये"))
        assert checks["correct"] and checks["replies in the question's language"]
    assert judge(fee, result("Fees 72,000 hai [1].", content="बत्तीस हजार"))["correct"] is False
