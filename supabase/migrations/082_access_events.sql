-- 082: Server-side record of who touches the API, independent of the browser tracker.
-- The browser tracker only sees people who load the web app and let its script run. A script, a bot, or an ad-blocker user was invisible.
-- This table is written by the server itself for: every login attempt (with its outcome), every state-changing request, the first
-- contact of every visitor, and one "presence" line per signed-in person per minute. Additive and idempotent. Run BEFORE the code.
CREATE TABLE IF NOT EXISTS access_events (
    id           BIGSERIAL PRIMARY KEY,
    at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    user_id      UUID REFERENCES users(id) ON DELETE SET NULL,
    visitor_key  VARCHAR(24) NOT NULL,          -- a short hash of ip + browser, so even a person who never signs in is one "visitor"
    session_id   VARCHAR(64),                   -- the app's own analytics session id, when the request came from the web app
    ip           VARCHAR(64),
    user_agent   VARCHAR(300),
    method       VARCHAR(8)  NOT NULL,
    route        VARCHAR(200) NOT NULL,         -- the route pattern, never the real ids
    status       SMALLINT    NOT NULL,
    duration_ms  INTEGER,
    kind         VARCHAR(12) NOT NULL,          -- login | action | visit | presence
    detail       VARCHAR(200)                   -- e.g. the masked phone number for a login attempt
);
ALTER TABLE access_events ENABLE ROW LEVEL SECURITY;
CREATE INDEX IF NOT EXISTS idx_access_events_user    ON access_events (user_id, at DESC) WHERE user_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_access_events_visitor ON access_events (visitor_key, at DESC);
CREATE INDEX IF NOT EXISTS idx_access_events_session ON access_events (session_id, at DESC) WHERE session_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_access_events_at      ON access_events (at DESC);
