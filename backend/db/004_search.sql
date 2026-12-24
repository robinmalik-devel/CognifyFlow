CREATE EXTENSION IF NOT EXISTS vector;

-- Passages of company documents. "embedding" is a list of numbers describing a
-- passage's meaning, so passages with similar meanings have similar numbers.
CREATE TABLE IF NOT EXISTS document_chunks (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source    text         NOT NULL,
    content   text         NOT NULL,
    embedding vector(1536) NOT NULL  -- the size text-embedding-3-small returns
);

-- No vector index on purpose: comparing with every row is exact, and fast up to
-- many thousands of passages. Beyond that, add an approximate (HNSW) index.
