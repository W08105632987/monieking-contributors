"""One chronological feed: identity (Youverify) requests, manual-service jobs,
bill payments and Techhub NIN/BVN verifications — failed and uncharged ones
included, because "what happened to my request?" is exactly what people open
History to find out. Read-only; changes no money or status."""
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill_payment import Biller, BillPaymentRequest
from app.models.identity_service import IdentityService, IdentityServiceRequest
from app.models.manual_service_request import ManualServiceRequest
from app.history.feed import (_BILL_UNPAID, _manual_title, _v, bill_item, identity_item, manual_item,
                              coop_wallet_item, coop_withdrawal_item, group_payment_item, merge, verification_item, withdrawal_item)
from app.verification.models import VerificationLookup, lookup_no_blobs



async def build_feed(db: AsyncSession, *, actor_id: uuid.UUID, is_officer: bool, customer_id: uuid.UUID, limit: int) -> list[dict]:
    items: list[dict] = []

    rows = (await db.execute(
        select(IdentityServiceRequest, IdentityService.name, IdentityService.category)
        .join(IdentityService, IdentityService.id == IdentityServiceRequest.service_id)
        .where(IdentityServiceRequest.customer_id == customer_id)
        .order_by(IdentityServiceRequest.created_at.desc()).limit(limit))).all()
    items += [identity_item(r, n, c) for r, n, c in rows]

    manual = (await db.execute(
        select(ManualServiceRequest).where(ManualServiceRequest.user_id == customer_id)
        .order_by(ManualServiceRequest.created_at.desc()).limit(limit))).scalars().all()
    refunds = {}
    failed_ids = [r.id for r in manual if _v(r.status) == "failed"]
    if failed_ids:
        from app.models.wallet import WalletTransaction
        from app.services.refund_service import refund_reference
        refs = {refund_reference(i): i for i in failed_ids}
        refunds = {refs[ref]: amt for ref, amt in (await db.execute(
            select(WalletTransaction.reference, WalletTransaction.amount_kobo)
            .where(WalletTransaction.reference.in_(list(refs))))).all()}
    items += [manual_item(r, _manual_title(r), refunds.get(r.id, 0)) for r in manual]

    bills = (await db.execute(
        select(BillPaymentRequest, Biller.name, Biller.product_name)
        .join(Biller, Biller.id == BillPaymentRequest.biller_id)
        .where(BillPaymentRequest.customer_id == customer_id)
        .order_by(BillPaymentRequest.created_at.desc()).limit(limit))).all()
    items += [bill_item(r, f"{n} · {p}") for r, n, p in bills if _v(r.status) not in _BILL_UNPAID]

    # verification_item() reads only summary fields, so the encrypted blobs are not downloaded for the feed.
    q = select(VerificationLookup).options(*lookup_no_blobs()).where(VerificationLookup.customer_id == customer_id,
                                                                     VerificationLookup.status != "pending")
    if is_officer:   # an officer sees only the checks they ran themselves
        q = q.where(VerificationLookup.officer_id == actor_id)
    ver = (await db.execute(q.order_by(VerificationLookup.created_at.desc()).limit(limit))).scalars().all()
    items += [verification_item(r) for r in ver]

    if not is_officer:   # the person's own money movements outside the service desk (an officer viewing a customer does not see these)
        from app.groups.models import MgGroup, MgPayment
        from app.models.withdrawal import Withdrawal
        from app.coop.models import CoopMember, CoopWithdrawal
        gp = (await db.execute(select(MgPayment, MgGroup.name).join(MgGroup, MgGroup.id == MgPayment.group_id)
                               .where(MgPayment.user_id == customer_id).order_by(MgPayment.created_at.desc()).limit(limit))).all()
        items += [group_payment_item(p, n) for p, n in gp]
        wd = (await db.execute(select(Withdrawal).where(Withdrawal.customer_id == customer_id).order_by(Withdrawal.requested_at.desc()).limit(limit))).scalars().all()
        items += [withdrawal_item(w) for w in wd]
        cw = (await db.execute(select(CoopWithdrawal).join(CoopMember, CoopMember.id == CoopWithdrawal.member_id)
                               .where(CoopMember.user_id == customer_id).order_by(CoopWithdrawal.created_at.desc()).limit(limit))).scalars().all()
        items += [coop_withdrawal_item(w) for w in cw]
        from app.models.wallet import Wallet, WalletTransaction
        ct = (await db.execute(select(WalletTransaction).join(Wallet, Wallet.id == WalletTransaction.wallet_id)
                               .where(Wallet.owner_id == customer_id, WalletTransaction.related_entity_type.in_(("coop", "coop_officer")))
                               .order_by(WalletTransaction.created_at.desc()).limit(limit))).scalars().all()
        items += [coop_wallet_item(t) for t in ct]       # joining payments, top-ups, loan repayments, and payouts, as the wallet saw them
    return merge(items, limit)


