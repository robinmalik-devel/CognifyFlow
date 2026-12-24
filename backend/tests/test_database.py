"""Runs the real SQL against a temporary database."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal

import pytest

from app.database import approve_invoice, connect, find_invoice

pytestmark = pytest.mark.usefixtures("fresh_database")


def test_returns_exact_python_types():
    record = find_invoice("INV-102", "ABC Technologies")
    assert isinstance(record.pop("id"), int)
    assert record == {
        "invoice_number": "INV-102",
        "vendor": "ABC Technologies",
        "amount": Decimal("45000.00"),
        "currency": "INR",
        "invoice_date": date(2026, 12, 5),
        "status": "pending",
    }


def test_prefers_the_matching_vendor_when_numbers_collide():
    assert find_invoice("inv-101", "abc technologies")["vendor"] == "ABC Technologies"
    assert find_invoice("INV-101", "Zenith Supplies")["vendor"] == "Zenith Supplies"


def test_other_vendors_record_is_returned_so_the_mismatch_is_visible():
    assert find_invoice("INV-102", "Someone Else")["vendor"] == "ABC Technologies"
    assert find_invoice("INV-102", None)["vendor"] == "ABC Technologies"


def test_missing_invoice_and_injection_attempt_find_nothing():
    assert find_invoice("INV-999", "ABC Technologies") is None
    assert find_invoice("' OR 1=1 --", "ABC Technologies") is None


def test_only_one_of_many_simultaneous_runs_can_approve():
    record = find_invoice("INV-102", "ABC Technologies")
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda n: approve_invoice(record, f"run-{n}"), range(8)))
    assert results.count(True) == 1


def test_repeating_the_same_runs_approval_succeeds():
    record = find_invoice("INV-102", "ABC Technologies")
    assert approve_invoice(record, "run-1")
    assert approve_invoice(record, "run-1")
    assert not approve_invoice(record, "run-2")


def test_paid_or_edited_records_are_not_approved():
    paid = find_invoice("INV-103", "ABC Technologies")
    assert not approve_invoice(paid, "run-1")

    record = find_invoice("INV-102", "ABC Technologies")
    with connect() as connection:
        connection.execute("UPDATE invoices SET amount = 1 WHERE id = %s", [record["id"]])
    assert not approve_invoice(record, "run-1")
