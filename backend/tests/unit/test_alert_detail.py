"""Alert detail pages: the plain-language guide, the actions on offer, and the proof-of-settlement rule."""
from types import SimpleNamespace as NS

from app.services import alert_detail as AD


def alert(key, category="health", detail=None):
    return NS(dedupe_key=key, category=category, detail=detail or {})


def test_known_alerts_get_their_own_explanation():
    assert "sharing one bank account" in AD.guide_for(alert("health:fraud"))["what"]
    assert AD.guide_for(alert("monnify-late-settlement", "provider"))["title"].startswith("Monnify payments")
    assert AD.guide_for(alert("sig:webhook_bad_signature:1.2.3.4", "security"))["title"].startswith("A fake payment notice")


def test_unknown_alerts_still_get_a_sensible_page():
    g = AD.guide_for(alert("something:new", "security"))
    assert g["what"] and g["why"] and g["do"]
    assert AD.guide_for(alert("x", "never-heard-of-it"))["title"] == "System alert"


def test_every_guide_is_complete():
    for k, g in list(AD.GUIDES.items()) + list(AD.CATEGORY_GUIDES.items()):
        assert g["title"] and g["what"] and g["why"] and g["do"], k


def test_settlement_alert_offers_recheck_and_confirm_others_offer_recheck_only():
    keys = [a["key"] for a in AD.actions_for(alert("monnify-late-settlement", "provider"))]
    assert keys == ["recheck_settlements", "confirm_settled"]
    assert [a["key"] for a in AD.actions_for(alert("health:fraud"))] == ["recheck"]
    assert AD.actions_for(alert("sig:lockout:x", "security")) == []


def test_only_a_settlement_date_from_monnify_counts_as_proof():
    assert AD._settle_evidence({"settlementDate": "2026-12-20 23:00:00"})
    assert AD._settle_evidence({"settledOn": "2026-12-20"})
    assert not AD._settle_evidence({"settlementAmount": 9500.0, "paymentStatus": "PAID"})   # an amount alone is not proof of payout
    assert not AD._settle_evidence({"settlementDate": None})
    assert not AD._settle_evidence({})
