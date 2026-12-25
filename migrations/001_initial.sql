CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE admin_users (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username      text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE admin_sessions (
    token_hash bytea PRIMARY KEY,
    admin_id   bigint NOT NULL REFERENCES admin_users ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

-- One installation serves one organisation, so there is exactly one row.
CREATE TABLE settings (
    id              boolean PRIMARY KEY DEFAULT true CHECK (id),
    bot_name        text NOT NULL DEFAULT 'SaarthiAI',
    logo            bytea,
    colour          text NOT NULL DEFAULT '#1d4ed8' CHECK (colour ~ '^#[0-9a-fA-F]{6}$'),
    welcome_message text NOT NULL DEFAULT 'Hello! How can I help you?',
    languages       text[] NOT NULL DEFAULT '{en,hi}',
    allowed_origins text[] NOT NULL DEFAULT '{}',
    retention_days  integer NOT NULL DEFAULT 30 CHECK (retention_days > 0)
);
INSERT INTO settings DEFAULT VALUES;

CREATE TABLE documents (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    filename    text NOT NULL,
    file_path   text NOT NULL,
    sha256      text NOT NULL,
    status      text NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'processing', 'ready', 'failed')),
    error       text,
    attempts    integer NOT NULL DEFAULT 0,
    replaces_id bigint REFERENCES documents ON DELETE SET NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE chunks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    page        integer NOT NULL,
    position    integer NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('text', 'table')),
    content     text NOT NULL,
    embedding   vector(1024) NOT NULL,
    UNIQUE (document_id, position)
);

CREATE TABLE conversations (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    token_hash     bytea NOT NULL UNIQUE,
    created_at     timestamptz NOT NULL DEFAULT now(),
    last_active_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE messages (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('user', 'assistant')),
    content         text NOT NULL,
    sources         jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX messages_conversation_idx ON messages (conversation_id, id);
