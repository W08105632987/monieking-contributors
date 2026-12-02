-- 075_bills_hardening.sql
-- Bills payment hardening (airtime, data, electricity, cable, education).
-- Safe to run more than once. RUN THIS BEFORE deploying the matching backend release:
-- the new code reads these columns.
--
--   idempotency_key  one purchase intent = one request. The app sends the same key when a customer retries
--                    after a timeout, so the retry returns the original request instead of charging twice.
--   vend_sent_at     set (and committed) immediately BEFORE the supplier is called. A pending request with no
--                    vend_sent_at was never sent, so it can be refunded safely.
--   last_checked_at  when the resolver last asked the supplier; drives the back-off so old stuck payments
--                    are still checked and a status poll cannot hammer the supplier.
--   needs_review_at  set when a payment has been pending long enough that a director should look at it.

ALTER TABLE bill_payment_requests
    ADD COLUMN IF NOT EXISTS idempotency_key varchar(80),
    ADD COLUMN IF NOT EXISTS vend_sent_at    timestamptz,
    ADD COLUMN IF NOT EXISTS last_checked_at timestamptz,
    ADD COLUMN IF NOT EXISTS needs_review_at timestamptz;

-- Every request that exists today is treated as "sent": we cannot prove otherwise, and refunding a
-- purchase that may have been delivered is the one thing the resolver must never do on a guess.
UPDATE bill_payment_requests SET vend_sent_at = created_at WHERE vend_sent_at IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_bill_requests_customer_idem
    ON bill_payment_requests (customer_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_bill_requests_pending_created
    ON bill_payment_requests (created_at)
    WHERE status = 'pending';

CREATE INDEX IF NOT EXISTS ix_bill_requests_needs_review
    ON bill_payment_requests (needs_review_at)
    WHERE needs_review_at IS NOT NULL AND status = 'pending';
