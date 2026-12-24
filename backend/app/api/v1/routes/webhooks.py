"""
Monnify payment webhook handler.
Idempotent: duplicate transaction references are silently ignored.
All wallet credits happen atomically inside a single DB transaction.
"""
import logging
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from datetime import datetime, timezone

from app.core.config import get_settings
from app.core.database import get_db
from app.models.wallet import Wallet, TxCategory
from app.models.webhook import PaymentWebhook
from app.models.notification import NotificationType
from app.integrations.monnify import get_payment_provider
from app.services.wallet_service import credit_wallet, debit_wallet
from app.services.notification_service import send_notification
from app.services import wallet_events

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
from app.models.funding_fee import FundingRecord
from app.services.fund_guard import funding_authority
from app.services.funding_fees import fee_for, get_settings as get_fee_settings

logger = logging.getLogger(__name__)
_settings = get_settings()


def _alarm_bad_signature(request: Request, why: str) -> None:
    """A webhook claiming to be Monnify but failing the signature check is either a forgery attempt (someone trying to fake a
    payment) or our secret key is wrong. Either way a human should know at once."""
    try:
        from app.services.security_signals import record_soon
        record_soon("webhook_bad_signature", request.client.host if request.client else "unknown", severity="critical",
                    title="A payment webhook failed signature verification (possible forgery attempt)",
                    detail={"signature": why, "from_ip": request.client.host if request.client else "unknown", "path": str(request.url.path)})
    except Exception:  # noqa: BLE001
        pass


def _may_skip_signature(provider) -> bool:
    """SECURITY (finding S-06): the signature check may only be relaxed for a sandbox provider AND a non-production
    deployment. Before, it relied on MONNIFY_BASE_URL alone — if that variable was missing or still pointed at the
    sandbox in production, ANYONE could post a forged payment notice and credit any wallet for free."""
    return bool(provider.is_sandbox) and _settings.APP_ENV != "production"

# The only Monnify event that means "money arrived in a customer's account".
# Monnify also posts disbursement, refund, settlement and mandate events —
# those carry a "SUCCESS"-style status too and must never credit a wallet.
PAYMENT_EVENT_TYPE = "SUCCESSFUL_TRANSACTION"
PAID_STATUSES = ("PAID", "COMPLETE", "COMPLETED", "SUCCESS", "SUCCESSFUL")


@router.post("/monnify/wallet", status_code=status.HTTP_200_OK)   # same checks; register this URL for wallet activity / low balance events
@router.post("/monnify/payment", status_code=status.HTTP_200_OK)
@router.post("/monnify/payment/", status_code=status.HTTP_200_OK)
async def monnify_payment_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Monnify calls this when a customer funds their virtual account.
    Steps:
    1. Verify HMAC signature
    2. Ignore anything that isn't a completed payment
    3. Deduplicate via transaction reference
    4. Match virtual account to wallet
    5. Credit wallet atomically
    6. Send in-app notification
    """
    raw_body = await request.body()
    signature = request.headers.get("monnify-signature", "")

    provider = get_payment_provider()

    # ── Step 1: Verify signature ──────────────────────────────────
    if not signature:
        if _may_skip_signature(provider):
            logger.warning(
                "Monnify sandbox webhook received with no signature header "
                "(expected in sandbox). Proceeding without verification."
            )
        else:
            _alarm_bad_signature(request, "missing" if not signature else "does not match")
            raise HTTPException(status_code=401, detail="Invalid webhook signature")
    elif not provider.verify_webhook_signature(raw_body, signature):
        if _may_skip_signature(provider):
            logger.warning(
                "Monnify sandbox webhook received with non-matching signature. "
                "Allowing test payment in sandbox mode."
            )
        else:
            _alarm_bad_signature(request, "missing" if not signature else "does not match")
            raise HTTPException(status_code=401, detail="Invalid webhook signature")

    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="Webhook body is not valid JSON")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Unexpected webhook body")

    # ── Step 2: Only completed payments ───────────────────────────
    event_type = str(payload.get("eventType") or "").strip().upper()
    if event_type in wallet_events.WALLET_EVENT_TYPES:
        # Wallet activity / low balance (the Bills Operations Center's ledger). Never moves money.
        await wallet_events.handle_webhook(db, payload)
        return {"message": f"Event acknowledged — {event_type} recorded"}
    if event_type == "SETTLEMENT":
        # Monnify has paid us. Record which payments it covered; this never credits a wallet or touches money.
        try:
            from app.services import monnify_settlements
            await monnify_settlements.record(db, payload)
        except Exception:  # noqa: BLE001
            logger.exception("Could not record a Monnify settlement notice")
        return {"message": "Event acknowledged — settlement recorded"}
    if event_type and event_type != PAYMENT_EVENT_TYPE:
        return {"message": f"Event acknowledged — '{event_type}' is not a payment completion"}

    event = provider.parse_webhook_event(payload)

    # Log what's needed to trace a payment — never the whole payload, which
    # carries customer names, emails and account details.
    logger.info(
        "Monnify webhook: event=%s ref=%s status=%s amount_kobo=%s",
        event_type or "n/a", event.transaction_reference, event.status, event.amount_kobo,
    )

    status_upper = (event.status or "").upper()
    if status_upper not in PAID_STATUSES:
        return {"message": f"Event acknowledged — status '{event.status}' not a payment completion"}

    # A payment we can't identify, place, or size can't be credited, and an
    # empty reference would also poison the idempotency check (every later
    # empty-reference event would look "already processed").
    if not event.transaction_reference or not event.account_number or event.amount_kobo <= 0:
        logger.error(
            "Monnify payment webhook missing a usable reference/account/amount "
            "(ref=%r, account_present=%s, amount_kobo=%s) — not credited.",
            event.transaction_reference, bool(event.account_number), event.amount_kobo,
        )
        return {"message": "Event acknowledged — incomplete payment data, logged for manual review"}

    # ── Step 2b (optional, MONNIFY_WEBHOOK_REQUERY=true): ask Monnify itself, not just the signature ──
    # Defence in depth: even a correctly signed message is checked against Monnify's own record before money moves.
    if _settings.MONNIFY_WEBHOOK_REQUERY and not provider.is_sandbox:
        confirmed = await provider.get_transaction(event.transaction_reference)
        if confirmed is None:
            raise HTTPException(status_code=503, detail="Could not confirm the payment yet; please retry")
        if (confirmed.status or "").upper() not in PAID_STATUSES or confirmed.amount_kobo != event.amount_kobo:
            logger.error("Monnify requery mismatch for %s: webhook=%s/%s monnify=%s/%s - NOT credited",
                         event.transaction_reference, event.status, event.amount_kobo, confirmed.status, confirmed.amount_kobo)
            return {"message": "Event acknowledged - payment could not be confirmed, logged for manual review"}

    # ── Step 3: Idempotency check ─────────────────────────────────
    existing = await db.execute(
        select(PaymentWebhook).where(
            PaymentWebhook.transaction_reference == event.transaction_reference
        )
    )
    if existing.scalar_one_or_none():
        return {"message": "Already processed"}

    # Insert webhook record (unprocessed). The select above is only a fast
    # path — two deliveries of the same event can pass it at the same
    # moment, so the unique constraint is the real guard.
    webhook_record = PaymentWebhook(
        provider=                "monnify",
        transaction_reference=   event.transaction_reference,
        amount_kobo=             event.amount_kobo,
        account_number=          event.account_number[:20],
        raw_payload=             payload,
        processed=               False,
    )
    try:
        async with db.begin_nested():
            db.add(webhook_record)
            await db.flush()
    except IntegrityError:
        return {"message": "Already processed"}

    # ── Step 4: Find wallet by virtual account number ─────────────
    wallet_result = await db.execute(
        select(Wallet).where(Wallet.virtual_account_number == event.account_number)
    )
    wallet = wallet_result.scalar_one_or_none()

    if not wallet:
        webhook_record.processing_error = f"No wallet found for account {event.account_number}"
        await db.flush()
        logger.error("Monnify payment %s for unknown account — logged for manual review", event.transaction_reference)
        return {"message": "Wallet not found — logged for manual review"}

    # ── Step 5: Credit wallet (less the director-set funding fee, if charging is on) ──
    monnify_fee = (event.amount_kobo - event.settlement_kobo) if event.settlement_kobo is not None and 0 <= event.settlement_kobo <= event.amount_kobo else None
    customer_fee, fee_label = 0, "NIPPS charge"
    try:
        fee_settings = await get_fee_settings(db)
        fee_label = (getattr(fee_settings, "fee_label", None) or "NIPPS charge").strip() or "NIPPS charge"   # the director names it
        if fee_settings.pass_monnify_fee:
            # The customer bears Monnify's actual charge and is shown what is left.
            if monnify_fee and 0 < monnify_fee < event.amount_kobo:
                customer_fee = monnify_fee
        elif fee_settings.charge_customers:
            customer_fee = fee_for(event.amount_kobo, fee_settings.tiers)
    except Exception:
        # A fee lookup must never stop a customer being credited: fall back to "no fee" and say so.
        logger.exception("Funding-fee settings unavailable for %s; crediting the full amount", event.transaction_reference)
    credited = event.amount_kobo - customer_fee
    try:
        async with db.begin_nested():
            # Two honest lines in the customer's history: the FULL amount they sent comes in, then the fee goes out as its
            # own line under the name the director chose (default "NIPPS charge"). Nothing is hidden inside a smaller credit.
            with funding_authority("monnify"):     # the Monnify signature was verified before we got here
                await credit_wallet(
                    db,
                    wallet=       wallet,
                    amount_kobo=  event.amount_kobo,
                    category=     TxCategory.WALLET_FUNDING,
                    reference=    event.transaction_reference,
                    description=  f"Monnify deposit — {event.transaction_reference}",
                    initiated_by= wallet.owner_id,
                    related_entity_type="wallet_funding",
                )
            if customer_fee:
                await debit_wallet(
                    db,
                    wallet=       wallet,
                    amount_kobo=  customer_fee,
                    category=     TxCategory.CHARGE,
                    reference=    f"{event.transaction_reference}-FEE",
                    description=  fee_label,
                    initiated_by= wallet.owner_id,
                    related_entity_type="wallet_funding_fee",
                )
            db.add(FundingRecord(reference=event.transaction_reference, wallet_id=wallet.id, user_id=wallet.owner_id,
                                 gross_kobo=event.amount_kobo, customer_fee_kobo=customer_fee, credited_kobo=credited,
                                 monnify_fee_kobo=monnify_fee))
    except HTTPException as e:
        # A business-rule refusal (e.g. frozen wallet). Retrying can't fix it
        # and returning an error would make Monnify retry forever while the
        # failure itself was rolled back and lost — keep the record, surface
        # it for manual review, and acknowledge.
        webhook_record.processing_error = f"Not credited: {e.detail}"
        await db.flush()
        logger.error("Monnify payment %s received but not credited: %s", event.transaction_reference, e.detail)
        return {"message": "Payment received but not credited — logged for manual review"}
    except Exception as e:
        # Unexpected/transient: error out so Monnify retries the delivery.
        logger.exception("Failed to credit wallet for Monnify payment %s", event.transaction_reference)
        raise HTTPException(status_code=500, detail="Failed to credit wallet")

    # How they paid, for the Monnify center's settlement timing. Guarded: it can never stop a credit.
    try:
        from app.services import monnify_settlements
        await monnify_settlements.note_payment_method(db, event.transaction_reference, payload)
    except Exception:  # noqa: BLE001
        logger.exception("Could not note the payment method for %s (the payment itself is unaffected)", event.transaction_reference)

    # ── Step 6: Mark processed + notify ──────────────────────────
    webhook_record.processed    = True
    webhook_record.processed_at = datetime.now(timezone.utc)

    await send_notification(
        db,
        user_id= wallet.owner_id,
        title=   "Wallet funded ✓",
        body=    (f"Your wallet has been credited with ₦{event.amount_kobo / 100:,.2f}. A ₦{customer_fee / 100:,.2f} {fee_label} was then deducted, leaving ₦{credited / 100:,.2f} added. " if customer_fee
                  else f"Your wallet has been credited with ₦{event.amount_kobo / 100:,.2f}. ") + f"Ref: {event.transaction_reference}",
        type=    NotificationType.SUCCESS,
        deep_link_url="/customer/wallet/transactions",
    )

    await db.flush()
    return {"message": "Payment processed successfully"}
