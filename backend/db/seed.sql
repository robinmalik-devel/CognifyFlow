INSERT INTO invoices
    (invoice_number, vendor, amount, currency, invoice_date, status)
VALUES
    ('INV-101', 'Zenith Supplies',   8200.00, 'INR', '2026-11-20', 'pending'),
    ('INV-101', 'ABC Technologies', 50000.00, 'INR', '2026-12-01', 'pending'),
    ('INV-102', 'ABC Technologies', 45000.00, 'INR', '2026-12-05', 'pending'),
    ('INV-103', 'ABC Technologies', 30000.00, 'INR', '2026-12-08', 'paid')
ON CONFLICT DO NOTHING;
