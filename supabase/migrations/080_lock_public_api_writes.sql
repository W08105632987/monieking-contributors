-- 080: the browser's public Supabase key must never be able to WRITE to the database.
--
-- Incident, 19 Dec 2026: three accounts signed up and, using their own login with the public API key, edited their own
-- wallet row directly (migration 002's "wallets_update" policy allowed any column of your own wallet), so balances
-- appeared with no ledger entry. Migration 002 also let any signed-in user insert rows into wallet_transactions
-- ("wallet_tx_insert"). The users table was already protected by a trigger (029/033); wallets never was.
--
-- The web app never writes through Supabase (it only signs in and listens for live changes), and the backend uses its
-- own database login, which RLS and these grants do not affect. So the safe rule is simply: the public roles may read
-- (through the existing SELECT policies) and nothing else. Safe to re-run.
--
-- Already applied by hand on 2026-12-20. Rollback (not recommended): GRANT INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO authenticated;

DROP POLICY IF EXISTS "wallets_update"   ON wallets;
DROP POLICY IF EXISTS "wallet_tx_insert" ON wallet_transactions;

DO $$
DECLARE r record;
BEGIN
  FOR r IN
    SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
       AND c.relname <> 'analytics_events'      -- the page-view tracker inserts through the API on purpose
  LOOP
    EXECUTE format('REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLE public.%I FROM authenticated, anon', r.relname);
  END LOOP;
END
$$;

-- Tables created from now on start out read-only for the public roles too.
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLES FROM authenticated, anon;

-- Belt and braces for the one table that holds the money: a trigger that refuses any balance change that does not come
-- from the backend (the service role / the backend's own login), even if a grant is ever added back by mistake.
CREATE OR REPLACE FUNCTION wallets_backend_only() RETURNS TRIGGER AS $$
BEGIN
  IF current_user IN ('authenticated', 'anon') THEN
    IF NEW.balance_kobo IS DISTINCT FROM OLD.balance_kobo OR NEW.is_frozen IS DISTINCT FROM OLD.is_frozen
       OR NEW.virtual_account_number IS DISTINCT FROM OLD.virtual_account_number THEN
      RAISE EXCEPTION 'Wallet balance and status can only be changed by the server';
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS wallets_backend_only_trg ON wallets;
CREATE TRIGGER wallets_backend_only_trg BEFORE UPDATE ON wallets FOR EACH ROW EXECUTE FUNCTION wallets_backend_only();
