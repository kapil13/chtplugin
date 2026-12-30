from scripts.evaluate import rank_of, table


def test_rank_needs_every_evidence_string():
    rows = [{"content": "Course: BA | Seats: 45"}, {"content": "Course: BCA | Seats: 45"}]
    assert rank_of(rows, ["BCA", "Seats: 45"]) == 2
    assert rank_of(rows, ["MBA"]) is None


def test_table_counts_hits_and_keeps_unrewritten_followups_out_of_the_total():
    lines = table([("combined", "english", 1), ("combined", "english", 4),
                   ("combined", "followup as asked", None)])
    assert "| combined | english | 2 | 1 | 1 | 2 |" in lines
    assert "| combined | all | 2 | 1 | 1 | 2 |" in lines
