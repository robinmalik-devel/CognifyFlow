"""Start, review and continue workflow runs.

The command line uses this now; the API will use the same functions in step 6.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command

from app.config import require_env
from app.graph import build_graph


class WorkflowError(Exception):
    """The requested action does not fit the run's current state."""


@contextmanager
def open_graph():
    """The graph, saving its state to PostgreSQL after every step."""
    [url] = require_env("DATABASE_URL")
    with PostgresSaver.from_conn_string(url) as checkpointer:
        checkpointer.setup()  # creates its tables; does nothing if they exist
        yield build_graph(checkpointer)


def new_thread_id() -> str:
    """One thread per run. Reusing an ID would mix old state into a new run."""
    return str(uuid4())


def start(graph, thread_id: str, document_path: str, user_request: str) -> Iterator:
    inputs = {"document_path": document_path, "user_request": user_request}
    return _stream(graph, thread_id, inputs)


def review(graph, thread_id: str, decision: dict) -> Iterator:
    """Resume a run that is waiting for a person."""
    if not _get_state(graph, thread_id).interrupts:
        raise WorkflowError("This run is not waiting for a review.")
    return _stream(graph, thread_id, Command(resume=decision))


def continue_after_failure(graph, thread_id: str) -> Iterator:
    """Run again from the step that failed. Finished steps are not repeated."""
    state = _get_state(graph, thread_id)
    if state.interrupts:
        raise WorkflowError("This run is waiting for a review; it did not fail.")
    if not state.next:
        raise WorkflowError("This run has already finished.")
    return _stream(graph, thread_id, None)


def _get_state(graph, thread_id: str):
    state = graph.get_state(_config(thread_id))
    if state.created_at is None:
        raise WorkflowError(f"No run with ID {thread_id}.")
    return state


def _stream(graph, thread_id: str, graph_input) -> Iterator:
    return graph.stream(
        graph_input,
        _config(thread_id),
        stream_mode="updates",
        durability="sync",  # save each step before starting the next one
    )


def _config(thread_id: str) -> dict:
    # execution_id is ours, for the audit log. LangGraph only needs thread_id.
    ids = {"thread_id": thread_id, "execution_id": str(uuid4())}
    return {"configurable": ids}
