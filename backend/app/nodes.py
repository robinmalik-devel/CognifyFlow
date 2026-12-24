"""Graph nodes. Each takes the state and returns only the keys it changed."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.state import Discrepancy, InvoiceFields, InvoiceState

# STAND-IN for PostgreSQL (replaced in step 3).
FAKE_DATABASE: dict[str, InvoiceFields] = {
    "INV-101": {
        "invoice_number": "INV-101",
        "vendor": "ABC Technologies",
        "amount": Decimal("50000.00"),
        "invoice_date": date(2026, 12, 1),
    },
    "INV-102": {
        "invoice_number": "INV-102",
        "vendor": "ABC Technologies",
        "amount": Decimal("45000.00"),
        "invoice_date": date(2026, 12, 5),
    },
}


def classify_document(state: InvoiceState) -> dict:
    """STAND-IN for an LLM call (replaced in step 2)."""
    text = Path(state["document_path"]).read_text()
    document_type = "invoice" if "invoice" in text.lower() else "unknown"
    return {
        "document_type": document_type,
        "execution_logs": [f"classify: {document_type}"],
    }


def extract_information(state: InvoiceState) -> dict:
    """STAND-IN for an LLM call (replaced in step 2). Reads "Label: value" lines."""
    text = Path(state["document_path"]).read_text()
    extracted: InvoiceFields = {
        "invoice_number": _read_label(text, "Invoice Number"),
        "vendor": _read_label(text, "Vendor"),
        "amount": _parse_amount(_read_label(text, "Amount")),
        "invoice_date": _parse_date(_read_label(text, "Date")),
    }
    found = sum(value is not None for value in extracted.values())
    return {
        "extracted_data": extracted,
        "execution_logs": [f"extract: {found} of {len(extracted)} fields"],
    }


def search_database(state: InvoiceState) -> dict:
    record = FAKE_DATABASE.get(state["extracted_data"]["invoice_number"])
    return {
        "database_record": record,
        "execution_logs": [f"search: {'found' if record else 'no record'}"],
    }


def validate_invoice(state: InvoiceState) -> dict:
    """Compare document and database. Plain Python: the answer must be exact."""
    extracted = state["extracted_data"]
    record = state["database_record"]
    discrepancies: list[Discrepancy] = []

    for field, document_value in extracted.items():
        database_value = record[field] if record else None
        if document_value is None:
            reason = "missing_in_document"
        elif record and _normalise(document_value) != _normalise(database_value):
            reason = "mismatch"
        else:
            continue
        discrepancies.append(
            _discrepancy(field, reason, document_value, database_value)
        )

    # Without a number we never really searched, and that is already reported.
    number = extracted["invoice_number"]
    if record is None and number is not None:
        discrepancies.append(
            _discrepancy("invoice_number", "record_not_found", number, None)
        )

    return {
        "discrepancies": discrepancies,
        "execution_logs": [f"validate: {len(discrepancies)} discrepancies"],
    }


def human_review(state: InvoiceState) -> dict:
    """PLACEHOLDER: only marks the invoice. Step 4 makes it pause for a person."""
    return {
        "approval_status": "pending_review",
        "execution_logs": ["human_review: flagged"],
    }


def generate_report(state: InvoiceState) -> dict:
    # Approve only when validation found nothing. Otherwise use what the review
    # decided; a missing decision raises KeyError rather than approving.
    if state["discrepancies"]:
        status = state["approval_status"]
    else:
        status = "approved"

    number = state["extracted_data"]["invoice_number"] or "(no number)"
    lines = [f"Invoice {number}: {status}"]
    for item in state["discrepancies"]:
        lines.append(
            f"  - {item['field']}: {item['reason']} "
            f"(document={item['document_value']}, database={item['database_value']})"
        )
    return {
        "approval_status": status,
        "final_report": "\n".join(lines),
        "execution_logs": [f"report: {status}"],
    }


def _read_label(text: str, label: str) -> str | None:
    match = re.search(rf"^{label}:[ \t]*(\S.*)$", text, re.MULTILINE | re.IGNORECASE)
    return match.group(1).strip() if match else None


def _parse_amount(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    try:
        amount = Decimal(raw.replace("₹", "").replace(",", "").strip())
    except InvalidOperation:
        return None
    return amount if amount.is_finite() else None


def _parse_date(raw: str | None) -> date | None:
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def _normalise(value: object) -> object:
    """Ignore case and spacing in text; leave amounts and dates exact."""
    return " ".join(value.split()).casefold() if isinstance(value, str) else value


def _discrepancy(field, reason, document_value, database_value) -> Discrepancy:
    return {
        "field": field,
        "reason": reason,
        "document_value": None if document_value is None else str(document_value),
        "database_value": None if database_value is None else str(database_value),
    }
