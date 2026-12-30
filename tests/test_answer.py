from types import SimpleNamespace

import pytest

from app import answer
from tests.test_search import add, conn, vec  # noqa: F401, database with chunks

SETTINGS = SimpleNamespace(ollama_url="", embed_model="m", chat_model="c", num_ctx=4096, extract_timeout=5)


@pytest.fixture
def model(monkeypatch):
    """Stand-ins for both models. `reply` is what the chat model says."""
    state = {"reply": "", "replies": [], "calls": [], "asked": None,
             "verdict": "YES", "checked": None}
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
    ("The fine is 5 rupees [1].", "The fine is 5 rupees [1]."),  # still English: keep the first
    ("Fine 5 rupees hai.", "The fine is 5 rupees [1]."),  # lost its source
    ("NOT_FOUND", "The fine is 5 rupees [1]."),
])
def test_asks_once_more_when_the_language_is_wrong(conn, model, second, shown):  # noqa: F811
    add(conn, "text", vec(1))
    model["replies"] = ["The fine is 5 rupees [1].", second]
    result = answer.answer(conn, "fine kitna hai?", SETTINGS)
    assert (result["answer"], result["asked_again"], len(model["calls"])) == (shown, True, 2)
    assert "You replied: The fine is 5 rupees [1]." in model["calls"][1][1]


@pytest.mark.parametrize("verdict", ["NO", "", "Maybe"])
def test_second_check_refuses_anything_but_yes(conn, model, verdict):  # noqa: F811
    add(conn, "The fine for a late book is 5 rupees.", vec(1))
    add(conn, "Uncited text.", vec(0, 1))
    model.update(reply="It is 5 rupees [1].", verdict=verdict)
    result = answer.answer(conn, "What is the fine for a lost book?", SETTINGS)
    assert (result["found"], result["refused_by_check"], result["sources"]) == (False, True, [])
    assert result["answer"] == answer.NOT_FOUND["English"]
    assert "late book" in model["checked"] and "Uncited" not in model["checked"]
    assert "It is 5 rupees" not in model["checked"]
