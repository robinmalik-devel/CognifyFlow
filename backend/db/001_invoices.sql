CREATE TABLE IF NOT EXISTS invoices (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_number text          NOT NULL,
    vendor         text          NOT NULL,
    amount         numeric(14,2) NOT NULL CHECK (amount > 0),  -- exact, unlike float
    currency       text          NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    invoice_date   date          NOT NULL,
    status         text          NOT NULL DEFAULT 'pending'
                                 CHECK (status IN ('pending', 'paid', 'cancelled'))
);

-- Two vendors may both issue an "INV-101", so the number alone is not unique.
-- This index also makes the lookup in app/database.py fast.
CREATE UNIQUE INDEX IF NOT EXISTS invoices_number_vendor
    ON invoices (lower(invoice_number), lower(vendor));
