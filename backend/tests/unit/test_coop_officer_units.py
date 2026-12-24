"""Officer-managed cooperative: the pure rules (no database)."""
from types import SimpleNamespace as NS

from app.coop import acting, service, sms


def member(officer=True, accrued=0):
    return NS(joined_by_officer_id="o1" if officer else None, sms_accrued_kobo=accrued)


def user(nin=False, manual=True, logins=0, locked=None):
    return NS(nin_linked=nin, is_manual_customer=manual, managing_officer_id="o1" if manual else None,
              self_login_count=logins, officer_edit_locked_at=locked)


def test_unverified_officer_joined_member_is_restricted():
    assert service.is_restricted(member(), user(nin=False))


def test_verified_or_self_joined_members_are_not_restricted():
    assert not service.is_restricted(member(), user(nin=True))
    assert not service.is_restricted(member(officer=False), user(nin=False))


def test_sms_fee_piles_up_until_the_customer_signs_in_then_comes_from_their_wallet():
    assert not sms.pays_from_wallet(user(manual=True, logins=0))
    assert sms.pays_from_wallet(user(manual=True, logins=1))
    assert sms.pays_from_wallet(user(manual=False, logins=0))     # a normal customer always pays from their wallet


def test_sms_taken_off_a_payout_always_leaves_something_to_pay():
    assert service.sms_part(member(accrued=500), 10_000) == 500
    assert service.sms_part(member(accrued=500), 300) == 299
    assert service.sms_part(member(accrued=0), 10_000) == 0
    assert service.sms_part(member(accrued=500), 1) == 0


def test_alert_text_is_one_short_message():
    t = sms.short("A very long body " * 30)
    assert t.startswith("MonieKing Coop: ") and len(t) <= sms.MAX_CHARS


def test_officer_edit_lock():
    assert not acting.is_locked(user())
    assert acting.is_locked(user(locked="2026-12-17"))
    assert acting.SELF_LOGINS_TO_LOCK == 5


def test_presence_attestation_rules():
    assert acting.PRESENT_HEADER == "x-customer-present"
    assert "/coop/contributions" in acting.NO_PRESENCE_NEEDED and "/coop/sms" in acting.NO_PRESENCE_NEEDED
    assert "/coop/join" not in acting.NO_PRESENCE_NEEDED and "/coop/withdrawals" not in acting.NO_PRESENCE_NEEDED


def _u(role="customer", zone="z1", manual=False, link=None, deleted=None):
    from app.models.user import UserRole
    return NS(role=UserRole.CUSTOMER if role == "customer" else UserRole.OFFICER, zone_id=zone, is_manual_customer=manual,
              coop_officer_id=link, deleted_at=deleted, id="c1")


def test_officer_covers_registered_customers_and_ones_she_was_added_to_help_but_only_in_her_zone():
    officer = NS(id="o1", zone_id="z1")
    assert acting.can_manage(officer, _u(manual=True))
    assert acting.can_manage(officer, _u(manual=False, link="o1"))
    assert not acting.can_manage(officer, _u(manual=False))                  # signed up on their own, not added
    assert not acting.can_manage(officer, _u(manual=False, link="o2"))       # another officer's
    assert not acting.can_manage(officer, _u(manual=True, zone="z2"))        # other zone
    assert not acting.can_manage(officer, _u(manual=True, deleted="x"))
    assert not acting.can_manage(NS(id="o1", zone_id=None), _u(manual=True))


def test_loans_guarantees_stay_with_customers_who_have_their_own_account():
    assert acting.own_account_blocked("/api/v1/coop/loans", "POST")
    assert acting.own_account_blocked("/api/v1/coop/loans/abc/accept", "POST")
    assert acting.own_account_blocked("/api/v1/coop/invites/abc/sign", "POST")
    assert acting.own_account_blocked("/api/v1/coop/pool", "PUT")
    assert not acting.own_account_blocked("/api/v1/coop/loans/abc/repay", "POST")   # paying a loan back is just paying in
    assert not acting.own_account_blocked("/api/v1/coop/loans", "GET")
    assert not acting.own_account_blocked("/api/v1/coop/join", "POST")
