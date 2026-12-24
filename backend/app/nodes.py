"""Graph nodes. Each takes the state and returns only the keys it changed."""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from langgraph.config import get_config
from langgraph.types import interrupt
from pydantic import ValidationError

from app import database, llm
from app.review import ReviewDecision
from app.state import Discrepancy, InvoiceFields, InvoiceState


def classify_document(state: InvoiceState) -> dict:
    result = llm.classify(_read_document(state))
    return {
        "document_type": result.document_type,
        "execution_logs": [f"classify: {result.document_type}"],
    }


def extract_information(state: InvoiceState) -> dict:
    """Ask the LLM for the fields, then check its answer in plain Python."""
    text = _read_document(state)
    answer = llm.extract_invoice(text, state.get("extraction_errors", []))
    extracted, errors = _check_extraction(answer, text)
    attempt = state.get("extraction_attempts", 0) + 1
    return {
        "extracted_data": extracted,
        "extraction_errors": errors,
        "extraction_attempts": attempt,
        "execution_logs": [f"extract: attempt {attempt}, {len(errors)} problems"],
    }


def search_database(state: InvoiceState) -> dict:
    extracted = state["extracted_data"]
    number = extracted["invoice_number"]
    record = database.find_invoice(number, extracted["vendor"]) if number else None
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

    # Every field can match and still be wrong to pay, e.g. an invoice sent twice.
    if record and record["status"] != "pending":
        discrepancies.append(
            _discrepancy("status", "not_pending", None, record["status"])
        )

    return {
        "discrepancies": discrepancies,
        "execution_logs": [f"validate: {len(discrepancies)} discrepancies"],
    }


def human_review(state: InvoiceState) -> dict:
    """Pause until a person decides.

    interrupt() stops the run here. On resume this function starts again from
    its first line, and interrupt() then returns the person's answer. So nothing
    before it may have side effects, such as sending an email.
    """
    record = state.get("database_record")
    can_approve = record is not None and record["status"] == "pending"
    request = {
        "document_type": state["document_type"],
        "extracted_data": {
            field: None if value is None else str(value)
            for field, value in state.get("extracted_data", {}).items()
        },
        "discrepancies": state.get("discrepancies", []),
        "can_approve": can_approve,
        "error": None,
    }
    while True:
        answer = interrupt(request)
        try:
            review = ReviewDecision.model_validate(answer)
        except ValidationError as error:
            problem = "; ".join(item["msg"] for item in error.errors())
        else:
            if review.decision == "reject" or can_approve:
                break
            problem = "Cannot approve: there is no pending database record for it."
        # Ask again, saying what was wrong with the previous answer.
        request = request | {"error": problem}

    update = {
        "review": review.model_dump(),
        "execution_logs": [f"human_review: {review.decision} by {review.reviewer}"],
    }
    # An approval only counts once record_approval has saved it.
    if review.decision == "reject":
        update["approval_status"] = "rejected"
    return update


def record_approval(state: InvoiceState) -> dict:
    """The only place an invoice becomes approved."""
    run = get_config()["configurable"]["thread_id"]
    if database.approve_invoice(state["database_record"], run):
        return {
            "approval_status": "approved",
            "execution_logs": ["record_approval: saved"],
        }
    return {"execution_logs": ["record_approval: record changed, checking again"]}


def generate_report(state: InvoiceState) -> dict:
    # Missing status raises KeyError: a report never invents an outcome.
    status = state["approval_status"]
    if state["document_type"] == "invoice":
        number = state["extracted_data"]["invoice_number"] or "(no number)"
        lines = [f"Invoice {number}: {status}"]
    else:
        lines = [
            f"Document type '{state['document_type']}': {status}",
            "  - only invoices can be verified automatically",
        ]
    for item in state.get("discrepancies", []):
        lines.append(
            f"  - {item['field']}: {item['reason']} "
            f"(document={item['document_value']}, database={item['database_value']})"
        )
    if review := state.get("review"):
        lines.append(f"  Reviewed by {review['reviewer']}: {review['decision']}")
        lines.append(f"  Reason: {review['reason'] or 'none given'}")
    return {
        "approval_status": status,
        "final_report": "\n".join(lines),
        "execution_logs": [f"report: {status}"],
    }


def _read_document(state: InvoiceState) -> str:
    return Path(state["document_path"]).read_text(encoding="utf-8")


def _check_extraction(
    answer: llm.InvoiceExtraction, text: str
) -> tuple[InvoiceFields, list[str]]:
    """Turn the LLM's answer into typed values. Anything doubtful becomes None,
    which validation later sends to a person."""
    errors: list[str] = []

    def copied(field: str, value: str | None) -> str | None:
        """Accept a value only if it really appears in the document."""
        if not value or not value.strip():
            errors.append(f"{field}: not found")
            return None
        if _normalise(value) not in _normalise(text):
            errors.append(f"{field}: {value!r} does not appear in the document")
            return None
        return value.strip()

    amount_text = copied("amount_text", answer.amount_text)
    amount = _parse_amount(amount_text)
    if amount_text and amount is None:
        errors.append(f"amount_text: {amount_text!r} is not a single clear amount")

    invoice_date = _parse_date(answer.invoice_date)
    if invoice_date is None:
        errors.append(f"invoice_date: {answer.invoice_date!r} is not YYYY-MM-DD")

    currency = (answer.currency or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        errors.append(f"currency: {answer.currency!r} is not a 3-letter code")
        currency = None

    extracted: InvoiceFields = {
        "invoice_number": copied("invoice_number", answer.invoice_number),
        "vendor": copied("vendor", answer.vendor),
        "amount": amount,
        "currency": currency,
        "invoice_date": invoice_date,
    }
    return extracted, errors


def _parse_amount(raw: str | None) -> Decimal | None:
    """Parse "Rs. 50,000.00". Unclear input such as "50.000,00" gives None."""
    match = re.fullmatch(r"[^\d(-]*(\d[\d,]*(?:\.\d+)?)[^\d)]*", raw or "")
    return Decimal(match.group(1).replace(",", "")) if match else None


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
