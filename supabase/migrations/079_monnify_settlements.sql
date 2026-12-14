-- 079: record Monnify's own settlement notices, and link each wallet funding to the settlement that paid it.
-- Safe to re-run, and safe to run BEFORE the matching code is deployed (it only adds things).
-- Rollback: DROP TABLE monnify_settlements; ALTER TABLE funding_records DROP COLUMN settled_at, DROP COLUMN settlement_reference, DROP COLUMN payment_method;

ALTER TABLE funding_records ADD COLUMN IF NOT EXISTS settled_at           TIMESTAMPTZ;
ALTER TABLE funding_records ADD COLUMN IF NOT EXISTS settlement_reference VARCHAR(100);
ALTER TABLE funding_records ADD COLUMN IF NOT EXISTS payment_method       VARCHAR(40);

CREATE INDEX IF NOT EXISTS ix_funding_records_unsettled ON funding_records (created_at) WHERE settled_at IS NULL;

CREATE TABLE IF NOT EXISTS monnify_settlements (
    settlement_reference VARCHAR(100) PRIMARY KEY,
    settled_at           TIMESTAMPTZ NOT NULL,
    amount_kobo          BIGINT      NOT NULL,
    transactions_count   INTEGER     NOT NULL DEFAULT 0,
    matched_count        INTEGER     NOT NULL DEFAULT 0,
    received_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    raw                  JSONB
);
CREATE INDEX IF NOT EXISTS ix_monnify_settlements_settled_at ON monnify_settlements (settled_at DESC);

-- Same protection as the other internal tables: reachable only through the backend.
ALTER TABLE monnify_settlements ENABLE ROW LEVEL SECURITY;
