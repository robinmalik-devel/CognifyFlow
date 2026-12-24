"""Tests of our own logic. The LLM and database are faked, so they are fast,
free and exact. The real SQL is tested in test_database.py."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from app import database, llm
from app.graph import build_graph
from app.nodes import _parse_amount

SAMPLES = Path(__file__).parent.parent / "samples"

MATCH = {
    "invoice_number": "INV-101",
    "vendor": "ABC Technologies",
    "amount_text": "₹50,000.00",
    "currency": "INR",
    "invoice_date": "2026-12-01",
}

RECORD = {
    "invoice_number": "INV-101",
    "vendor": "ABC Technologies",
    "amount": Decimal("50000.00"),
    "currency": "INR",
    "invoice_date": date(2026, 12, 1),
    "status": "pending",
}


@pytest.fixture
def run(monkeypatch):
    """Run the graph with scripted LLM answers, one per extraction attempt."""

    def _run(sample, *answers, document_type="invoice", record=RECORD):
        remaining = [llm.InvoiceExtraction(**answer) for answer in answers]
        feedback = []

        def fake_extract(text, previous_errors):
            feedback.append(previous_errors)
            return remaining.pop(0)

        monkeypatch.setattr(
            llm, "classify", lambda text: llm.Classification(document_type=document_type)
        )
        monkeypatch.setattr(llm, "extract_invoice", fake_extract)
        find = record if callable(record) else lambda *args: record
        monkeypatch.setattr(database, "find_invoice", find)
        result = build_graph().invoke(
            {"document_path": str(SAMPLES / sample), "user_request": "Verify this"}
        )
        assert not remaining, "fewer extraction attempts than expected"
        return result, feedback

    return _run


def test_matching_invoice_is_approved_without_review(run):
    result, _ = run("match.txt", MATCH)
    assert result["approval_status"] == "approved"
    assert [log.split(":")[0] for log in result["execution_logs"]] == [
        "classify", "extract", "search", "validate", "report",
    ]


def test_amount_mismatch_goes_to_review(run):
    result, _ = run(
        "mismatch.txt",
        MATCH | {"invoice_number": "INV-102", "invoice_date": "2026-12-05"},
        record=RECORD
        | {
            "invoice_number": "INV-102",
            "amount": Decimal("45000.00"),
            "invoice_date": date(2026, 12, 5),
        },
    )
    assert result["approval_status"] == "pending_review"
    assert result["discrepancies"] == [
        {
            "field": "amount",
            "reason": "mismatch",
            "document_value": "50000.00",
            "database_value": "45000.00",
        }
    ]


def test_same_amount_in_another_currency_goes_to_review(run):
    result, _ = run("match.txt", MATCH | {"currency": "USD"})
    assert [d["field"] for d in result["discrepancies"]] == ["currency"]
    assert result["approval_status"] == "pending_review"


def test_unknown_invoice_goes_to_review(run):
    result, _ = run(
        "not_in_database.txt",
        MATCH
        | {
            "invoice_number": "INV-999",
            "vendor": "Unknown Traders",
            "amount_text": "₹12,000.00",
        },
        record=None,
    )
    assert result["discrepancies"][0]["reason"] == "record_not_found"
    assert result["approval_status"] == "pending_review"


def test_paid_invoice_goes_to_review_even_when_every_field_matches(run):
    result, _ = run("match.txt", MATCH, record=RECORD | {"status": "paid"})
    assert [d["reason"] for d in result["discrepancies"]] == ["not_pending"]
    assert result["approval_status"] == "pending_review"


def test_brief_database_failure_is_retried(run):
    calls = []

    def fails_once(*args):
        calls.append(args)
        if len(calls) == 1:
            raise psycopg.OperationalError("connection lost")
        return RECORD

    result, _ = run("match.txt", MATCH, record=fails_once)
    assert len(calls) == 2
    assert result["approval_status"] == "approved"


def test_database_outage_raises_instead_of_looking_like_not_found(run):
    def always_fails(*args):
        raise psycopg.OperationalError("connection refused")

    with pytest.raises(psycopg.OperationalError):
        run("match.txt", MATCH, record=always_fails)


def test_contract_skips_extraction_and_goes_to_review(run):
    result, feedback = run("contract.txt", document_type="contract")
    assert feedback == []
    assert result["approval_status"] == "pending_review"


def test_invented_value_is_retried_with_feedback(run):
    result, feedback = run("match.txt", MATCH | {"invoice_number": "INV-777"}, MATCH)
    assert feedback[0] == []
    assert "'INV-777' does not appear" in feedback[1][0]
    assert result["approval_status"] == "approved"


def test_retry_stops_at_the_limit_and_goes_to_review(run):
    bad = MATCH | {"vendor": None}
    result, _ = run("match.txt", bad, bad)
    assert result["extraction_attempts"] == 2
    assert result["approval_status"] == "pending_review"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("₹50,000.00", Decimal("50000.00")),
        ("Rs. 1,00,000", Decimal("100000")),
        ("INR 500 only", Decimal("500")),
        ("50.000,00", None),
        ("-500", None),
        ("(500)", None),
        (None, None),
    ],
)
def test_parse_amount_refuses_anything_unclear(raw, expected):
    assert _parse_amount(raw) == expected
