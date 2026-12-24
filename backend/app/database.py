"""Everything that reads or changes invoices in PostgreSQL."""

import psycopg
from psycopg.rows import dict_row

from app.config import require_env
from app.state import DatabaseRecord

# %s placeholders keep values separate from the SQL. These values come from an
# uploaded document, so building the query with an f-string would allow SQL
# injection.
FIND_INVOICE = """
    SELECT id, invoice_number, vendor, amount, currency, invoice_date, status
    FROM invoices
    WHERE lower(invoice_number) = lower(%s)
    ORDER BY (lower(vendor) = lower(%s)) DESC, id
    LIMIT 1
"""

# Check and change in ONE statement, so two runs cannot both see "pending" and
# both approve. The other conditions:
# - The details must still be what was verified; a review can take days.
# - The same run may approve again. If it crashed after this update but before
#   its checkpoint was saved, the step is repeated and must still succeed.
APPROVE_INVOICE = """
    UPDATE invoices
    SET status = 'approved', approved_by_run = %(run)s
    WHERE id = %(id)s
      AND (status = 'pending' OR (status = 'approved' AND approved_by_run = %(run)s))
      AND invoice_number = %(invoice_number)s
      AND vendor = %(vendor)s
      AND amount = %(amount)s
      AND currency = %(currency)s
      AND invoice_date = %(invoice_date)s
"""


# A filter that is NULL is skipped. Values are placeholders here too: the LLM
# fills in filters, but never writes SQL.
INVOICE_FILTER = """
    WHERE (%(invoice_number)s::text IS NULL
           OR lower(invoice_number) = lower(%(invoice_number)s))
      AND (%(vendor)s::text IS NULL
           OR position(lower(%(vendor)s) IN lower(vendor)) > 0)
      AND (%(status)s::text IS NULL OR status = %(status)s)
      AND (%(dated_from)s::date IS NULL OR invoice_date >= %(dated_from)s)
      AND (%(dated_to)s::date IS NULL OR invoice_date <= %(dated_to)s)
"""
MAX_INVOICES = 20


def connect() -> psycopg.Connection:
    """Use as "with connect() as connection": commits on success, else rolls back."""
    [url] = require_env("DATABASE_URL")
    return psycopg.connect(url, connect_timeout=5, row_factory=dict_row)


def find_invoice(invoice_number: str, vendor: str | None) -> DatabaseRecord | None:
    """Return the best match for this number, preferring the same vendor.

    If only another vendor has the number, that record is returned so that
    validation can report the vendor mismatch.

    None means "searched, not found". A database failure raises instead, so an
    outage can never be mistaken for a missing invoice.
    """
    with connect() as connection:
        return connection.execute(FIND_INVOICE, (invoice_number, vendor)).fetchone()


def approve_invoice(record: DatabaseRecord, run: str) -> bool:
    """Return False if the record changed since it was read."""
    with connect() as connection:
        return connection.execute(APPROVE_INVOICE, record | {"run": run}).rowcount == 1


def search_invoices(**filters) -> dict:
    """Matching invoices (newest first, at most MAX_INVOICES) and the totals over
    ALL matches, calculated by the database because LLMs add up unreliably."""
    with connect() as connection:
        invoices = connection.execute(
            "SELECT invoice_number, vendor, amount, currency, invoice_date, status"
            f" FROM invoices {INVOICE_FILTER}"
            f" ORDER BY invoice_date DESC, id LIMIT {MAX_INVOICES}",
            filters,
        ).fetchall()
        totals = connection.execute(
            "SELECT currency, count(*) AS invoices, sum(amount) AS amount"
            f" FROM invoices {INVOICE_FILTER} GROUP BY currency ORDER BY currency",
            filters,
        ).fetchall()
    return {"invoices": invoices, "totals": totals}
