-- 080: Officer-managed cooperative membership.
-- Additive and idempotent. Run BEFORE deploying the code that uses it.

-- The name an officer registered a customer under. Once the customer's NIN is verified, users.full_name becomes the
-- NIN name (shown to the customer and everywhere in the cooperative) while the officer keeps seeing this one.
ALTER TABLE users ADD COLUMN IF NOT EXISTS registered_name TEXT;

-- How many times the customer has signed in on their own. At 5 the officer can no longer edit their details.
ALTER TABLE users ADD COLUMN IF NOT EXISTS self_login_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS officer_edit_locked_at TIMESTAMPTZ;

-- Who joined this member (NULL = the member joined for themselves). Cooperative text alerts: a separate switch, and the
-- fees that pile up for a member who has not signed in yet (taken off before a payout).
ALTER TABLE coop_members ADD COLUMN IF NOT EXISTS joined_by_officer_id UUID REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE coop_members ADD COLUMN IF NOT EXISTS coop_sms_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE coop_members ADD COLUMN IF NOT EXISTS sms_accrued_kobo BIGINT NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_coop_members_joined_by_officer ON coop_members (joined_by_officer_id) WHERE joined_by_officer_id IS NOT NULL;

-- Cooperative text-alert fees taken off a payout (+) or given back when a payout is rejected or cancelled (-).
-- The accounting center reads this as MonieKing income; test-money rows (is_test) are left out.
ALTER TABLE coop_withdrawals ADD COLUMN IF NOT EXISTS sms_charge_kobo BIGINT NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS coop_sms_fees (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    member_id   UUID NOT NULL REFERENCES coop_members(id),
    delta_kobo  BIGINT NOT NULL CHECK (delta_kobo <> 0),
    reference   VARCHAR(120) NOT NULL UNIQUE,
    is_test     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE coop_sms_fees ENABLE ROW LEVEL SECURITY;
CREATE INDEX IF NOT EXISTS idx_coop_sms_fees_created ON coop_sms_fees (created_at);
