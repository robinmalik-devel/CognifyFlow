"""The shared data that travels through the graph."""

import operator
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Required, TypedDict

DocumentType = Literal["invoice", "bank_statement", "contract", "other"]
ApprovalStatus = Literal["approved", "rejected"]


class InvoiceFields(TypedDict):
    """One invoice. The document and the database both use this shape, so they
    can be compared field by field. None means "could not be read"."""

    invoice_number: str | None
    vendor: str | None
    amount: Decimal | None  # Decimal, never float: 0.1 + 0.2 != 0.3 in float
    currency: str | None  # ISO code: 50,000 USD must not match 50,000 INR
    invoice_date: date | None


class DatabaseRecord(InvoiceFields):
    """The same fields plus what only our own records know."""

    id: int
    status: Literal["pending", "approved", "paid", "cancelled"]


class Discrepancy(TypedDict):
    field: str
    reason: Literal[
        "missing_in_document", "record_not_found", "mismatch", "not_pending"
    ]
    document_value: str | None
    database_value: str | None


class Review(TypedDict):
    decision: Literal["approve", "reject"]
    reviewer: str
    reviewer_id: str | None
    reason: str | None


class InvoiceState(TypedDict, total=False):
    # Supplied by the caller. Everything else is filled in by nodes.
    document_path: Required[str]
    user_request: Required[str]

    document_type: DocumentType
    extracted_data: InvoiceFields
    extraction_errors: list[str]  # from the latest attempt; feeds the next one
    extraction_attempts: int
    database_record: DatabaseRecord | None

    # No reducer: a new value REPLACES the old one. If validation runs again
    # after a retry, we want the fresh findings, not old and new mixed.
    discrepancies: list[Discrepancy]

    review: Review  # only present when a person had to decide
    approval_status: ApprovalStatus
    final_report: str

    # Reducer (operator.add): each node's entries are APPENDED to the list.
    execution_logs: Annotated[list[str], operator.add]
