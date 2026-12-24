-- 081: An officer can be added to help a customer who signed up on their own (they have their own login), for the cooperative only.
-- Additive and idempotent. Run BEFORE deploying the code that uses it.
ALTER TABLE users ADD COLUMN IF NOT EXISTS coop_officer_id UUID REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS coop_officer_linked_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS idx_users_coop_officer ON users (coop_officer_id) WHERE coop_officer_id IS NOT NULL;
