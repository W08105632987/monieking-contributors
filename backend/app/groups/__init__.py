"""MonieKing Groups: group contributions run by MonieKing Cooperative on MonieKing's platform.

Layout
  defs.py / settings_store.py   every management-configurable rule, with a change history
  logic.py                      pure rules (fees, schedules, targets, approvals, allocation): no database
  models.py                     tables (source of truth for the DDL: supabase/migrations/078_monieking_groups.sql)
  ledger.py                     each group's append-only money book, and the treasury book (where the real money sits)
  staff.py                      finance roles and who may do what
  service.py                    groups, members, invitations, plans, cycles, payments
  withdrawals.py                the request -> approve -> claim -> pay -> confirm workflow (also refunds, exits, closure)
  beneficiaries.py              verified bank accounts money can be paid to
  treasury.py                   sweeps, fee settlements, bank reconciliation, the position
  admin.py                      freezes, exceptions, adjustments, subscriptions, SMS, reports
The application never moves real bank money. People do, outside the app, and the app records the evidence.
"""
