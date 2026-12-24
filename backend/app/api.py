"""HTTP API.

    uvicorn app.api:app --reload      then open http://localhost:8000/docs

Routes are plain "def", not "async def", because our database and graph calls
block. FastAPI runs plain functions in threads, so one slow call does not
freeze the others.
"""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from pydantic import BaseModel, Field

from app import audit, documents, runs, workflow
from app.assistant import ask, build_assistant
from app.auth import User, get_reviewer, get_user
from app.review import ReviewAnswer, ReviewDecision
from app.state import Discrepancy

logger = logging.getLogger(__name__)

RunStatus = Literal["processing", "waiting_for_review", "approved", "rejected", "failed"]


class RunSummary(BaseModel):
    id: UUID
    file_name: str
    status: RunStatus
    created_at: datetime
    updated_at: datetime


class ReviewRequest(BaseModel):
    document_type: str
    extracted_data: dict[str, str | None]
    discrepancies: list[Discrepancy]
    can_approve: bool


class RunDetail(RunSummary):
    user_request: str
    review_request: ReviewRequest | None  # only while waiting for a review
    final_report: str | None  # only once finished


class AuditEntry(BaseModel):
    execution_id: UUID
    node_name: str
    status: str
    input_data: dict
    output_data: dict | None
    started_at: datetime
    completed_at: datetime


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    conversation_id: UUID | None = None  # leave out to start a new conversation


class Answer(BaseModel):
    conversation_id: UUID
    answer: str
    sources: list[str]  # what was looked at, not proof that the answer is right


@asynccontextmanager
async def lifespan(app: FastAPI):
    with workflow.open_graph() as graph:
        app.state.graph = graph
        app.state.assistant = build_assistant(graph.checkpointer)
        stopping = threading.Event()
        watcher = threading.Thread(target=watch_for_crashes, args=(graph, stopping))
        watcher.start()
        try:
            yield
        finally:
            stopping.set()
            watcher.join()


def watch_for_crashes(graph, stopping: threading.Event) -> None:
    """Every server does this, so any of them can rescue a crashed one's runs."""
    while True:
        try:
            recover_crashed_runs(graph)
        except Exception:
            logger.exception("Could not check for crashed runs; will try again")
        if stopping.wait(timeout=30):
            return


def recover_crashed_runs(graph) -> None:
    for run in runs.find_quiet():
        run_id = str(run["id"])
        with runs.lock(run_id) as locked:
            # If the lock is free, no server is executing this run any more.
            if locked:
                runs.set_status(run_id, workflow.get_status(graph, run_id))


# Sign-in is required here, for every route, so a new route cannot forget it.
app = FastAPI(
    title="Document Intelligence",
    lifespan=lifespan,
    dependencies=[Depends(get_user)],
)


def get_graph(request: Request):
    return request.app.state.graph


def get_run(run_id: UUID) -> dict:
    run = runs.get(str(run_id))
    if run is None:
        raise HTTPException(404, "Run not found.")
    return run


Graph = Annotated[object, Depends(get_graph)]
Run = Annotated[dict, Depends(get_run)]


@app.post("/runs", status_code=202)
def upload_document(
    file: UploadFile,
    graph: Graph,
    background: BackgroundTasks,
    user_request: Annotated[str, Form(min_length=1, max_length=1000)] = (
        "Verify this invoice and tell me whether to approve it."
    ),
) -> RunSummary:
    """Accept a document and process it in the background."""
    content = file.file.read(documents.MAX_BYTES + 1)
    if len(content) > documents.MAX_BYTES:
        raise HTTPException(413, "Files can be at most 10 MB.")
    run_id = workflow.new_thread_id()
    try:
        path = documents.save(run_id, content)
    except documents.DocumentError as error:
        raise HTTPException(422, str(error)) from error

    runs.create(run_id, file.filename or "document", path, user_request)
    background.add_task(
        execute, graph, run_id, workflow.start, path, user_request
    )
    return runs.get(run_id)


@app.get("/runs")
def list_runs(
    status: RunStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[RunSummary]:
    return runs.find(status, limit)


@app.get("/runs/{run_id}")
def read_run(run: Run, graph: Graph) -> RunDetail:
    return describe(graph, run)


@app.get("/runs/{run_id}/document")
def read_document(run: Run) -> Response:
    """The original file, for the reviewer to look at."""
    try:
        content = documents.read(run["document_path"])
    except documents.DocumentError as error:
        raise HTTPException(404, str(error)) from error
    return Response(
        content,
        media_type="application/pdf" if documents.is_pdf(content) else "text/plain",
        # Uploads are untrusted: never let the browser guess that one is HTML.
        headers={"X-Content-Type-Options": "nosniff"},
    )


@app.post("/runs/{run_id}/review")
def review_run(
    run: Run,
    answer: ReviewAnswer,
    graph: Graph,
    reviewer: Annotated[User, Depends(get_reviewer)],
) -> RunDetail:
    """Submit a decision. Only quick database steps remain, so we wait for them."""
    decision = ReviewDecision(
        **answer.model_dump(), reviewer=reviewer.name, reviewer_id=reviewer.id
    )
    run_id = str(run["id"])
    if not runs.claim(run_id, "waiting_for_review"):
        raise HTTPException(409, "This run is not waiting for a review.")
    execute(graph, run_id, workflow.review, decision.model_dump())

    request = workflow.get_review_request(graph, run_id)
    if request and request["error"]:
        raise HTTPException(409, request["error"])
    return describe(graph, runs.get(run_id))


@app.post("/runs/{run_id}/continue", status_code=202)
def continue_run(run: Run, graph: Graph, background: BackgroundTasks) -> RunSummary:
    """Try a failed run again from the step that failed."""
    run_id = str(run["id"])
    if not runs.claim(run_id, "failed"):
        raise HTTPException(409, "Only failed runs can be continued.")
    if workflow.has_started(graph, run_id):
        background.add_task(execute, graph, run_id, workflow.continue_after_failure)
    else:
        path, user_request = run["document_path"], run["user_request"]
        background.add_task(execute, graph, run_id, workflow.start, path, user_request)
    return runs.get(run_id)


@app.delete("/runs/{run_id}", status_code=204)
def delete_run(
    run: Run, graph: Graph, reviewer: Annotated[User, Depends(get_reviewer)]
) -> None:
    """Remove a run and its document. An approval it gave is not undone."""
    run_id = str(run["id"])
    # Claiming it stops anyone from reviewing or continuing it meanwhile.
    if run["status"] == "processing" or not runs.claim(run_id, run["status"]):
        raise HTTPException(409, "This run is being processed. Try again shortly.")
    try:
        # The list entry goes last. If a step fails, the run is still listed and
        # can be deleted again, instead of leaving a file nobody knows about.
        documents.delete(run["document_path"])
        workflow.delete(graph, run_id)
        runs.delete(run, reviewer.id, reviewer.name)
    except Exception as error:
        logger.exception("Could not delete run %s", run_id)
        runs.set_status(run_id, run["status"])
        raise HTTPException(500, "Could not delete this. Please try again.") from error


@app.get("/runs/{run_id}/history")
def read_history(run: Run) -> list[AuditEntry]:
    return audit.history(str(run["id"]))


@app.post("/questions")
def ask_question(
    question: Question, request: Request, user: Annotated[User, Depends(get_user)]
) -> Answer:
    conversation_id = question.conversation_id or uuid4()
    assistant = request.app.state.assistant
    try:
        result = ask(assistant, user.id, str(conversation_id), question.question)
    except Exception as error:
        logger.exception("Question failed")
        raise HTTPException(
            502, "The question could not be answered. Please try again."
        ) from error
    return Answer(conversation_id=conversation_id, **result)


def execute(graph, run_id: str, action: Callable[..., Iterator], *args) -> None:
    """Run the graph until it pauses, finishes or fails, then save the status."""
    with runs.lock(run_id) as locked:
        run = runs.get(run_id)
        # Another server may have taken over if this one was slow to start.
        if not locked or run is None or run["status"] != "processing":
            return
        try:
            for _ in action(graph, run_id, *args):
                pass
        except Exception:
            # Details go to the server log and audit log, not to API users.
            logger.exception("Run %s failed", run_id)
        runs.set_status(run_id, workflow.get_status(graph, run_id))


def describe(graph, run: dict) -> dict:
    run_id = str(run["id"])
    waiting = run["status"] == "waiting_for_review"
    finished = run["status"] in ("approved", "rejected")
    return run | {
        "review_request": workflow.get_review_request(graph, run_id) if waiting else None,
        "final_report": workflow.get_report(graph, run_id) if finished else None,
    }
