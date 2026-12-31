-- Sentences and table rows of each chunk, searched as well, so one fact among many is still found.
-- Documents uploaded before this get them from: python -m scripts.add_passages
CREATE TABLE passages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chunk_id bigint NOT NULL REFERENCES chunks (id) ON DELETE CASCADE,
    position integer NOT NULL,
    content text NOT NULL,
    embedding vector(1024) NOT NULL,
    embed_model text NOT NULL,
    UNIQUE (chunk_id, position)
);
