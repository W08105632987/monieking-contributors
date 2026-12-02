-- 076: Bills Operations Center: a mirror of the Monnify wallet's activity (webhook + statement import), reconciliation runs,
-- and director acknowledgements of reconciliation findings. Safe to re-run.
-- Rollback: DROP TABLE bill_recon_acks, bill_recon_runs, monnify_wallet_events;

CREATE TABLE IF NOT EXISTS monnify_wallet_events (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dedupe_key          VARCHAR(64)  NOT NULL UNIQUE,                 -- hash of the event: the same event twice is stored once
    source              VARCHAR(12)  NOT NULL DEFAULT 'webhook' CHECK (source IN ('webhook', 'statement')),
    event_type          VARCHAR(30)  NOT NULL,
    reference           VARCHAR(160),
    direction           VARCHAR(7)   NOT NULL DEFAULT 'unknown' CHECK (direction IN ('debit', 'credit', 'unknown')),
    amount_kobo         BIGINT       NOT NULL DEFAULT 0,
    balance_before_kobo BIGINT,
    balance_after_kobo  BIGINT,
    narration           TEXT,
    occurred_at         TIMESTAMPTZ  NOT NULL DEFAULT now(),
    received_at         TIMESTAMPTZ  NOT NULL DEFAULT now(),
    raw                 JSONB        NOT NULL DEFAULT '{}'::jsonb,
    matched_request_id  UUID REFERENCES bill_payment_requests(id) ON DELETE SET NULL,
    match_kind          VARCHAR(20)
);
CREATE INDEX IF NOT EXISTS ix_wallet_events_occurred  ON monnify_wallet_events (occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_wallet_events_reference ON monnify_wallet_events (reference);

CREATE TABLE IF NOT EXISTS bill_recon_runs (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    period_start DATE        NOT NULL,
    period_end   DATE        NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by   UUID REFERENCES users(id) ON DELETE SET NULL,
    summary      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    findings     JSONB       NOT NULL DEFAULT '[]'::jsonb
);
CREATE INDEX IF NOT EXISTS ix_bill_recon_runs_created ON bill_recon_runs (created_at DESC);

CREATE TABLE IF NOT EXISTS bill_recon_acks (
    finding_key VARCHAR(160) PRIMARY KEY,
    kind        VARCHAR(40) NOT NULL,
    note        VARCHAR(300) NOT NULL,
    acked_by    UUID REFERENCES users(id) ON DELETE SET NULL,
    acked_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
