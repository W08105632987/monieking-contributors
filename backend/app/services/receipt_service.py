"""
Universal receipt — builds structured, transaction-type-specific detail
for the full-page receipt (web) rather than relying on the free-text
`description` string alone, plus a short, reproducible verification
code printed on the receipt.

Deliberately NOT a dispatch over every possible SQLAlchemy model
scattered inline in the route handler — one function per known
related_entity_type, registered in a lookup table, so adding a new
transaction source later means adding one function here, not editing
a long if/elif chain.
"""
import hashlib
import uuid
from typing import Any, Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.wallet import WalletTransaction
from app.models.withdrawal import Withdrawal
from app.models.card import ContributionCard
from app.models.manual_service_request import ManualServiceRequest
from app.models.user import User


def build_verification_code(tx: WalletTransaction) -> str:
    """
    Deterministic, reproducible — not stored separately. Derived from
    immutable fields (reference, amount, created_at), so it can always
    be recomputed from the transaction row itself and never drifts out
    of sync with it. Not cryptographic proof of anything by itself;
    it's a basis for a future "verify this receipt" lookup, and signals
    deliberate anti-tamper intent the way a real bank receipt does.
    """
    raw = f"{tx.reference}:{tx.amount_kobo}:{tx.created_at.isoformat()}"
    digest = hashlib.sha256(raw.encode()).hexdigest().upper()
    return f"MK-{digest[:4]}-{digest[4:8]}-{digest[8:12]}"


async def _details_withdrawal(db: AsyncSession, entity_id: uuid.UUID) -> dict[str, Any]:
    row = await db.get(Withdrawal, entity_id)
    if not row:
        return {}
    return {
        "Bank":            row.bank_name,
        "Account number":  row.account_number,
        "Account name":    row.account_name,
        "Charge":          row.charge_kobo,
        "Net paid out":    row.net_payable_kobo,
        "Status":          row.status.value if hasattr(row.status, "value") else str(row.status),
    }


async def _details_contribution_card(db: AsyncSession, entity_id: uuid.UUID) -> dict[str, Any]:
    row = await db.get(ContributionCard, entity_id)
    if not row:
        return {}
    return {
        "Card number": row.card_number,
        "Card type":   row.card_type.value if hasattr(row.card_type, "value") else str(row.card_type),
    }


async def _details_manual_service_request(db: AsyncSession, entity_id: uuid.UUID) -> dict[str, Any]:
    row = await db.get(ManualServiceRequest, entity_id)
    if not row:
        return {}
    details: dict[str, Any] = {
        "Service category": row.service_category.replace("_", " ").title(),
        "Service type":      row.service_type.replace("_", " ").title(),
        "Status":            row.status.value if hasattr(row.status, "value") else str(row.status),
    }
    if row.claimed_by_id:
        worker = await db.get(User, row.claimed_by_id)
        if worker:
            details["Handled by"] = worker.full_name
    return details


async def _details_identity_service(db: AsyncSession, entity_id: uuid.UUID) -> dict[str, Any]:
    from app.models.identity_service import IdentityServiceRequest, IdentityService
    row = await db.get(IdentityServiceRequest, entity_id)
    if not row:
        return {}
    details: dict[str, Any] = {
        "Status": row.status.value if hasattr(row.status, "value") else str(row.status),
    }
    service = await db.get(IdentityService, row.service_id)
    if service:
        details["Service"] = service.name
    return details


async def _details_bill_payment(db: AsyncSession, entity_id: uuid.UUID) -> dict[str, Any]:
    from app.models.bill_payment import BillPaymentRequest, Biller
    row = await db.get(BillPaymentRequest, entity_id)
    if not row:
        return {}
    details: dict[str, Any] = {
        "Recipient/account": row.customer_reference,
        "Status":            row.status.value if hasattr(row.status, "value") else str(row.status),
    }
    if row.validated_account_name:
        details["Account name"] = row.validated_account_name
    if row.customer_address:
        details["Address"] = row.customer_address
    if row.token:
        details["Token"] = row.token
    if row.units:
        details["Units"] = f"{row.units} kWh"
    biller = await db.get(Biller, row.biller_id)
    if biller:
        details["Biller"] = biller.name
        details["Product"] = biller.product_name
    return details


async def _details_techhub_lookup(db: AsyncSession, entity_id: uuid.UUID) -> dict[str, Any]:
    from app.verification.models import VerificationLookup, lookup_no_blobs
    row = await db.get(VerificationLookup, entity_id, options=lookup_no_blobs())   # only kind and id are read
    if not row:
        return {}
    return {"Service": f"{row.kind.upper()} verification", "Reference": f"MK-VF-{row.id.hex[:12].upper()}"}


async def _details_techhub_slip(db: AsyncSession, entity_id: uuid.UUID) -> dict[str, Any]:
    from app.verification.models import VerificationSlip, VerificationLookup, lookup_no_blobs, slip_no_blobs
    row = await db.get(VerificationSlip, entity_id, options=slip_no_blobs())   # only tier and lookup_id are read
    if not row:
        return {}
    lookup = await db.get(VerificationLookup, row.lookup_id, options=lookup_no_blobs())   # only kind is read
    kind = lookup.kind.upper() if lookup else "ID"
    return {"Service": f"{kind} {row.tier.title()} slip"}


# Sources with no separate row to join — the transaction IS the record.
# Handled by returning {} and letting the receipt fall back to the
# transaction's own description/reference, not an error.
_NO_JOIN_NEEDED = {"wallet_funding", "sms_fee"}

_BUILDERS: dict[str, Callable[[AsyncSession, uuid.UUID], Awaitable[dict[str, Any]]]] = {
    "withdrawal":              _details_withdrawal,
    "contribution_card":       _details_contribution_card,
    "manual_service_request":  _details_manual_service_request,
    "identity_service":        _details_identity_service,
    "bill_payment":            _details_bill_payment,
    "techhub_lookup":          _details_techhub_lookup,
    "techhub_slip":            _details_techhub_slip,
}


async def build_receipt_details(db: AsyncSession, tx: WalletTransaction) -> dict[str, Any]:
    if not tx.related_entity_type:
        return {}
    if tx.related_entity_type in _NO_JOIN_NEEDED:
        return {}
    builder = _BUILDERS.get(tx.related_entity_type)
    if not builder or not tx.related_entity_id:
        return {}
    try:
        return await builder(db, tx.related_entity_id)
    except Exception:
        # A missing/garbled historical row should never break the
        # receipt page — fall back to the transaction's own fields.
        return {}


_FALLBACK = {
    "bill_payment": "The provider could not complete this payment. Your money was returned to your wallet.",
    "manual_service_request": "The request could not be completed. Your money was returned to your wallet.",
    "identity_service": "The identity check could not be completed. Nothing was charged.",
    "withdrawal": "The withdrawal was not approved.",
}


def _clean(reason: str | None, fallback: str) -> str:
    """Customer-safe reason text: trimmed, no internal noise, never empty."""
    text = " ".join((reason or "").split())
    if not text or text.lower().startswith(("traceback", "sqlalchemy", "httpx")):
        return fallback
    return text[:240]


async def failure_info(db: AsyncSession, tx: WalletTransaction) -> dict[str, Any]:
    """{'failed': bool, 'failure_reason': str|None} for the transaction's underlying request, so every
    receipt and transaction sheet can say WHY something failed."""
    kind, eid = tx.related_entity_type, tx.related_entity_id
    try:
        if kind == "bill_payment" and eid:
            from app.models.bill_payment import BillPaymentRequest
            row = await db.get(BillPaymentRequest, eid)
            if row and str(getattr(row.status, "value", row.status)) in ("failed", "reversed"):
                return {"failed": True, "failure_reason": _clean(row.failure_reason, _FALLBACK[kind])}
        elif kind == "manual_service_request" and eid:
            row = await db.get(ManualServiceRequest, eid)
            if row and str(getattr(row.status, "value", row.status)) == "failed":
                return {"failed": True, "failure_reason": _clean(row.worker_remarks or row.worker_response, _FALLBACK[kind])}
        elif kind == "identity_service" and eid:
            from app.models.identity_service import IdentityServiceRequest
            row = await db.get(IdentityServiceRequest, eid)
            if row and str(getattr(row.status, "value", row.status)) == "failed":
                return {"failed": True, "failure_reason": _clean(row.failure_reason, _FALLBACK[kind])}
        elif kind == "withdrawal" and eid:
            row = await db.get(Withdrawal, eid)
            if row and str(getattr(row.status, "value", row.status)) == "rejected":
                return {"failed": True, "failure_reason": _clean(row.rejection_reason, _FALLBACK[kind])}
    except Exception:
        pass
    if str(getattr(tx.category, "value", tx.category)) == "reversal":
        return {"failed": False, "failure_reason": None}
    return {"failed": False, "failure_reason": None}
