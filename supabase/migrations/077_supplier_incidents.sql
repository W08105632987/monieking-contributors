-- 077: supplier incidents (automatic pause when a supplier's platform breaks), a balance log for the supplier wallets, and the link
-- from a bill payment to the incident it got caught in. Safe to re-run.
-- Rollback: ALTER TABLE bill_payment_requests DROP COLUMN incident_id; DROP TABLE supplier_balance_log, supplier_incidents;

CREATE TABLE IF NOT EXISTS supplier_incidents (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    supplier                VARCHAR(12)  NOT NULL,
    opened_at               TIMESTAMPTZ  NOT NULL DEFAULT now(),
    closed_at               TIMESTAMPTZ,                 -- set after consecutive clean health probes: the supplier works again
    trip_kind               VARCHAR(12)  NOT NULL DEFAULT 'repeated' CHECK (trip_kind IN ('fatal', 'repeated', 'manual')),
    reason                  TEXT,
    clean_probes            INTEGER      NOT NULL DEFAULT 0,
    history_lossy           BOOLEAN,                     -- NULL = not checked / unknown, TRUE = repaired history is missing purchases we know were delivered, FALSE = history is complete
    completeness_checked_at TIMESTAMPTZ,
    anchors_checked         INTEGER      NOT NULL DEFAULT 0,
    anchors_missing         INTEGER      NOT NULL DEFAULT 0,
    resolved_at             TIMESTAMPTZ,                 -- every payment caught in the incident has been settled
    resolved_by             UUID REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS ix_supplier_incidents_open ON supplier_incidents (supplier) WHERE closed_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_supplier_incidents_opened ON supplier_incidents (opened_at DESC);

CREATE TABLE IF NOT EXISTS supplier_balance_log (
    id           BIGSERIAL PRIMARY KEY,
    supplier     VARCHAR(12) NOT NULL,
    balance_kobo BIGINT      NOT NULL,
    at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_supplier_balance_log_at ON supplier_balance_log (supplier, at DESC);

ALTER TABLE bill_payment_requests ADD COLUMN IF NOT EXISTS incident_id UUID REFERENCES supplier_incidents(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS ix_bill_requests_incident ON bill_payment_requests (incident_id) WHERE incident_id IS NOT NULL;
