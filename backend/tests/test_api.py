"""The HTTP API against a temporary database. Only the LLM is faked."""

from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app import documents, llm, runs
from app.api import app

SAMPLES = Path(__file__).parent.parent / "samples"
MISMATCH = (SAMPLES / "mismatch.pdf").read_bytes()
APPROVE = {"decision": "approve", "reviewer": "Asha", "reason": "Checked"}


@pytest.fixture(autouse=True)
def isolated(fresh_database, monkeypatch, tmp_path):
    monkeypatch.setattr(documents, "UPLOADS", tmp_path / "uploads")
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


def test_run_cut_off_by_a_restart_can_be_continued(isolated):
    run_id = str(uuid4())
    path = documents.save(run_id, MISMATCH)
    runs.create(run_id, "invoice.pdf", path, "Verify")  # stopped before starting

    with TestClient(app) as client:
        assert client.get(f"/runs/{run_id}").json()["status"] == "failed"
        client.post(f"/runs/{run_id}/continue")
        assert client.get(f"/runs/{run_id}").json()["status"] == "waiting_for_review"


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
