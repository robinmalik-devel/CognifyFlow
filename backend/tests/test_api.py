"""The HTTP API against a temporary database. Only the LLM is faked."""

from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app import api, audit, documents, llm, runs, workflow
from app.api import app
from app.auth import REVIEWER_ROLE, User, get_user
from app.database import connect

SAMPLES = Path(__file__).parent.parent / "samples"
MISMATCH = (SAMPLES / "mismatch.pdf").read_bytes()
APPROVE = {"decision": "approve", "reason": "Checked"}
ASHA = User(id="asha-id", name="Asha", roles=[REVIEWER_ROLE])


def sign_in(monkeypatch, user):
    """Skip token checking, which test_auth.py covers."""
    monkeypatch.setitem(app.dependency_overrides, get_user, lambda: user)


@pytest.fixture(autouse=True)
def isolated(fresh_database, monkeypatch, tmp_path):
    sign_in(monkeypatch, ASHA)
    monkeypatch.setattr(documents, "UPLOADS", tmp_path / "uploads")
    monkeypatch.setattr(documents, "_container", lambda: None)
    # Tests call recover_crashed_runs themselves, at a moment they choose.
    monkeypatch.setattr(api, "watch_for_crashes", lambda graph, stopping: None)
    monkeypatch.setattr(
        llm, "classify", lambda text: llm.Classification(document_type="invoice")
    )
    monkeypatch.setattr(
        llm,
        "extract_invoice",
        lambda text, errors: llm.InvoiceExtraction(
            invoice_number="INV-102",
            vendor="ABC Technologies",
            amount_text="Rs. 50,000.00",
            currency="INR",
            invoice_date="2026-12-05",
        ),
    )


@pytest.fixture
def client(isolated):
    with TestClient(app) as client:
        yield client


def upload(client, content=MISMATCH, name="invoice.pdf"):
    return client.post("/runs", files={"file": (name, content)})


def test_upload_review_and_report(client):
    response = upload(client)
    assert response.status_code == 202
    assert response.json()["status"] == "processing"
    url = f"/runs/{response.json()['id']}"

    # TestClient finishes background work before returning.
    run = client.get(url).json()
    assert run["status"] == "waiting_for_review"
    assert [d["field"] for d in run["review_request"]["discrepancies"]] == ["amount"]
    waiting = client.get("/runs", params={"status": "waiting_for_review"}).json()
    assert [item["id"] for item in waiting] == [run["id"]]

    no_reason = client.post(f"{url}/review", json=APPROVE | {"reason": None})
    assert no_reason.status_code == 422
    assert "a reason is required" in no_reason.text

    run = client.post(f"{url}/review", json=APPROVE).json()
    assert run["status"] == "approved"
    assert "Reviewed by Asha" in run["final_report"]
    assert client.post(f"{url}/review", json=APPROVE).status_code == 409

    history = client.get(f"{url}/history").json()
    assert history[-1]["node_name"] == "generate_report"
    [review] = [
        entry["output_data"]["review"]
        for entry in history
        if entry["node_name"] == "human_review" and entry["status"] == "success"
    ]
    assert review["reviewer_id"] == "asha-id"


def test_only_reviewers_can_review(client, monkeypatch):
    url = f"/runs/{upload(client).json()['id']}"
    sign_in(monkeypatch, User(id="ravi-id", name="Ravi", roles=[]))
    assert client.get(url).status_code == 200
    assert client.post(f"{url}/review", json=APPROVE).status_code == 403
    assert client.get(url).json()["status"] == "waiting_for_review"


def test_delete_removes_the_run_but_keeps_the_audit_log(client):
    run_id = upload(client).json()["id"]
    before = len(audit.history(run_id))
    assert client.delete(f"/runs/{run_id}").status_code == 204

    assert client.get("/runs").json() == []
    assert list(documents.UPLOADS.iterdir()) == []
    assert not workflow.has_started(client.app.state.graph, run_id)
    history = audit.history(run_id)
    assert len(history) == before + 1
    assert history[-1]["node_name"] == "delete_run"
    assert history[-1]["output_data"] == {
        "deleted_by": "Asha",
        "deleted_by_id": "asha-id",
    }
    assert client.delete(f"/runs/{run_id}").status_code == 404


def test_only_reviewers_can_delete(client, monkeypatch):
    run_id = upload(client).json()["id"]
    sign_in(monkeypatch, User(id="ravi-id", name="Ravi", roles=[]))
    assert client.delete(f"/runs/{run_id}").status_code == 403
    assert client.get(f"/runs/{run_id}").status_code == 200


def test_run_cannot_be_deleted_while_processing(client):
    run_id = upload(client).json()["id"]
    runs.set_status(run_id, "processing")
    assert client.delete(f"/runs/{run_id}").status_code == 409
    assert len(list(documents.UPLOADS.iterdir())) == 1


def test_failed_delete_can_be_repeated(client, monkeypatch):
    url = f"/runs/{upload(client).json()['id']}"

    def fail(*args):
        raise OSError("disk problem")

    with monkeypatch.context() as patch:
        patch.setattr(runs, "delete", fail)
        assert client.delete(url).status_code == 500
    assert client.get(url).json()["status"] == "waiting_for_review"
    assert client.delete(url).status_code == 204


def test_reviewer_cannot_pretend_to_be_someone_else(client):
    url = f"/runs/{upload(client).json()['id']}"
    response = client.post(f"{url}/review", json=APPROVE | {"reviewer": "The CEO"})
    assert response.status_code == 422


def test_refused_approval_leaves_the_run_waiting(client):
    first, second = (upload(client).json()["id"] for _ in range(2))
    client.post(f"/runs/{first}/review", json=APPROVE)

    # The first attempt finds the record changed; it returns the new findings.
    run = client.post(f"/runs/{second}/review", json=APPROVE).json()
    assert run["status"] == "waiting_for_review"
    assert run["review_request"]["can_approve"] is False

    response = client.post(f"/runs/{second}/review", json=APPROVE)
    assert response.status_code == 409
    assert "Cannot approve" in response.json()["detail"]
    assert client.get(f"/runs/{second}").json()["status"] == "waiting_for_review"


def test_failed_run_can_be_continued_without_leaking_details(client, monkeypatch):
    def fail(text):
        raise RuntimeError("secret internal detail")

    with monkeypatch.context() as patch:
        patch.setattr(llm, "classify", fail)
        url = f"/runs/{upload(client).json()['id']}"
    assert client.get(url).json()["status"] == "failed"
    assert "secret" not in client.get(url).text + client.get(f"{url}/history").text

    assert client.post(f"{url}/continue").status_code == 202
    assert client.get(url).json()["status"] == "waiting_for_review"
    assert client.post(f"{url}/continue").status_code == 409


def unfinished_run(minutes_quiet: int) -> str:
    """A run some server accepted, but has not started."""
    run_id = str(uuid4())
    path = documents.save(run_id, MISMATCH)
    runs.create(run_id, "invoice.pdf", path, "Verify")
    with connect() as connection:
        connection.execute(
            "UPDATE runs SET updated_at = now() - make_interval(mins => %s)"
            " WHERE id = %s",
            (minutes_quiet, run_id),
        )
    return run_id


def test_run_from_a_crashed_server_can_be_continued(isolated):
    run_id = unfinished_run(minutes_quiet=2)
    with TestClient(app) as client:
        api.recover_crashed_runs(client.app.state.graph)
        assert client.get(f"/runs/{run_id}").json()["status"] == "failed"
        client.post(f"/runs/{run_id}/continue")
        assert client.get(f"/runs/{run_id}").json()["status"] == "waiting_for_review"


def test_runs_other_servers_are_working_on_are_left_alone(client):
    graph = client.app.state.graph
    just_accepted, executing = unfinished_run(0), unfinished_run(minutes_quiet=2)
    with runs.lock(executing) as locked:
        assert locked
        api.recover_crashed_runs(graph)
        assert runs.get(executing)["status"] == "processing"
        # A second server cannot execute it at the same time either.
        api.execute(graph, executing, lambda *args: pytest.fail("executed twice"))
    assert runs.get(just_accepted)["status"] == "processing"


def pdf_without_text() -> bytes:
    writer, output = PdfWriter(), BytesIO()
    writer.add_blank_page(width=200, height=200)
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize(
    ("content", "status", "message"),
    [
        (pdf_without_text(), 422, "Scanned documents are not supported"),
        (b"%PDF-1.7 broken", 422, "damaged"),
        (b"\x89PNG\r\n\x1a\n\x00\xff", 422, "Only PDF and plain text"),
        (b"", 422, "No text found"),
        (b"a" * (documents.MAX_BYTES + 1), 413, "10 MB"),
    ],
)
def test_unusable_uploads_are_refused_immediately(client, content, status, message):
    response = upload(client, content)
    assert response.status_code == status
    assert message in response.json()["detail"]
    assert client.get("/runs").json() == []


def test_uploaded_file_name_never_becomes_a_path(client):
    upload(client, name="../../evil.pdf")
    [stored] = documents.UPLOADS.iterdir()
    assert "evil" not in stored.name


def test_original_document_is_served_but_never_as_html(client):
    pdf = client.get(f"/runs/{upload(client).json()['id']}/document")
    assert pdf.content == MISMATCH
    assert pdf.headers["content-type"] == "application/pdf"

    html = upload(client, b"<script>alert(1)</script>", "page.html").json()
    response = client.get(f"/runs/{html['id']}/document")
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["x-content-type-options"] == "nosniff"


def test_unknown_run_is_404(client):
    assert client.get(f"/runs/{uuid4()}").status_code == 404


def test_question_uses_the_signed_in_user_and_hides_failures(client, monkeypatch):
    def fake_ask(assistant, user_id, conversation_id, question):
        if question == "fail":
            raise RuntimeError("secret internal detail")
        return {"answer": f"{user_id} asked {question}", "sources": []}

    monkeypatch.setattr(api, "ask", fake_ask)
    answer = client.post("/questions", json={"question": "why"}).json()
    assert answer["answer"] == "asha-id asked why"
    follow_up = {"question": "and", "conversation_id": answer["conversation_id"]}
    reply = client.post("/questions", json=follow_up).json()
    assert reply["conversation_id"] == answer["conversation_id"]

    failed = client.post("/questions", json={"question": "fail"})
    assert failed.status_code == 502
    assert "secret" not in failed.text
