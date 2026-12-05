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
