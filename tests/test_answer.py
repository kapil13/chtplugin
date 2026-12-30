from types import SimpleNamespace

import pytest

from app import answer
from tests.test_search import add, conn, vec  # noqa: F401, database with chunks

SETTINGS = SimpleNamespace(ollama_url="", embed_model="m", chat_model="c", num_ctx=4096, extract_timeout=5)


@pytest.fixture
def model(monkeypatch):
    """Stand-ins for both models. `reply` is what the chat model says."""
    state = {"reply": "", "asked": None}
    monkeypatch.setattr(answer, "embed", lambda texts, *a: [vec(1)])

    def chat(system, user, *a):
        state["asked"] = user
        return state["reply"]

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
