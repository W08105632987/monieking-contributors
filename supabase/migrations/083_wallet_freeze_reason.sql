-- 083: Why a wallet is frozen, and whether the system froze it. Additive and idempotent. Run BEFORE the code.
ALTER TABLE wallets ADD COLUMN IF NOT EXISTS frozen_reason TEXT;
ALTER TABLE wallets ADD COLUMN IF NOT EXISTS frozen_at TIMESTAMPTZ;
ALTER TABLE wallets ADD COLUMN IF NOT EXISTS frozen_by_system BOOLEAN NOT NULL DEFAULT FALSE;

-- What each wallet looked like at the last check: its stored balance and what its own latest ledger line said. The fund guard flags a wallet only
-- when the balance MOVED while the ledger did not (the app always writes both together, so that cannot happen by itself).
CREATE TABLE IF NOT EXISTS wallet_balance_watch (
    wallet_id    UUID PRIMARY KEY REFERENCES wallets(id) ON DELETE CASCADE,
    balance_kobo BIGINT NOT NULL,
    ledger_kobo  BIGINT NOT NULL,
    checked_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE wallet_balance_watch ENABLE ROW LEVEL SECURITY;
