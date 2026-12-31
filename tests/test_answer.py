from types import SimpleNamespace

import pytest

from app import answer
from tests.test_search import add, add_passages, conn, vec  # noqa: F401, database with chunks

SETTINGS = SimpleNamespace(ollama_url="", embed_model="m", chat_model="c", num_ctx=4096, extract_timeout=5)


@pytest.fixture
def model(monkeypatch):
    """Stand-ins for both models. `reply` is what the chat model says."""
    state = {"reply": "", "replies": [], "calls": [], "asked": None,
             "verdict": "ASKED: a\nSTATED: a\nVERDICT: YES", "checked": None}
    monkeypatch.setattr(answer, "embed", lambda texts, *a: [vec(1)])

    def chat(system, user, *a):
        if system == answer.RULES:
            state["asked"] = user
        if system == answer.CHECK_RULES:
            state["checked"] = user
            return state["verdict"]
        state["calls"].append((system, user))
        return state["replies"].pop(0) if state["replies"] else state["reply"]

    monkeypatch.setattr(answer, "chat", chat)
    return state


def test_sources_come_from_the_database(conn, model):  # noqa: F811
    add(conn, "The fine is 5 rupees.", vec(1), heading=["Library"])
    model["reply"] = "Fine 5 rupees hai [1][9]."
    result = answer.answer(conn, "fine kitna hai?", SETTINGS)
    assert result["found"] and result["answer"] == "Fine 5 rupees hai [1][9]."
    assert [(s["number"], s["document"], s["page"], s["page_end"]) for s in result["sources"]] == [
        (1, "0.pdf", 2, 3)]
    assert "[1] Library\nThe fine is 5 rupees." in model["asked"] and "Hinglish" in model["asked"]


@pytest.mark.parametrize("reply", ["NOT_FOUND", "NOT_FOUND [1]", "It is 500 rupees.", "See [7].", ""])
def test_no_answer_without_a_real_source(conn, model, reply):  # noqa: F811
    add(conn, "text", vec(1))
    model["reply"] = reply
    result = answer.answer(conn, "शुल्क कितना है?", SETTINGS)
    assert (result["found"], result["sources"]) == (False, [])
    assert result["answer"] == answer.NOT_FOUND["Hindi"]


def test_no_ready_documents_does_not_ask_the_model(conn, model):  # noqa: F811
    add(conn, "text", vec(1), status="failed")
    result = answer.answer(conn, "What is the fee?", SETTINGS)
    assert result["answer"] == answer.NOT_FOUND["English"] and model["asked"] is None


def test_citation_forms():
    assert answer.cited("a [1, 2] b [ 3 ] c [0] d [12]", 3) == [1, 2, 3]


def test_uses_meaning_search_only(conn, model):  # noqa: F811
    for n in range(5):
        add(conn, f"close {n}", vec(1))
    add(conn, "badminton", vec(0, 1))  # only a keyword search would pick this one
    model["reply"] = "NOT_FOUND"
    answer.answer(conn, "badminton", SETTINGS)
    assert "badminton\n" not in model["asked"].split("Question:")[0]


@pytest.mark.parametrize("second, shown", [
    ("Fine 5 rupees hai [1].", "Fine 5 rupees hai [1]."),
    ("Fine paanch rupaye hai [1].", "Fine 5 rupaye hai [1]."),
    ("Fine 50 rupees hai [1].", "The fine is 5 rupees [1]."),  # a changed number: keep the first
    ("Fine lagta hai [1].", "The fine is 5 rupees [1]."),  # a lost number
    ("The fine is 5 rupees [1].", "The fine is 5 rupees [1]."),  # still English: keep the first
    ("Fine 5 rupees hai.", "The fine is 5 rupees [1]."),  # lost its source
    ("NOT_FOUND", "The fine is 5 rupees [1]."),
])
def test_asks_once_more_when_the_language_is_wrong(conn, model, second, shown):  # noqa: F811
    add(conn, "The fine is 5 rupees.", vec(1))
    model["replies"] = ["The fine is 5 rupees [1].", second]
    result = answer.answer(conn, "fine kitna hai?", SETTINGS)
    assert (result["answer"], result["asked_again"], len(model["calls"])) == (shown, True, 2)
    system, user = model["calls"][1]
    assert system == answer.REWRITE_RULES and "Reply: The fine is 5 rupees [1]." in user


@pytest.mark.parametrize("verdict", ["VERDICT: NO", "", "Maybe", "YES", "ASKED: yes\nVERDICT: NO"])
def test_second_check_refuses_anything_but_yes(conn, model, verdict):  # noqa: F811
    add(conn, "The fine for a late book is 5 rupees.", vec(1))
    add(conn, "Uncited text.", vec(0, 1))
    model.update(reply="It is 5 rupees [1].", verdict=verdict)
    result = answer.answer(conn, "What is the fine for a lost book?", SETTINGS)
    assert (result["found"], result["refused_by_check"], result["sources"]) == (False, True, [])
    assert result["answer"] == answer.NOT_FOUND["English"]
    assert "late book" in model["checked"] and "Uncited" not in model["checked"]
    assert "It is 5 rupees" not in model["checked"]


FEE = "वार्षिक फीस बत्तीस हजार रुपये है।"


def test_copied_words_are_shown_as_digits(conn, model):  # noqa: F811
    add(conn, FEE, vec(1))
    model["reply"] = "Hostel ki fees बत्तीस हजार rupaye hai [1]."
    result = answer.answer(conn, "fees kitni hai?", SETTINGS)
    assert result["answer"] == "Hostel ki fees 32,000 rupaye hai [1]."
    assert (result["asked_again"], result["recopied"], len(model["calls"])) == (False, False, 1)
    assert "Copy amounts" in answer.RULES


def test_a_number_not_copied_is_asked_again(conn, model):  # noqa: F811
    add(conn, FEE, vec(1))
    model["replies"] = ["Fees battar hazaar hai [1].", "Fees बत्तीस हजार hai [1]."]
    result = answer.answer(conn, "fees kitni hai?", SETTINGS)
    assert (result["answer"], result["recopied"], result["copy_failed"]) == ("Fees 32,000 hai [1].", True, False)
    assert "number or date: hazaar." in model["calls"][1][1]


@pytest.mark.parametrize("second", ["Fees 72,000 hai [1].", "NOT_FOUND", "Fees बत्तीस हजार hai."])
def test_no_number_is_shown_when_it_cannot_be_copied(conn, model, second):  # noqa: F811
    add(conn, FEE, vec(1))
    model["replies"] = ["Fees battar hazaar hai [1].", second]
    result = answer.answer(conn, "fees kitni hai?", SETTINGS)
    assert result["copy_failed"] and result["found"]
    assert result["answer"] == f"{answer.COPY_FAILED['Hinglish']} 0.pdf, pages 2-3"


def test_a_fact_in_a_far_chunk_is_found_by_its_sentence(conn, model):  # noqa: F811
    for n in range(5):
        add(conn, f"close {n}", vec(1))
    far = add(conn, "Many facts. The deposit is 500 rupees.", vec(0, 1))
    add_passages(conn, far, ("The deposit is 500 rupees.", vec(1)))
    model["reply"] = "The deposit is 500 rupees [6]."
    result = answer.answer(conn, "What is the deposit?", SETTINGS)
    assert result["found"] and result["sources"][0]["content"] == "The deposit is 500 rupees."


@pytest.mark.parametrize("question, replies, found, calls", [
    # not found as typed: tried again in Hindi script, answer still asked for in Hinglish
    ("bhawan ka kiraya kitna hai?", ["NOT_FOUND", "भवन का किराया कितना है?", "Kiraya 500 rupaye hai [1]."], True, 3),
    ("bhawan ka kiraya kitna hai?", ["NOT_FOUND", "भवन का किराया कितना है?", "NOT_FOUND"], False, 3),
    ("bhawan ka kiraya kitna hai?", ["NOT_FOUND", "sorry"], False, 2),  # not Hindi script: give up
    ("What is the rent?", ["NOT_FOUND"], False, 1),  # English is not retried
])
def test_typed_hindi_gets_a_second_try_in_hindi_script(conn, model, question, replies, found, calls):  # noqa: F811
    add(conn, "भवन का किराया 500 रुपये है।", vec(1))
    model["replies"] = replies
    result = answer.answer(conn, question, SETTINGS)
    assert (result["found"], len(model["calls"])) == (found, calls)
    if calls == 3:
        assert "Question: भवन का किराया कितना है?" in model["calls"][2][1] and "Hinglish" in model["calls"][2][1]
