ALTER TABLE documents
    ADD COLUMN size_bytes      bigint NOT NULL DEFAULT 0,
    ADD COLUMN pages           integer,
    ADD COLUMN warnings        text[] NOT NULL DEFAULT '{}',
    ADD COLUMN next_attempt_at timestamptz NOT NULL DEFAULT now();
CREATE UNIQUE INDEX documents_sha256_key ON documents (sha256);
CREATE UNIQUE INDEX documents_replaces_key ON documents (replaces_id);

-- Extracted structure. Chunks are built from these in a later step.
CREATE TABLE blocks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    position    integer NOT NULL,
    page        integer NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('text', 'table')),
    heading     text[] NOT NULL,
    content     text NOT NULL,
    UNIQUE (document_id, position)
);
