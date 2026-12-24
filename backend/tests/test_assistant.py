"""Search and the assistant, with real SQL. Only the LLM is faked."""

from datetime import date
from decimal import Decimal

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError

from app import llm, search
from app.assistant import ask, build_assistant
from app.database import search_invoices

pytestmark = pytest.mark.usefixtures("fresh_database")

TOPICS = ["late", "bank", "price"]


@pytest.fixture(autouse=True)
def fake_embeddings(monkeypatch):
    """Texts about the same topic get the same numbers."""

    def embed(texts):
        return [
            [float(topic in text.lower()) for topic in TOPICS] + [0.01] * 1533
            for text in texts
        ]

    monkeypatch.setattr(llm, "embed", embed)


class ScriptedModel:
    """Returns prepared replies and remembers what it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.received = []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.received.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def script(monkeypatch):
    def _script(*replies):
        model = ScriptedModel(*replies)
        monkeypatch.setattr(llm, "get_model", lambda: model)
        return model

    return _script


@pytest.fixture
def assistant():
    return build_assistant(InMemorySaver())


def call(name, call_id="1", **arguments):
    return AIMessage("", tool_calls=[{"name": name, "args": arguments, "id": call_id}])


def index(folder, **files):
    for name, text in files.items():
        (folder / f"{name}.md").write_text(text)
    search.index_folder(folder)


def test_search_finds_the_closest_passage(tmp_path):
    index(tmp_path, terms="Late payments cost 1%.", safety="Confirm bank details.")
    [passage] = search.find_passages("What if we are late?", limit=1)
    assert passage == {"source": "terms.md", "content": "Late payments cost 1%."}


def test_indexing_again_removes_deleted_documents(tmp_path):
    index(tmp_path, terms="Late payments cost 1%.", safety="Confirm bank details.")
    (tmp_path / "terms.md").unlink()
    search.index_folder(tmp_path)
    assert {p["source"] for p in search.find_passages("late")} == {"safety.md"}


def find(**filters):
    names = ["invoice_number", "vendor", "status", "dated_from", "dated_to"]
    return search_invoices(**(dict.fromkeys(names) | filters))


def test_invoice_filters_and_totals():
    assert find()["totals"][0]["invoices"] == 4
    result = find(vendor="abc", dated_from=date(2026, 12, 2))
    assert [i["invoice_number"] for i in result["invoices"]] == ["INV-103", "INV-102"]
    assert result["totals"] == [
        {"currency": "INR", "invoices": 2, "amount": Decimal("75000.00")}
    ]
    assert find(vendor="%")["invoices"] == []  # not treated as a wildcard


def test_llm_uses_a_tool_and_then_answers(assistant, script):
    model = script(call("find_invoices", invoice_number="INV-102"), AIMessage("45,000"))
    result = ask(assistant, "asha", "c1", "How much is INV-102?")
    assert result == {"answer": "45,000", "sources": ["Invoice records"]}
    assert "45000.00" in model.received[1][-1].content  # the tool's result


def test_follow_up_questions_see_the_conversation_but_other_users_do_not(
    assistant, script
):
    model = script(AIMessage("One"), AIMessage("Two"), AIMessage("Three"))
    ask(assistant, "asha", "c1", "First question")
    ask(assistant, "asha", "c1", "Second question")
    ask(assistant, "ravi", "c1", "Third question")
    seen = [[m.text for m in messages[1:]] for messages in model.received]
    assert seen[1] == ["First question", "One", "Second question"]
    assert seen[2] == ["Third question"]


def test_conversation_still_works_after_a_question_failed_halfway(
    assistant, script, monkeypatch
):
    model = script(call("search_company_documents", query="late"), AIMessage("Hello"))
    with monkeypatch.context() as patch:
        patch.setattr(search, "find_passages", lambda query: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            ask(assistant, "asha", "c1", "Broken")
    assert ask(assistant, "asha", "c1", "Again")["answer"] == "Hello"
    assert not any(getattr(m, "tool_calls", None) for m in model.received[-1])


def test_endless_tool_use_is_stopped(assistant, script):
    script(*[call("find_invoices", call_id=str(n)) for n in range(20)])
    with pytest.raises(GraphRecursionError):
        ask(assistant, "asha", "c1", "Loop")
