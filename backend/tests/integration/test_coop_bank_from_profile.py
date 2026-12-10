"""The "Use the account on my profile" button must work for every profile that has an account number.

It used to answer "Your MonieKing profile has no bank account yet" when the profile kept the bank name and number but not the bank code
or the account name (older sign-ups), even though the button was showing that very account.
"""
import asyncio

import pytest

from tests.integration import groups_world as GW

pytestmark = pytest.mark.skipif(not GW.ENABLED, reason="set TEST_DATABASE_URL to a throwaway database whose name contains 'test'")

BANKS = [{"name": "Guaranty Trust Bank", "code": "058"}, {"name": "Access Bank", "code": "044"}, {"name": "Zenith Bank", "code": "057"}]


def run(coro):
    return asyncio.run(coro)


async def _fake_lookup(acct, code):
    assert (acct, code) == ("0123456789", "058")
    return "ADA OKAFOR"


def test_profile_missing_code_or_name_still_works():
    async def go():
        from app.coop import bank
        from app.coop.errors import CoopError
        from app.coop.models import CoopMember
        w = await GW.build()
        u = w.users["ada"]
        u.full_name = "Ada Okafor"
        m = CoopMember(user_id=u.id, card_no="MK-C 0001", status="active")
        w.db.add(m); await w.db.flush()

        # 1. complete profile: used as it is, no lookup needed
        u.bank_name, u.bank_code, u.account_number, u.account_name = "GTBank", "058", "0123456789", "ADA OKAFOR"
        row = await bank.from_profile(w.db, m, u)
        assert (row.bank_code, row.account_number, row.account_name, row.name_match) == ("058", "0123456789", "ADA OKAFOR", True)

        # 2. the bank CODE and the account NAME were never stored: found from the bank list and the bank's lookup
        u.bank_name, u.bank_code, u.account_name = "Guaranty Trust Bank", None, None
        row = await bank.from_profile(w.db, m, u, resolver=_fake_lookup, banks=BANKS)
        assert (row.bank_code, row.account_name, row.name_match) == ("058", "ADA OKAFOR", True)

        # 3. a differently spelled bank name still finds its code
        u.bank_name, u.bank_code = "GUARANTY TRUST BANK PLC", ""
        assert (await bank.from_profile(w.db, m, u, resolver=_fake_lookup, banks=BANKS)).bank_code == "058"

        # 4. a bank the list cannot identify gives a clear instruction, not "no bank account"
        u.bank_name = "Some Unknown Place"
        with pytest.raises(CoopError) as e:
            await bank.from_profile(w.db, m, u, resolver=_fake_lookup, banks=BANKS)
        assert "which bank" in str(e.value.detail if hasattr(e.value, "detail") else e.value)

        # 5. an invalid number is reported as that
        u.bank_name, u.account_number = "Access Bank", "123"
        with pytest.raises(CoopError) as e:
            await bank.from_profile(w.db, m, u, resolver=_fake_lookup, banks=BANKS)
        assert "10-digit" in str(e.value.detail if hasattr(e.value, "detail") else e.value)
        await w.db.rollback()
    run(go())
