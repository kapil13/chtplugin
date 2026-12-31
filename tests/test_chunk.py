from app.chunk import chunks, passages


def block(content, page=1, kind="text", heading=("Fees",)):
    return {"page": page, "kind": kind, "heading": list(heading), "content": content}


def test_same_heading_joins_across_pages():
    result = chunks([block("One.", 1), block("Two.", 2), block("Other.", 2, heading=["Hostel"])])
    assert [(c["content"], c["page"], c["page_end"], c["heading"]) for c in result] == [
        ("One. Two.", 1, 2, ["Fees"]), ("Other.", 2, 2, ["Hostel"])]


def test_long_hindi_text_is_cut_between_sentences_with_overlap():
    sentences = [f"यह वाक्य संख्या {n} है।" for n in range(20)]
    result = [c["content"] for c in chunks([block(" ".join(sentences))], size=100)]
    assert all(len(c) <= 100 and c.endswith("।") for c in result)
    assert all(any(s in c for c in result) for s in sentences)
    assert result[1].startswith(result[0].split("। ")[-1])


def test_tables_are_cut_between_rows_and_kept_apart():
    rows = "\n".join(f"Course: C{n} | Fee: {n}000" for n in range(10))
    result = chunks([block("Intro."), block(rows, kind="table"), block("After.")], size=80)
    tables = [c["content"] for c in result if c["kind"] == "table"]
    assert "\n".join(tables) == rows
    assert [c["content"] for c in result if c["kind"] == "text"] == ["Intro.", "After."]


def test_text_without_spaces_or_stops_still_fits():
    result = chunks([block("x" * 250)], size=100)
    assert [len(c["content"]) for c in result] == [100, 100, 50]


def test_passages_are_sentences_and_table_rows():
    assert passages("The fee is 5. The gate shuts at 9.\nName: A | Fee: 2") == [
        "The fee is 5.", "The gate shuts at 9.", "Name: A | Fee: 2"]
    assert passages("शुल्क पचास रुपये है। कार्यालय बंद है।") == ["शुल्क पचास रुपये है।", "कार्यालय बंद है।"]
    assert all(len(p) <= 400 for p in passages("word " * 300))
