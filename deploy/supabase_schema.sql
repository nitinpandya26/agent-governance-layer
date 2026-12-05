-- Run once in the Supabase SQL editor.
CREATE TABLE runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_payload JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'in_progress',  -- in_progress, allowed, escalated, denied
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    resolved_at TIMESTAMPTZ  -- set when a human resolves an escalated run
);

CREATE TABLE audit_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES runs(id),
    seq INTEGER NOT NULL,              -- order within this run: 1, 2, 3...
    event_type TEXT NOT NULL,          -- 'intake', 'tool_call', 'agent_decision', 'policy_check'
    payload JSONB NOT NULL,            -- the actual data for this event
    prev_hash TEXT,                    -- hash of the previous event in this run (null for the first)
    hash TEXT NOT NULL,                -- hash of (this payload + prev_hash)
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (run_id, seq)
);

CREATE INDEX idx_audit_events_run_id ON audit_events(run_id);

-- Without this, Supabase's public REST API could read and write these tables.
-- The app connects as the table owner, which row level security doesn't restrict.
ALTER TABLE runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;

-- Visitor analytics for the hosted demo. No IP addresses or user agents.
CREATE TABLE IF NOT EXISTS app_visitors (
    email      TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen  TIMESTAMPTZ NOT NULL DEFAULT now(),
    sign_ins   INTEGER NOT NULL DEFAULT 1
);

-- One row per day per visitor; email '' counts anonymous page views.
CREATE TABLE IF NOT EXISTS app_page_views (
    day   DATE NOT NULL DEFAULT current_date,
    email TEXT NOT NULL DEFAULT '',
    views INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (day, email)
);

-- Blocks Supabase's public REST API; the app connects as the table owner.
ALTER TABLE app_visitors ENABLE ROW LEVEL SECURITY;
ALTER TABLE app_page_views ENABLE ROW LEVEL SECURITY;
