# MonieKing Groups

Group contributions run by **MonieKing Cooperative** on **MonieKing's** platform. Members create a group, agree a contribution plan, pay from their wallets,
and take money out only through a controlled, evidenced, multi-person approval process. The application **never moves real bank money**: people do that
outside the app, and the app records the evidence.

## 1. What is built

| Area | What it does |
|---|---|
| Groups | Create, draft → active → closing → closed. One admin, at least two officers, staff cannot hold roles. Identity (NIN/BVN) required to create. |
| Terms | Exit/refund terms, charges and the plan are shown before joining. Joining stores the exact terms fingerprint the person accepted. |
| Plan | One active plan per group: amount, frequency, cycles, target, grace days, part payments, extra-money carry. Consistency check warns before activation. Locked after activation: changes need officer approval and start from the next cycle only. |
| Payments | Wallet debit, oldest-first allocation, balance cap, idempotency key, duplicate guard, optional disclosed contribution charge kept apart from group money. Failed payments record nothing. |
| Group ledger | `mg_journal`, append-only (database trigger). Corrections are reversals or controlled adjustments. |
| Withdrawals | Request → officer approvals → director approval(s) → claim → bank transfer outside the app → record with reference + receipt + two bank directors → group confirms or disputes. Also used for refunds, exits and closure payouts. |
| Controls | Daily limit + exceptions, first-withdrawal wait, verified payout accounts with waiting period and officer objection, split guard, freeze, reassignment, finance roles, second approval for large corrections. |
| Treasury | `mg_treasury_journal`: Monnify / in transit / Cooperative bank / owed to groups / owed to MonieKing. Every event balances. Position, bank check, fee settlement, day close. |
| Income | `mg_fee_ledger`: Premium subscriptions, withdrawal charges, SMS, contribution charges. Reported separately; never mixed with group money. |
| Accounting center | Group money held in Monnify is added to what MonieKing must hold (so group money is never mistaken for profit); Groups income appears as its own rows; Groups movements are classified in the money trail. |
| Notifications | In-app first. SMS only for members who opted in, with the fee shown first. |
| Rotation | Data model (`mg_rotation_slots`, group type) is built. **Switched off** (`rotation_enabled`). The payout workflow is not built yet. |

## 2. The money model

```
member wallet (Monnify)  --pay-->  group ledger credit      Monnify holds the money (bucket monnify_group)
finance records the move --sweep-> Cooperative bank          in_transit, then coop_bank once a 2nd person confirms
director pays by bank outside the app, records reference + receipt   -> coop_bank falls by the NET amount
1% charge stays in the bank until settled monthly to MonieKing       -> fees_payable, then settled with proof
```

Invariant checked by `treasury.position()`: **money we hold = money we owe** (monnify_group + in_transit + coop_bank = group_pools + fees_payable), and
group_pools equals the sum of every group ledger. A failed check shows as an alert and as a failed day close.

## 3. Everything management can change (no code change): `GET/PUT /groups-admin/settings`

Every change is stored with old value, new value, reason, person and time (append-only). See `backend/app/groups/defs.py` for the list. The three options
the directors left open are settings, so either path is available:

| Setting | Options | Default |
|---|---|---|
| `director_approval_mode` | `threshold` (1 director up to the limit, 2 above, then claim) or `claim_only` | `threshold` |
| `refund_destination` | `bank`, `wallet` (needs money moved back into Monnify) or `member_choice` | `bank` |
| `fee_exempt_platform_error_refunds` | charge applies to every withdrawal, or refunds caused by a platform error are free | applies (no exemption) |

Other defaults are the agreed pilot values: 50 members, ₦2,000,000 group balance, 7-day first-withdrawal wait, 48 h new-account wait, ₦500,000 daily limit,
₦1,000,000 one-director limit, 1% charge, 7 grace days, 12 months unclaimed. `live_funds` is **off**: groups made now use test money.

## 4. Going live: checklist

1. Run `python run_migration_078.py` (new tables only, additive, safe to re-run). **Before** deploying the code.
2. Deploy backend and web. Celery beat picks up `groups-daily-run` (06:00 Nigeria time).
3. As a director: `POST /groups-admin/staff-roles` to give people `finance_officer`, `finance_supervisor`, `accountant`, `risk_officer` (directors or admins only).
4. Add the pilot customers: Director > More > Groups desk > **Pilot** tab (or `POST /groups-admin/pilot-users`). Pilot mode (`pilot_only`) is on, capped at 10 groups.
   While it is on, ONLY pilot testers (and anyone already in a group) see the Groups banner on the dashboard. Turning `pilot_only` off at go-live shows it to every customer.
5. Run the whole flow in test mode first (the Groups desk screen at `/director/groups`). When satisfied, a director sets `live_funds` to on (reason is recorded). Test groups stay test groups.
6. Confirm the real transfer routine: finance records Monnify → bank moves (`Money` tab), a different person confirms, and compares the real bank balance daily.

## 5. Not built / decisions still open

* Rotational payout workflow (order, eligibility, defaults). The data structure exists and the feature is off.
* Cooperative (savings/loans) money is **not** yet part of the accounting center's "should hold": needs a decision on where that money physically sits. Groups are.
* Officers cannot yet vote to replace an absent admin; MonieKing can step in as a last resort (`assign-admin`, evidence required).
* Real SMS reminders use the existing SMS provider; they are skipped for test groups.
* Per-request rate limiting uses the app's existing global limits; no Groups-specific limiter yet.
* Tax (VAT/stamp duty) is not applied; add it as a fee line only after the accountant's guidance.

## 6. Tests

* `tests/unit/test_groups_logic.py`: pure rules (fees, schedules, targets, allocation, approvals, fair sharing).
* `tests/integration/test_groups_*.py`: real Postgres and the real migration: whole lifecycle, every control, accounting center, HTTP access, scheduled run.
  Run with `TEST_DATABASE_URL=postgresql+asyncpg://…/monieking_test pytest tests/integration/test_groups_flow.py tests/integration/test_groups_rules.py tests/integration/test_groups_api.py`.
* `tests/unit/route_access.snapshot.json` was regenerated: it adds the Groups routes and two `phantom-airtime` director routes that were already in the repo but missing from the snapshot.


## Pilot practice tools (Director > More > Groups desk > Pilot tab)
- **Time travel**: moves the Groups clock forward (+1, 7, 14, 30, 90 days) and runs the daily job for the new date: amounts fall due, late marks, reminders, automatic payments. Only the date used for due dates moves; timestamps of real events stay real. Stored as the hidden setting `test_clock_offset_days`.
- **Clear all practice data**: type RESET. Removes every practice group and everything inside it. Keeps the rules and their history, staff roles, the pilot tester list and SMS choices.
- **Safety**: both refuse to run when real money is on or when any row anywhere is marked real (`is_test` false). The clear runs as a single statement with no CASCADE, so if anything outside Groups depended on these tables the database refuses and nothing is deleted. Test groups never send SMS and never touch wallets.
- Endpoints (director only): `GET /groups-admin/pilot-tools`, `POST /groups-admin/pilot-tools/advance`, `POST /groups-admin/pilot-tools/reset`.
- After a clear, notifications already sent to testers stay in their notification lists.
