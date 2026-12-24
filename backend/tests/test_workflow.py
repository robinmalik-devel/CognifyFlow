"""Checks that a paused run really survives in PostgreSQL."""

from pathlib import Path

import psycopg
import pytest

from app import llm, workflow
from app.config import require_env

CONTRACT = str(Path(__file__).parent.parent / "samples" / "contract.txt")
APPROVE = {"decision": "approve", "reviewer": "Asha", "reason": "Checked"}


@pytest.fixture
def thread_id(monkeypatch):
    try:
        psycopg.connect(*require_env("DATABASE_URL"), connect_timeout=2).close()
    except (RuntimeError, psycopg.OperationalError) as error:
        pytest.skip(f"PostgreSQL not available: {error}")
    monkeypatch.setattr(
        llm, "classify", lambda text: llm.Classification(document_type="contract")
    )
    thread_id = f"test-{workflow.new_thread_id()}"
    yield thread_id
    with workflow.open_graph() as graph:
        graph.checkpointer.delete_thread(thread_id)


def test_paused_run_resumes_on_a_new_connection(thread_id):
    with workflow.open_graph() as graph:
        list(workflow.start(graph, thread_id, CONTRACT, "Verify this"))

    # A new graph and connection share no memory with the first, like a restart.
    with workflow.open_graph() as graph:
        with pytest.raises(workflow.WorkflowError, match="waiting for a review"):
            workflow.continue_after_failure(graph, thread_id)
        steps = list(workflow.review(graph, thread_id, APPROVE))
        assert steps[-1]["generate_report"]["approval_status"] == "approved"

        with pytest.raises(workflow.WorkflowError, match="not waiting"):
            workflow.review(graph, thread_id, APPROVE)
        with pytest.raises(workflow.WorkflowError, match="already finished"):
            workflow.continue_after_failure(graph, thread_id)


def test_unknown_run_is_reported(thread_id):
    with workflow.open_graph() as graph:
        with pytest.raises(workflow.WorkflowError, match="No run"):
            workflow.review(graph, thread_id, APPROVE)
