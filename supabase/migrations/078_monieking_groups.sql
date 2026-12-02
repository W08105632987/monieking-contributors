-- 075: MonieKing Groups (group contributions run by MonieKing Cooperative, on MonieKing's platform).
-- Additive and safe to re-run. Runs as ONE transaction (see backend/run_migration_078.py).
--
-- Money rules baked into the database itself (not only the application):
--   * mg_journal (each group's own money book), mg_treasury_journal (where the real money sits), mg_fee_ledger,
--     mg_audit, mg_withdrawal_events, mg_withdrawal_approvals and mg_setting_changes are APPEND-ONLY. UPDATE and DELETE
--     are blocked by a trigger. Corrections are made with reversing or adjustment entries.
--   * All amounts are whole kobo (BIGINT).
--   * One active plan per group, one admin per group, one claim per withdrawal, one payment per idempotency key.
--   * A bank transfer needs two DIFFERENT directors (initiator and second approver).
-- Every table has Row Level Security on and no policies: the browser's public key can never touch them.

ALTER TYPE tx_category ADD VALUE IF NOT EXISTS 'group_contribution';
ALTER TYPE tx_category ADD VALUE IF NOT EXISTS 'group_payout';
ALTER TYPE tx_category ADD VALUE IF NOT EXISTS 'group_subscription';

-- ── staff and rollout ────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS mg_staff_roles (
    user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role        VARCHAR(24) NOT NULL CHECK (role IN ('finance_officer', 'finance_supervisor', 'accountant', 'risk_officer')),
    granted_by  UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, role)
);

CREATE TABLE IF NOT EXISTS mg_pilot_users (
    user_id     UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    added_by    UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ── management settings (everything configurable lives here) ─────────────────────────────────────
CREATE TABLE IF NOT EXISTS mg_settings (
    key         VARCHAR(80) PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by  UUID REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS mg_setting_changes (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    key           VARCHAR(80) NOT NULL,
    old_value     TEXT,
    new_value     TEXT NOT NULL,
    reason        TEXT NOT NULL,
    effective_on  DATE,
    changed_by    UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mg_setting_changes_key ON mg_setting_changes (key, created_at DESC);

-- ── groups ───────────────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS mg_groups (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_no            VARCHAR(16) NOT NULL UNIQUE,
    name                VARCHAR(120) NOT NULL,
    description         TEXT,
    purpose             VARCHAR(300),
    category            VARCHAR(40) NOT NULL DEFAULT 'community',
    group_type          VARCHAR(12) NOT NULL DEFAULT 'target' CHECK (group_type IN ('target', 'rotational')),
    status              VARCHAR(12) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'suspended', 'closing', 'closed')),
    tier                VARCHAR(10) NOT NULL DEFAULT 'free' CHECK (tier IN ('free', 'premium')),
    is_test             BOOLEAN NOT NULL DEFAULT TRUE,          -- test-fund groups never touch real wallets or the real position
    creator_id          UUID NOT NULL REFERENCES users(id),
    member_limit        INTEGER NOT NULL DEFAULT 50 CHECK (member_limit BETWEEN 2 AND 1000),
    amount_visibility   VARCHAR(10) NOT NULL DEFAULT 'officers' CHECK (amount_visibility IN ('members', 'officers')),
    exit_policy_text    TEXT,                                   -- exit, refund and outstanding-obligation terms, accepted before joining
    exit_charge_bps     INTEGER NOT NULL DEFAULT 0 CHECK (exit_charge_bps BETWEEN 0 AND 2000),
    terms_version       INTEGER NOT NULL DEFAULT 1,
    activated_at        TIMESTAMPTZ,
    first_contribution_at TIMESTAMPTZ,
    closed_at           TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mg_groups_status ON mg_groups (status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_mg_groups_creator ON mg_groups (creator_id);

CREATE TABLE IF NOT EXISTS mg_members (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id    UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    user_id     UUID NOT NULL REFERENCES users(id),
    role        VARCHAR(10) NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'officer', 'member')),
    status      VARCHAR(10) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'left', 'removed')),
    credit_kobo BIGINT NOT NULL DEFAULT 0 CHECK (credit_kobo >= 0),     -- extra money carried to the next cycle
    auto_pay    BOOLEAN NOT NULL DEFAULT FALSE,                          -- optional, off by default
    joined_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    left_at     TIMESTAMPTZ,
    UNIQUE (group_id, user_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mg_one_admin ON mg_members (group_id) WHERE role = 'admin' AND status IN ('active', 'suspended');
CREATE INDEX IF NOT EXISTS ix_mg_members_user ON mg_members (user_id);

CREATE TABLE IF NOT EXISTS mg_invites (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id        UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    token_hash      VARCHAR(64) NOT NULL UNIQUE,                         -- only the hash is stored; the link carries the token
    kind            VARCHAR(8) NOT NULL CHECK (kind IN ('link', 'user')),
    invitee_user_id UUID REFERENCES users(id) ON DELETE CASCADE,
    invitee_phone   VARCHAR(20),
    created_by      UUID NOT NULL REFERENCES users(id),
    expires_at      TIMESTAMPTZ NOT NULL,
    max_uses        INTEGER NOT NULL DEFAULT 1 CHECK (max_uses >= 1),
    uses            INTEGER NOT NULL DEFAULT 0,
    revoked_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mg_invites_group ON mg_invites (group_id);

CREATE TABLE IF NOT EXISTS mg_terms_acceptances (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id        UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    user_id         UUID NOT NULL REFERENCES users(id),
    terms_version   INTEGER NOT NULL,
    terms_digest    VARCHAR(64) NOT NULL,                                -- hash of the exact terms shown (plan + exit policy + rules)
    accepted_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (group_id, user_id, terms_version)
);

-- ── contribution plan, cycles, obligations ───────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS mg_plans (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id        UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    status          VARCHAR(12) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'completed', 'cancelled')),
    amount_kobo     BIGINT NOT NULL CHECK (amount_kobo > 0),
    frequency       VARCHAR(8) NOT NULL CHECK (frequency IN ('daily', 'weekly', 'monthly')),
    start_date      DATE NOT NULL,
    cycles_count    INTEGER NOT NULL CHECK (cycles_count BETWEEN 1 AND 800),
    end_date        DATE NOT NULL,
    target_kobo     BIGINT NOT NULL CHECK (target_kobo > 0),
    grace_days      INTEGER NOT NULL DEFAULT 0 CHECK (grace_days BETWEEN 0 AND 60),
    allow_partial   BOOLEAN NOT NULL DEFAULT FALSE,
    allow_overpay   BOOLEAN NOT NULL DEFAULT TRUE,
    created_by      UUID NOT NULL REFERENCES users(id),
    activated_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mg_plan_one_active ON mg_plans (group_id) WHERE status = 'active';
CREATE UNIQUE INDEX IF NOT EXISTS ux_mg_plan_one_draft ON mg_plans (group_id) WHERE status = 'draft';

CREATE TABLE IF NOT EXISTS mg_plan_changes (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id            UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    plan_id             UUID NOT NULL REFERENCES mg_plans(id) ON DELETE CASCADE,
    proposed_by         UUID NOT NULL REFERENCES users(id),
    proposal            JSONB NOT NULL,                                   -- e.g. {"amount_kobo": 700000}
    effective_cycle_no  INTEGER NOT NULL,                                 -- never retroactive: always a future cycle
    reason              TEXT NOT NULL,
    status              VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'applied', 'rejected', 'cancelled')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at          TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS mg_plan_change_approvals (
    change_id   UUID NOT NULL REFERENCES mg_plan_changes(id) ON DELETE CASCADE,
    approver_id UUID NOT NULL REFERENCES users(id),
    decision    VARCHAR(8) NOT NULL CHECK (decision IN ('approve', 'reject')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (change_id, approver_id)
);

CREATE TABLE IF NOT EXISTS mg_cycles (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id         UUID NOT NULL REFERENCES mg_plans(id) ON DELETE CASCADE,
    group_id        UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    cycle_no        INTEGER NOT NULL CHECK (cycle_no >= 1),
    due_date        DATE NOT NULL,
    grace_end_date  DATE NOT NULL,
    amount_kobo     BIGINT NOT NULL CHECK (amount_kobo > 0),
    UNIQUE (plan_id, cycle_no)
);
CREATE INDEX IF NOT EXISTS ix_mg_cycles_group_due ON mg_cycles (group_id, due_date);

CREATE TABLE IF NOT EXISTS mg_obligations (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cycle_id    UUID NOT NULL REFERENCES mg_cycles(id) ON DELETE CASCADE,
    group_id    UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    member_id   UUID NOT NULL REFERENCES mg_members(id) ON DELETE CASCADE,
    user_id     UUID NOT NULL REFERENCES users(id),
    due_kobo    BIGINT NOT NULL CHECK (due_kobo > 0),
    paid_kobo   BIGINT NOT NULL DEFAULT 0 CHECK (paid_kobo >= 0),
    status      VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'partial', 'paid', 'overdue')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (cycle_id, member_id),
    CHECK (paid_kobo <= due_kobo)
);
CREATE INDEX IF NOT EXISTS ix_mg_obl_group_status ON mg_obligations (group_id, status);
CREATE INDEX IF NOT EXISTS ix_mg_obl_user ON mg_obligations (user_id, status);

-- ── payments and each group's own money book ─────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS mg_payments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id        UUID NOT NULL REFERENCES mg_groups(id),
    member_id       UUID NOT NULL REFERENCES mg_members(id),
    user_id         UUID NOT NULL REFERENCES users(id),
    plan_id         UUID REFERENCES mg_plans(id),
    amount_kobo     BIGINT NOT NULL CHECK (amount_kobo > 0),            -- what reaches the group
    fee_kobo        BIGINT NOT NULL DEFAULT 0 CHECK (fee_kobo >= 0),    -- disclosed charge, kept apart from group money
    wallet_debit_kobo BIGINT NOT NULL CHECK (wallet_debit_kobo > 0),    -- what left the wallet (amount + fee when the fee is on top)
    applied_kobo    BIGINT NOT NULL DEFAULT 0,
    carried_kobo    BIGINT NOT NULL DEFAULT 0,
    status          VARCHAR(10) NOT NULL DEFAULT 'completed' CHECK (status IN ('completed', 'reversed')),
    reference       VARCHAR(100) NOT NULL UNIQUE,
    idempotency_key VARCHAR(120),
    is_test         BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mg_payment_idem ON mg_payments (user_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_mg_payments_group ON mg_payments (group_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_mg_payments_user ON mg_payments (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS mg_payment_allocations (
    payment_id      UUID NOT NULL REFERENCES mg_payments(id) ON DELETE CASCADE,
    obligation_id   UUID NOT NULL REFERENCES mg_obligations(id) ON DELETE CASCADE,
    amount_kobo     BIGINT NOT NULL CHECK (amount_kobo > 0),
    PRIMARY KEY (payment_id, obligation_id)
);

CREATE TABLE IF NOT EXISTS mg_journal (
    id              BIGSERIAL PRIMARY KEY,
    group_id        UUID NOT NULL REFERENCES mg_groups(id),
    member_user_id  UUID REFERENCES users(id),                           -- whose money, when it is a member's
    entry_type      VARCHAR(24) NOT NULL CHECK (entry_type IN (
        'contribution', 'contribution_reversal',
        'withdrawal_net', 'withdrawal_fee', 'refund_net', 'refund_fee', 'exit_net', 'exit_fee',
        'distribution_net', 'distribution_fee', 'rotation_net', 'rotation_fee',
        'payout_reversal', 'adjustment')),
    delta_kobo      BIGINT NOT NULL CHECK (delta_kobo <> 0),
    balance_after   BIGINT NOT NULL CHECK (balance_after >= 0),          -- a group can never go below zero
    reference       VARCHAR(100) NOT NULL,
    payment_id      UUID REFERENCES mg_payments(id),
    withdrawal_id   UUID,
    reverses_id     BIGINT REFERENCES mg_journal(id),
    note            TEXT,
    actor_id        UUID REFERENCES users(id),
    is_test         BOOLEAN NOT NULL DEFAULT TRUE,
    effective_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (group_id, reference, entry_type)                              -- the same event can never be booked twice
);
CREATE INDEX IF NOT EXISTS ix_mg_journal_group ON mg_journal (group_id, id);
CREATE INDEX IF NOT EXISTS ix_mg_journal_member ON mg_journal (group_id, member_user_id);

-- Finance corrections: a controlled adjustment entry (second approval when significant), never an edit.
CREATE TABLE IF NOT EXISTS mg_adjustments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id        UUID NOT NULL REFERENCES mg_groups(id),
    member_user_id  UUID REFERENCES users(id),
    delta_kobo      BIGINT NOT NULL CHECK (delta_kobo <> 0),
    reason          TEXT NOT NULL,
    significant     BOOLEAN NOT NULL DEFAULT FALSE,
    status          VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    created_by      UUID NOT NULL REFERENCES users(id),
    decided_by      UUID REFERENCES users(id),
    decision_reason TEXT,
    journal_id      BIGINT REFERENCES mg_journal(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at      TIMESTAMPTZ,
    CHECK (decided_by IS NULL OR decided_by <> created_by)                -- nobody approves their own correction
);

-- ── bank accounts money can be paid to ───────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS mg_beneficiaries (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id            UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    kind                VARCHAR(16) NOT NULL CHECK (kind IN ('group_account', 'officer_account', 'member_account')),
    owner_user_id       UUID REFERENCES users(id),                        -- the officer or member whose personal account it is
    bank_code           VARCHAR(12) NOT NULL,
    bank_name           VARCHAR(120) NOT NULL,
    account_number      VARCHAR(20) NOT NULL,
    account_name        VARCHAR(200) NOT NULL,
    name_match          BOOLEAN NOT NULL DEFAULT FALSE,                    -- the bank's name matched the group's or the owner's verified name
    status              VARCHAR(30) NOT NULL DEFAULT 'pending_review' CHECK (status IN (
        'pending_review', 'pending_second_approval', 'cooling', 'active', 'rejected', 'retired')),
    usable_after        TIMESTAMPTZ,                                       -- waiting period after the account is approved or changed
    documents           JSONB NOT NULL DEFAULT '[]'::jsonb,
    submitted_by        UUID NOT NULL REFERENCES users(id),
    verified_by         UUID REFERENCES users(id),
    second_approved_by  UUID REFERENCES users(id),
    review_note         TEXT,
    replaces_id         UUID REFERENCES mg_beneficiaries(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (second_approved_by IS NULL OR second_approved_by <> verified_by)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mg_benef_account ON mg_beneficiaries (group_id, bank_code, account_number)
    WHERE status NOT IN ('rejected', 'retired');

-- ── withdrawals (also refunds, exits, closure payouts and rotation payouts) ──────────────────────
CREATE TABLE IF NOT EXISTS mg_withdrawals (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ref_no                  VARCHAR(20) NOT NULL UNIQUE,
    group_id                UUID NOT NULL REFERENCES mg_groups(id),
    kind                    VARCHAR(12) NOT NULL DEFAULT 'withdrawal' CHECK (kind IN ('withdrawal', 'refund', 'exit', 'closure', 'rotation')),
    status                  VARCHAR(30) NOT NULL DEFAULT 'pending_group_approval' CHECK (status IN (
        'pending_group_approval', 'awaiting_monieking_approval', 'approved', 'claimed', 'processing',
        'paid_awaiting_confirmation', 'confirmed', 'disputed', 'rejected', 'cancelled')),
    amount_kobo             BIGINT NOT NULL CHECK (amount_kobo > 0),        -- gross
    fee_bps                 INTEGER NOT NULL DEFAULT 0,
    fee_kobo                BIGINT NOT NULL DEFAULT 0 CHECK (fee_kobo >= 0),
    net_kobo                BIGINT NOT NULL CHECK (net_kobo >= 0),
    purpose                 VARCHAR(300) NOT NULL,
    destination             VARCHAR(8) NOT NULL DEFAULT 'bank' CHECK (destination IN ('bank', 'wallet')),
    beneficiary_id          UUID REFERENCES mg_beneficiaries(id),
    member_user_id          UUID REFERENCES users(id),                      -- whose money it is, for refunds, exits and closure payouts
    reason_code             VARCHAR(30),                                    -- e.g. platform_error, cap_overflow (can exempt the charge when management allows)
    calc                    JSONB NOT NULL DEFAULT '{}'::jsonb,             -- the transparent calculation shown before approval
    supporting              JSONB NOT NULL DEFAULT '[]'::jsonb,
    requested_by            UUID NOT NULL REFERENCES users(id),
    round                   INTEGER NOT NULL DEFAULT 1,                     -- bumps when the request is edited, so approvals start again
    group_approvals_required INTEGER NOT NULL DEFAULT 2,
    directors_required      INTEGER NOT NULL DEFAULT 1,
    exception_status        VARCHAR(10) NOT NULL DEFAULT 'none' CHECK (exception_status IN ('none', 'pending', 'approved', 'rejected')),
    claimed_by              UUID REFERENCES users(id),
    claimed_at              TIMESTAMPTZ,
    transfer_initiator_id   UUID REFERENCES users(id),                      -- the director who started the bank transfer
    transfer_approver_id    UUID REFERENCES users(id),                      -- the second director who approved it at the bank
    marked_paid_by          UUID REFERENCES users(id),
    paid_at                 TIMESTAMPTZ,
    bank_reference          VARCHAR(120),
    payment_details         TEXT,
    proof_ref               TEXT,
    confirmed_by            UUID REFERENCES users(id),
    confirmed_at            TIMESTAMPTZ,
    closed_reason           TEXT,
    is_test                 BOOLEAN NOT NULL DEFAULT TRUE,
    idempotency_key         VARCHAR(120),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (fee_kobo + net_kobo = amount_kobo),
    CHECK (transfer_initiator_id IS NULL OR transfer_approver_id IS NULL OR transfer_initiator_id <> transfer_approver_id),
    CHECK (status NOT IN ('paid_awaiting_confirmation', 'confirmed') OR paid_at IS NOT NULL),
    CHECK (destination = 'wallet' OR status NOT IN ('paid_awaiting_confirmation', 'confirmed')
           OR (bank_reference IS NOT NULL AND proof_ref IS NOT NULL))     -- no bank payment is "paid" without a reference and a receipt
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mg_wd_idem ON mg_withdrawals (requested_by, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_mg_wd_bank_ref ON mg_withdrawals (bank_reference) WHERE bank_reference IS NOT NULL AND NOT is_test;
CREATE INDEX IF NOT EXISTS ix_mg_wd_group ON mg_withdrawals (group_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_mg_wd_status ON mg_withdrawals (status, created_at);

CREATE TABLE IF NOT EXISTS mg_withdrawal_approvals (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    withdrawal_id   UUID NOT NULL REFERENCES mg_withdrawals(id) ON DELETE CASCADE,
    stage           VARCHAR(8) NOT NULL CHECK (stage IN ('group', 'director')),
    round           INTEGER NOT NULL DEFAULT 1,
    approver_id     UUID NOT NULL REFERENCES users(id),
    decision        VARCHAR(8) NOT NULL CHECK (decision IN ('approve', 'reject')),
    reason          TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (withdrawal_id, stage, round, approver_id)                    -- one vote each, the same person can never vote twice
);

CREATE TABLE IF NOT EXISTS mg_withdrawal_events (
    id              BIGSERIAL PRIMARY KEY,
    withdrawal_id   UUID NOT NULL REFERENCES mg_withdrawals(id) ON DELETE CASCADE,
    action          VARCHAR(40) NOT NULL,
    actor_id        UUID REFERENCES users(id),
    data            JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mg_wd_events ON mg_withdrawal_events (withdrawal_id, id);

CREATE TABLE IF NOT EXISTS mg_reassignments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    withdrawal_id   UUID NOT NULL REFERENCES mg_withdrawals(id) ON DELETE CASCADE,
    from_user_id    UUID NOT NULL REFERENCES users(id),
    to_user_id      UUID NOT NULL REFERENCES users(id),
    authorized_by   UUID NOT NULL REFERENCES users(id),
    reason          TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS mg_limit_exceptions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    withdrawal_id       UUID NOT NULL REFERENCES mg_withdrawals(id) ON DELETE CASCADE,
    limit_kind          VARCHAR(20) NOT NULL DEFAULT 'daily_limit',
    limit_kobo          BIGINT NOT NULL,                                 -- the limit in force when it was requested
    total_requested_kobo BIGINT NOT NULL,                                -- what the day would add up to
    reason              TEXT,
    status              VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    decided_by          UUID REFERENCES users(id),
    decided_at          TIMESTAMPTZ,
    decision_reason     TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS mg_disputes (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    withdrawal_id   UUID NOT NULL REFERENCES mg_withdrawals(id) ON DELETE CASCADE,
    raised_by       UUID NOT NULL REFERENCES users(id),
    reason          TEXT NOT NULL,
    status          VARCHAR(24) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'dismissed', 'transfer_failed')),
    resolution_note TEXT,
    resolved_by     UUID REFERENCES users(id),
    resolved_at     TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ── freezes and fraud flags ──────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS mg_freezes (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id             UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    scope                VARCHAR(12) NOT NULL DEFAULT 'withdrawals' CHECK (scope IN ('withdrawals', 'all')),
    reason               TEXT NOT NULL,
    evidence             TEXT,
    actions_taken        TEXT,
    started_by           UUID NOT NULL REFERENCES users(id),
    started_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    investigation_due_at TIMESTAMPTZ NOT NULL,
    last_update_sent_at  TIMESTAMPTZ,
    lifted_by            UUID REFERENCES users(id),
    lifted_at            TIMESTAMPTZ,
    lift_reason          TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mg_freeze_one_open ON mg_freezes (group_id) WHERE lifted_at IS NULL;

CREATE TABLE IF NOT EXISTS mg_flags (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id    UUID REFERENCES mg_groups(id) ON DELETE CASCADE,
    kind        VARCHAR(40) NOT NULL,
    detail      JSONB NOT NULL DEFAULT '{}'::jsonb,
    status      VARCHAR(10) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'reviewed')),
    reviewed_by UUID REFERENCES users(id),
    reviewed_at TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mg_flags_open ON mg_flags (status, created_at DESC);

-- ── where the real money sits: Monnify, in transit, the Cooperative bank ─────────────────────────
-- Every event posts balanced lines: assets (money we hold) always equal liabilities (what we owe).
--   monnify_group  group money still inside the Monnify account        (asset)
--   in_transit     money sent between Monnify and the bank, not yet arrived (asset)
--   coop_bank      expected Cooperative bank balance for group money   (asset)
--   group_pools    what we owe the groups                              (liability)
--   fees_payable   withdrawal charges held in the bank that belong to MonieKing (liability)
CREATE TABLE IF NOT EXISTS mg_treasury_journal (
    id          BIGSERIAL PRIMARY KEY,
    entry_id    UUID NOT NULL,
    event       VARCHAR(30) NOT NULL,
    bucket      VARCHAR(16) NOT NULL CHECK (bucket IN ('monnify_group', 'in_transit', 'coop_bank', 'group_pools', 'fees_payable')),
    side        VARCHAR(9) NOT NULL CHECK (side IN ('asset', 'liability')),
    delta_kobo  BIGINT NOT NULL CHECK (delta_kobo <> 0),
    group_id    UUID REFERENCES mg_groups(id),
    ref_type    VARCHAR(24),
    ref_id      VARCHAR(80),
    is_test     BOOLEAN NOT NULL DEFAULT TRUE,
    actor_id    UUID REFERENCES users(id),
    note        TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mg_treasury_bucket ON mg_treasury_journal (is_test, bucket);
CREATE INDEX IF NOT EXISTS ix_mg_treasury_entry ON mg_treasury_journal (entry_id);

CREATE TABLE IF NOT EXISTS mg_sweeps (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    direction       VARCHAR(10) NOT NULL DEFAULT 'to_bank' CHECK (direction IN ('to_bank', 'to_monnify')),
    amount_kobo     BIGINT NOT NULL CHECK (amount_kobo > 0),
    transfer_date   DATE NOT NULL,
    reference       VARCHAR(120) NOT NULL,
    proof_ref       TEXT NOT NULL,
    status          VARCHAR(10) NOT NULL DEFAULT 'in_transit' CHECK (status IN ('in_transit', 'received', 'failed')),
    note            TEXT,
    recorded_by     UUID NOT NULL REFERENCES users(id),
    confirmed_by    UUID REFERENCES users(id),
    confirmed_at    TIMESTAMPTZ,
    is_test         BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (confirmed_by IS NULL OR confirmed_by <> recorded_by)           -- a second person confirms the money arrived
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mg_sweep_ref ON mg_sweeps (reference) WHERE NOT is_test;

CREATE TABLE IF NOT EXISTS mg_bank_recons (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    as_of           DATE NOT NULL,
    expected_kobo   BIGINT NOT NULL,
    actual_kobo     BIGINT NOT NULL,
    difference_kobo BIGINT NOT NULL,
    note            TEXT,
    recorded_by     UUID NOT NULL REFERENCES users(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ── MonieKing's own income (kept apart from group money) ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS mg_fee_ledger (
    id              BIGSERIAL PRIMARY KEY,
    kind            VARCHAR(20) NOT NULL CHECK (kind IN ('withdrawal_fee', 'subscription', 'sms', 'contribution_fee')),
    amount_kobo     BIGINT NOT NULL CHECK (amount_kobo <> 0),             -- a reversal is a negative row
    group_id        UUID REFERENCES mg_groups(id),
    user_id         UUID REFERENCES users(id),
    source_type     VARCHAR(24),
    source_id       VARCHAR(80),
    settle_required BOOLEAN NOT NULL DEFAULT FALSE,                       -- withdrawal charges stay in the bank until settled to MonieKing
    reference       VARCHAR(100) NOT NULL UNIQUE,
    is_test         BOOLEAN NOT NULL DEFAULT TRUE,
    note            TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mg_fee_kind ON mg_fee_ledger (kind, created_at);

CREATE TABLE IF NOT EXISTS mg_fee_settlements (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    period_label    VARCHAR(40) NOT NULL,
    amount_kobo     BIGINT NOT NULL CHECK (amount_kobo > 0),
    reference       VARCHAR(120) NOT NULL,
    proof_ref       TEXT NOT NULL,
    transferred_by  UUID NOT NULL REFERENCES users(id),
    approved_by     UUID NOT NULL REFERENCES users(id),
    is_test         BOOLEAN NOT NULL DEFAULT TRUE,
    note            TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (approved_by <> transferred_by)
);
CREATE TABLE IF NOT EXISTS mg_fee_settlement_items (
    fee_id          BIGINT PRIMARY KEY REFERENCES mg_fee_ledger(id),      -- a charge can be settled only once
    settlement_id   UUID NOT NULL REFERENCES mg_fee_settlements(id) ON DELETE CASCADE
);

-- ── subscriptions, SMS, rotation, closing, idempotency ───────────────────────────────────────────
CREATE TABLE IF NOT EXISTS mg_subscriptions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id        UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    tier            VARCHAR(10) NOT NULL CHECK (tier IN ('free', 'premium')),
    status          VARCHAR(10) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'expired', 'cancelled')),
    starts_on       DATE NOT NULL,
    ends_on         DATE,
    price_kobo      BIGINT NOT NULL DEFAULT 0,
    paid_by         UUID REFERENCES users(id),
    payment_reference VARCHAR(100),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mg_subs_group ON mg_subscriptions (group_id, created_at DESC);

CREATE TABLE IF NOT EXISTS mg_sms_prefs (
    user_id         UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    enabled         BOOLEAN NOT NULL DEFAULT FALSE,                       -- nobody is charged until they opt in
    fee_shown_kobo  BIGINT,
    consented_at    TIMESTAMPTZ,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS mg_sms_charges (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL REFERENCES users(id),
    group_id    UUID REFERENCES mg_groups(id),
    segments    INTEGER NOT NULL DEFAULT 1,
    fee_kobo    BIGINT NOT NULL,
    reference   VARCHAR(100) NOT NULL UNIQUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Rotational groups: the data structure exists now, the feature stays switched off until management enables it.
CREATE TABLE IF NOT EXISTS mg_rotation_slots (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_id            UUID NOT NULL REFERENCES mg_groups(id) ON DELETE CASCADE,
    member_id           UUID NOT NULL REFERENCES mg_members(id),
    position            INTEGER NOT NULL CHECK (position >= 1),
    scheduled_for       DATE,
    status              VARCHAR(12) NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'eligible', 'paid', 'skipped')),
    payout_withdrawal_id UUID REFERENCES mg_withdrawals(id),
    UNIQUE (group_id, position),
    UNIQUE (group_id, member_id)
);

CREATE TABLE IF NOT EXISTS mg_day_closings (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    closing_date    DATE NOT NULL,
    is_test         BOOLEAN NOT NULL DEFAULT FALSE,
    snapshot        JSONB NOT NULL,
    closed_by       UUID REFERENCES users(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (closing_date, is_test)
);

CREATE TABLE IF NOT EXISTS mg_audit (
    id          BIGSERIAL PRIMARY KEY,
    group_id    UUID REFERENCES mg_groups(id),
    action      VARCHAR(60) NOT NULL,
    actor_id    UUID REFERENCES users(id),
    data        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mg_audit_group ON mg_audit (group_id, id DESC);

CREATE TABLE IF NOT EXISTS mg_idempotency (
    key         VARCHAR(120) NOT NULL,
    user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    endpoint    VARCHAR(120) NOT NULL,
    response    JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (key, user_id)
);

-- ── immutability: these books can never be edited or deleted ─────────────────────────────────────
CREATE OR REPLACE FUNCTION mg_block_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['mg_journal', 'mg_treasury_journal', 'mg_fee_ledger', 'mg_audit',
                             'mg_withdrawal_events', 'mg_withdrawal_approvals', 'mg_setting_changes', 'mg_fee_settlement_items']
    LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS %I ON %I', t || '_immutable', t);
        EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION mg_block_mutation()', t || '_immutable', t);
    END LOOP;
END
$$;

-- ── lock the public API (same rule as migration 061) ─────────────────────────────────────────────
DO $$
DECLARE r record;
BEGIN
    FOR r IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
              WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname LIKE 'mg\_%'
    LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', r.relname);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon', r.relname);
        END IF;
    END LOOP;
END
$$;
