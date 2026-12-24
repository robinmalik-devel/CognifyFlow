-- One row per uploaded document, so the API can list runs quickly. The
-- checkpoints remain the source of truth; status here is a copy of theirs.
CREATE TABLE IF NOT EXISTS runs (
    id            uuid PRIMARY KEY,      -- also the LangGraph thread_id
    file_name     text        NOT NULL,  -- as uploaded; for display only
    document_path text        NOT NULL,
    user_request  text        NOT NULL,
    status        text        NOT NULL DEFAULT 'processing' CHECK (status IN
                  ('processing', 'waiting_for_review', 'approved', 'rejected', 'failed')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS runs_status_created ON runs (status, created_at DESC);
