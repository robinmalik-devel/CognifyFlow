"""Whole runs against a temporary PostgreSQL database. Only the LLM is faked."""

from pathlib import Path

import psycopg
import pytest

from app import audit, llm, workflow
from app.database import connect, find_invoice

SAMPLES = Path(__file__).parent.parent / "samples"
APPROVE = {"decision": "approve", "reviewer": "Asha", "reason": "Checked"}
REJECT = {"decision": "reject", "reviewer": "Asha"}


@pytest.fixture(autouse=True)
def fake_llm(fresh_database, monkeypatch):
    monkeypatch.setattr(
        llm, "classify", lambda text: llm.Classification(document_type="invoice")
    )
    monkeypatch.setattr(
        llm,
        "extract_invoice",
        lambda text, errors: llm.InvoiceExtraction(
            invoice_number="INV-102",
            vendor="ABC Technologies",
            amount_text="₹50,000.00",
            currency="INR",
            invoice_date="2026-12-05",
        ),
    )


def start(graph) -> str:
    """INV-102 has the wrong amount, so the run pauses for review."""
    thread_id = workflow.new_thread_id()
    list(workflow.start(graph, thread_id, str(SAMPLES / "mismatch.txt"), "Verify"))
    return thread_id


def test_paused_run_resumes_on_a_new_connection():
    with workflow.open_graph() as graph:
        thread_id = start(graph)

    # A new graph and connection share no memory with the first, like a restart.
    with workflow.open_graph() as graph:
        with pytest.raises(workflow.WorkflowError, match="waiting for a review"):
            workflow.continue_after_failure(graph, thread_id)
        steps = list(workflow.review(graph, thread_id, APPROVE))
        assert steps[-1]["generate_report"]["approval_status"] == "approved"
        assert find_invoice("INV-102", "ABC Technologies")["status"] == "approved"

        with pytest.raises(workflow.WorkflowError, match="not waiting"):
            workflow.review(graph, thread_id, APPROVE)
        with pytest.raises(workflow.WorkflowError, match="already finished"):
            workflow.continue_after_failure(graph, thread_id)


def test_two_paused_runs_cannot_both_approve_the_same_invoice():
    with workflow.open_graph() as graph:
        first, second = start(graph), start(graph)
        list(workflow.review(graph, first, APPROVE))

        steps = list(workflow.review(graph, second, APPROVE))
        request = steps[-1]["__interrupt__"][0].value
        assert request["can_approve"] is False
        assert "not_pending" in [d["reason"] for d in request["discrepancies"]]

        steps = list(workflow.review(graph, second, REJECT))
        assert steps[-1]["generate_report"]["approval_status"] == "rejected"


def test_unknown_run_is_reported():
    with workflow.open_graph() as graph:
        with pytest.raises(workflow.WorkflowError, match="No run"):
            workflow.review(graph, "missing", APPROVE)


def test_audit_log_tells_the_whole_story_without_free_text():
    with workflow.open_graph() as graph:
        thread_id = start(graph)
        list(workflow.review(graph, thread_id, APPROVE))

    entries = audit.history(thread_id)
    assert [(e["node_name"], e["status"]) for e in entries] == [
        ("classify", "success"),
        ("extract", "success"),
        ("search_database", "success"),
        ("validate", "success"),
        ("human_review", "paused"),
        ("human_review", "success"),
        ("record_approval", "success"),
        ("generate_report", "success"),
    ]
    assert len({e["execution_id"] for e in entries}) == 2  # start, then review
    assert entries[5]["output_data"]["review"] == APPROVE | {"reviewer_id": None}
    assert all("user_request" not in e["input_data"] for e in entries)


def test_failure_is_logged_with_its_reason(monkeypatch):
    def fail(text):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(llm, "classify", fail)
    thread_id = workflow.new_thread_id()
    with workflow.open_graph() as graph, pytest.raises(RuntimeError):
        path = str(SAMPLES / "mismatch.txt")
        list(workflow.start(graph, thread_id, path, "Verify"))
    [entry] = audit.history(thread_id)
    assert entry["status"] == "failed"
    assert entry["error_message"] == "RuntimeError: model unavailable"


@pytest.mark.parametrize(
    "sql", ["UPDATE audit_log SET status = 'failed'", "DELETE FROM audit_log"]
)
def test_audit_log_cannot_be_rewritten(sql):
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        with connect() as connection:
            connection.execute(sql)
