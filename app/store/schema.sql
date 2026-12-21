CREATE TABLE IF NOT EXISTS negotiation_sessions (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    campaign JSONB NOT NULL,
    outcome TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS negotiation_turns (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES negotiation_sessions(id),
    turn_index INTEGER NOT NULL,
    inbound JSONB NOT NULL,
    decision JSONB NOT NULL,
    outbound JSONB,
    created_at TIMESTAMPTZ NOT NULL,
    UNIQUE (session_id, turn_index)
);

CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    event_type TEXT NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    key TEXT PRIMARY KEY,
    response JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS negotiation_turns_session_idx
    ON negotiation_turns (session_id, turn_index);
