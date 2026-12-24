from pathlib import Path

import pytest

from app.graph import build_graph

SAMPLES = Path(__file__).parent.parent / "samples"


def run(path: Path) -> dict:
    return build_graph().invoke(
        {"document_path": str(path), "user_request": "Verify this invoice"}
    )


def test_matching_invoice_is_approved_without_review():
    result = run(SAMPLES / "match.txt")
    assert result["discrepancies"] == []
    assert result["approval_status"] == "approved"
    assert not any(log.startswith("human_review") for log in result["execution_logs"])


def test_amount_mismatch_goes_to_review():
    result = run(SAMPLES / "mismatch.txt")
    assert result["approval_status"] == "pending_review"
    assert result["discrepancies"] == [
        {
            "field": "amount",
            "reason": "mismatch",
            "document_value": "50000.00",
            "database_value": "45000.00",
        }
    ]


@pytest.mark.parametrize("sample", ["not_in_database.txt", "contract.txt"])
def test_anything_we_cannot_verify_goes_to_review(sample):
    assert run(SAMPLES / sample)["approval_status"] == "pending_review"


def test_formatting_differences_are_not_discrepancies(tmp_path):
    document = tmp_path / "invoice.txt"
    document.write_text(
        "Invoice Number: INV-101\nVendor: abc  technologies\n"
        "Date: 2026-12-01\nAmount: 50000\n"
    )
    assert run(document)["approval_status"] == "approved"


def test_reducer_keeps_a_log_entry_from_every_node():
    logs = run(SAMPLES / "mismatch.txt")["execution_logs"]
    assert [log.split(":")[0] for log in logs] == [
        "classify", "extract", "search", "validate", "human_review", "report",
    ]
