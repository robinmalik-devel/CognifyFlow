"""Everything that talks to PostgreSQL."""

import psycopg
from psycopg.rows import dict_row

from app.config import require_env
from app.state import DatabaseRecord

# %s placeholders keep values separate from the SQL. These values come from an
# uploaded document, so building the query with an f-string would allow SQL
# injection.
FIND_INVOICE = """
    SELECT invoice_number, vendor, amount, currency, invoice_date, status
    FROM invoices
    WHERE lower(invoice_number) = lower(%s)
    ORDER BY (lower(vendor) = lower(%s)) DESC, id
    LIMIT 1
"""


def find_invoice(invoice_number: str, vendor: str | None) -> DatabaseRecord | None:
    """Return the best match for this number, preferring the same vendor.

    If only another vendor has the number, that record is returned so that
    validation can report the vendor mismatch.

    None means "searched, not found". A database failure raises instead, so an
    outage can never be mistaken for a missing invoice.
    """
    [url] = require_env("DATABASE_URL")
    with psycopg.connect(url, connect_timeout=5, row_factory=dict_row) as connection:
        return connection.execute(FIND_INVOICE, (invoice_number, vendor)).fetchone()
