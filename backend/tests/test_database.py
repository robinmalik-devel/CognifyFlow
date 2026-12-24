"""Runs the real SQL against the seeded local database. Only reads data."""

from datetime import date
from decimal import Decimal

import psycopg
import pytest

from app.config import require_env
from app.database import find_invoice


@pytest.fixture(autouse=True, scope="module")
def require_database():
    try:
        psycopg.connect(*require_env("DATABASE_URL"), connect_timeout=2).close()
    except (RuntimeError, psycopg.OperationalError) as error:
        pytest.skip(f"PostgreSQL not available: {error}")


def test_returns_exact_python_types():
    assert find_invoice("INV-102", "ABC Technologies") == {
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
