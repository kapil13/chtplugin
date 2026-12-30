-- One row per unit of work. A worker holds a job until locked_until; after that another may take it.
CREATE TABLE jobs (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id  bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    kind         text NOT NULL CHECK (kind IN ('plan', 'extract', 'assemble', 'embed')),
    first_page   integer NOT NULL DEFAULT 0,
    last_page    integer NOT NULL DEFAULT 0,
    status       text NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'running', 'done', 'failed')),
    attempts     integer NOT NULL DEFAULT 0,
    run_after    timestamptz NOT NULL DEFAULT now(),
    locked_until timestamptz,
    locked_by    text,
    error        text,
    UNIQUE (document_id, kind, first_page)  -- the same work cannot be queued twice
);
CREATE INDEX jobs_open_idx ON jobs (status, run_after) WHERE status IN ('pending', 'running');

-- Text read from each page, kept until the whole document is put together.
CREATE TABLE pages (
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    page        integer NOT NULL,
    data        jsonb NOT NULL,
    PRIMARY KEY (document_id, page)
);

ALTER TABLE documents DROP COLUMN attempts, DROP COLUMN next_attempt_at;
UPDATE documents SET status = 'pending', error = NULL;
INSERT INTO jobs (document_id, kind) SELECT id, 'plan' FROM documents;
