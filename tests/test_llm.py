import pytest

from app.embed import Failed, Unreachable
from app.llm import chat
from tests.test_embed import ollama  # noqa: F401, the stand-in server


def call(state):
    return chat("rules", "question", state["url"], "gemma", 4096, 5)


def test_sends_both_messages_and_returns_the_text(ollama):  # noqa: F811
    ollama["answer"] = {"message": {"content": " 5 rupees [1] "}}
    assert call(ollama) == "5 rupees [1]"
    asked = ollama["asked"]
    assert [m["content"] for m in asked["messages"]] == ["rules", "question"]
    assert asked["truncate"] is False and asked["options"]["num_ctx"] == 4096


@pytest.mark.parametrize("status, answer, error", [
    (404, {}, Unreachable), (400, {}, Failed), (200, {}, Failed), (200, {"message": None}, Failed),
])
def test_bad_answers(ollama, status, answer, error):  # noqa: F811
    ollama.update(status=status, answer=answer)
    with pytest.raises(error):
        call(ollama)


def test_server_not_running():
    with pytest.raises(Unreachable):
        chat("s", "q", "http://127.0.0.1:1", "gemma", 4096, 5)
