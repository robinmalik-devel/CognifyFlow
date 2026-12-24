-- 'approved' means cleared for payment. 'paid' means money has moved.
ALTER TABLE invoices DROP CONSTRAINT IF EXISTS invoices_status_check;
ALTER TABLE invoices ADD CONSTRAINT invoices_status_check
    CHECK (status IN ('pending', 'approved', 'paid', 'cancelled'));

-- Which workflow run approved it.
ALTER TABLE invoices ADD COLUMN IF NOT EXISTS approved_by_run text;
ALTER TABLE invoices DROP CONSTRAINT IF EXISTS invoices_approved_has_run;
ALTER TABLE invoices ADD CONSTRAINT invoices_approved_has_run
    CHECK (status <> 'approved' OR approved_by_run IS NOT NULL);

CREATE TABLE IF NOT EXISTS audit_log (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    thread_id     text        NOT NULL,  -- the whole run, across pauses
    execution_id  uuid        NOT NULL,  -- one start, review or continue
    node_name     text        NOT NULL,
    status        text        NOT NULL CHECK (status IN ('success', 'failed', 'paused')),
    input_data    jsonb       NOT NULL,
    output_data   jsonb,
    error_message text,
    started_at    timestamptz NOT NULL,
    completed_at  timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS audit_log_thread ON audit_log (thread_id, id);

-- History must not be rewritten, not even by a bug in our own code.
CREATE OR REPLACE FUNCTION refuse_audit_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only';
END $$;

CREATE OR REPLACE TRIGGER audit_log_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_change();
