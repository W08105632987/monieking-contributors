import logging
import uuid
from datetime import date, datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CustomerOrOfficer, DirectorOnly, ServiceBuyer
from app.models.bill_payment import Biller, BillPaymentRequest, BillPaymentStatus, BillerCategory
from app.models.identity_service import InitiatedBy
from app.schemas.bill_payment import (
    BillerItem, ValidateBillRequest, ValidateBillResponse,
    PayBillRequest, BillPaymentRequestItem, PricingPatch, BulkPricing,
)
from app.services import bill_payment_service, bill_config, bill_pricing, bill_admin, provider_router
from app.core.public_errors import public_message
from app.integrations.monnify_bills import get_bills_provider, MonnifyBillsError
from pydantic import BaseModel, Field

router = APIRouter(prefix="/bill-payments", tags=["bill-payments"])
logger = logging.getLogger(__name__)

# Don't hit Monnify's requery endpoint for a request created seconds ago —
# the original vend call is usually still in flight.
REQUERY_AFTER_SECONDS = 5
POLL_CHECK_GAP_SECONDS = 15


@router.get("/health")
async def bill_health(user: ServiceBuyer, category: str | None = None, db: AsyncSession = Depends(get_db)):
    """Success rate of each biller over the recent window (from real purchases) plus Monnify's own status page.
    The app shows these as the status bar on each biller and warns before a purchase on a biller below the threshold."""
    from app.services import bill_health_service as H
    try:
        stats = await H.provider_stats(db, category)
    except ValueError:
        raise HTTPException(status_code=400, detail="Unknown category")
    return {**stats, "monnify": await H.monnify_status()}


@router.get("/health/{biller_id}")
async def biller_health(biller_id: uuid.UUID, user: ServiceBuyer, db: AsyncSession = Depends(get_db)):
    """The verdict for one biller, used right before a payment is confirmed."""
    from app.services import bill_health_service as H
    return {**await H.stat_for_biller(db, biller_id), "monnify": await H.monnify_status()}


@router.get("/categories")
async def get_categories():
    # Static — matches the fixed BillerCategory enum, not a live Monnify
    # call. Keeps the customer-facing card list instant on load.
    return [c.value for c in BillerCategory]


class BillsConfigPatch(BaseModel):
    airtime_enabled: bool | None = None
    data_enabled: bool | None = None
    bills_enabled: bool | None = None
    data_vtu_enabled: bool | None = None
    data_standard_enabled: bool | None = None
    airtime_provider: str | None = Field(None, pattern="^(monnify|vtu)$")
    provider_auto_failover: bool | None = None
    data_default_kind: str | None = Field(None, pattern="^(vtu|standard)$")
    vtu_default_markup_percent: float | None = Field(None, ge=0, le=100)
    a2c_enabled: bool | None = None
    a2c_margin_percent: float | None = Field(None, ge=0, le=60)
    a2c_min_naira: int | None = Field(None, ge=50)
    a2c_max_naira: int | None = Field(None, ge=50)
    a2c_daily_max_naira: int | None = Field(None, ge=50)
    a2c_min_account_age_days: int | None = Field(None, ge=0, le=365)
    networks: dict[str, bool] | None = None
    min_airtime_naira: int | None = Field(None, ge=10, le=1_000_000)
    max_airtime_naira: int | None = Field(None, ge=10, le=1_000_000)
    notice: str | None = Field(None, max_length=300)
    strict_network_check: bool | None = None


class ValidatePhoneRequest(BaseModel):
    phone: str
    network: str | None = None


@router.get("/config")
async def public_config(db: AsyncSession = Depends(get_db)):
    """What the Airtime/Data/Bills screens may offer right now, including which data catalogues are actually usable at this moment
    (a supplier that is switched off, not set up, has no plans, or is currently down is not offered)."""
    cfg = await bill_config.get_bills_config(db)
    vtu_plans = (await db.execute(select(func.count()).select_from(Biller).where(
        Biller.provider == "vtu", Biller.is_active.is_(True), Biller.category == BillerCategory.DATA))).scalar() or 0
    vtu_up = provider_router.vtu_ready() and not await provider_router.is_down("vtu") and vtu_plans > 0
    monnify_down = await provider_router.is_down("monnify")
    cfg["data_vtu_available"] = bool(cfg["data_vtu_enabled"] and vtu_up)
    # Standard data steps aside only when Monnify is down AND VTU plans can take over; otherwise we still let people try.
    cfg["data_standard_available"] = bool(cfg["data_standard_enabled"] and not (monnify_down and cfg["data_vtu_available"]))
    return cfg


@router.get("/admin/config")
async def admin_get_config(user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await bill_config.get_bills_config(db)


@router.put("/admin/config")
async def admin_put_config(body: BillsConfigPatch, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    try:
        cfg = await bill_config.save_bills_config(db, body.model_dump(exclude_none=True), user.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await db.commit()
    return cfg


@router.post("/validate-phone")
async def validate_phone(body: ValidatePhoneRequest, user: ServiceBuyer, db: AsyncSession = Depends(get_db)):
    """Real number check: format, network from prefix, a mismatch against the
    chosen network, and (best effort) Monnify's own MSISDN validation."""
    phone = bill_config.normalize_phone(body.phone)
    if not phone:
        return {"valid": False, "phone": None, "network": None, "verified": False,
                "message": "That is not a valid Nigerian mobile number."}
    detected = bill_config.detect_network(phone)
    chosen = body.network if body.network in bill_config.NETWORKS else None
    warning = None
    if chosen and detected and chosen != detected:
        # Number portability means a prefix is only a hint: a ported number is a perfectly good number. Warn, never block,
        # unless the director switched on strict_network_check.
        message = f"This number usually belongs to {detected}, not {chosen}. If it was ported to {chosen}, you can continue."
        if (await bill_config.get_bills_config(db)).get("strict_network_check"):
            return {"valid": False, "phone": phone, "network": detected, "verified": False, "message": message, "warning": None}
        warning = message
    net = chosen or detected
    verified = False
    message = None
    if net:
        billers = await bill_payment_service.get_billers(db, category="airtime")
        biller = next((b for b in billers if bill_config.network_of_biller_name(b.name) == net), None)
        if biller:
            try:
                await get_bills_provider().validate_customer(product_code=biller.product_id, customer_id=phone)
                verified = True
            except MonnifyBillsError as e:
                # Monnify MSISDN validation is best-effort. If the biller/customer validation is not supported
                # by Monnify (e.g. 'Biller not found' or outage), never block the customer.
                logger.info("[bills] phone check skipped for %s: %s", net, e.raw)   # staff-only detail; the customer sees nothing
    return {"valid": True, "phone": phone, "network": net, "verified": verified, "message": warning, "warning": warning}


@router.get("/billers", response_model=list[BillerItem])
async def list_billers(category: str = Query(...), db: AsyncSession = Depends(get_db)):
    rows = await bill_payment_service.get_billers(db, category=category)
    # price_kobo here is OUR price (what the customer pays), not Monnify's.
    return [
        BillerItem(
            id=b.id, category=b.category.value, name=b.name, product_id=b.product_id, product_name=b.product_name,
            price_kobo=bill_pricing.customer_unit_price_kobo(b), requires_validation=b.requires_validation,
            markup_percent=float(b.markup_percent or 0), min_amount_kobo=b.min_amount_kobo, max_amount_kobo=b.max_amount_kobo,
            provider=b.provider,
        )
        for b in rows
    ]


# ── Director: GYKDATASUB (the VTU supplier) ───────────────────────────────

@router.get("/admin/vtu/status")
async def admin_vtu_status(user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Is GYKDATASUB connected, what is its wallet balance, how many plans do we hold, and how is it performing."""
    from app.integrations.gyk import get_vtu_provider
    from app.services import bill_health_service
    vtu = get_vtu_provider()
    plans = (await db.execute(select(func.count(), func.max(Biller.last_synced_at)).where(
        Biller.provider == "vtu", Biller.is_active.is_(True), Biller.category == BillerCategory.DATA))).one()
    balance = await vtu.wallet_balance() if vtu.configured else None
    cfg = await bill_config.get_bills_config(db)
    success = None
    try:
        stats = await bill_health_service.provider_stats(db, "data")
        mine = [p for pid, p in stats["providers"].items() if str(pid).startswith("vtu:")]
        completed, failed = sum(p["completed"] for p in mine), sum(p["failed"] for p in mine)
        success = {"completed": completed, "failed": failed, "window_minutes": stats["window_minutes"],
                   "success_rate": round(completed * 100 / (completed + failed)) if (completed + failed) else None}
    except Exception:  # noqa: BLE001
        success = None
    import time
    monnify_down = await provider_router.is_down("monnify")
    vtu_down = await provider_router.is_down("vtu")
    monnify_since = await provider_router.down_since("monnify")
    vtu_since = await provider_router.down_since("vtu")
    now = time.time()
    return {
        "configured": vtu.configured, "balance_naira": balance, "plans": int(plans[0] or 0),
        "last_sync": plans[1].isoformat() if plans[1] else None,
        "down_now": vtu_down, "monnify_down_now": monnify_down,
        "monnify_down_ttl_seconds": await provider_router.down_ttl("monnify"),
        "monnify_down_since": monnify_since,
        "monnify_down_duration_seconds": round(now - monnify_since) if monnify_since else None,
        "vtu_down_ttl_seconds": await provider_router.down_ttl("vtu"),
        "vtu_down_since": vtu_since,
        "vtu_down_duration_seconds": round(now - vtu_since) if vtu_since else None,
        "success": success, "airtime_provider": cfg["airtime_provider"],
        "airtime_active_provider": await provider_router.active_airtime_provider(cfg),
        "auto_failover": cfg["provider_auto_failover"],
    }


@router.post("/admin/vtu/sync")
async def admin_vtu_sync(user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Pull the supplier's live data plans. Safe to repeat: prices you set are never overwritten, only the supplier's cost follows."""
    try:
        return await bill_payment_service.sync_vtu_plans(db)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class VtuMarkupBody(BaseModel):
    markup_percent: float = Field(ge=0, le=100)
    clear_overrides: bool = False


@router.post("/admin/vtu/apply-markup")
async def admin_vtu_apply_markup(body: VtuMarkupBody, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Set one markup on EVERY VTU plan (also saved as the default for plans added later). Individual plans can still be edited after."""
    cfg = await bill_config.save_bills_config(db, {"vtu_default_markup_percent": body.markup_percent}, user.id)
    changed = await bill_admin.bulk_update(db, category=None, name_contains=None, supplier="vtu", clear_overrides=body.clear_overrides,
                                           fields={"markup_percent": body.markup_percent})
    await db.commit()
    return {"updated": changed, "default_markup_percent": cfg["vtu_default_markup_percent"]}


@router.get("/admin/vtu/phantom-airtime")
async def admin_get_phantom_airtime(user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Find airtime transactions routed to VTU without a supplier reference or never actually delivered."""
    from app.services.bill_payment_service import _reversal_reference
    from app.models.wallet import WalletTransaction
    stmt = (
        select(BillPaymentRequest, Biller.name)
        .join(Biller, BillPaymentRequest.biller_id == Biller.id)
        .where(
            and_(
                Biller.category == BillerCategory.AIRTIME,
                (BillPaymentRequest.provider == "vtu") | (BillPaymentRequest.failed_over_from.isnot(None)),
            )
        )
        .order_by(BillPaymentRequest.created_at.desc())
        .limit(50)
    )
    rows = (await db.execute(stmt)).all()
    results = []
    for req, biller_name in rows:
        rev_ref = _reversal_reference(req)
        already_refunded = (await db.execute(
            select(WalletTransaction.id).where(WalletTransaction.reference == rev_ref)
        )).first() is not None

        ref_is_bogus = (
            not req.provider_reference
            or str(req.provider_reference).startswith("DATA_")
            or req.provider_reference == "diagnose"
        )
        is_phantom = ref_is_bogus and req.status in (BillPaymentStatus.COMPLETED, BillPaymentStatus.PENDING)

        raw_phone = req.customer_reference or ""
        masked_phone = (raw_phone[:4] + "***" + raw_phone[-3:]) if len(raw_phone) > 7 else "***"

        results.append({
            "id": str(req.id),
            "created_at": req.created_at.isoformat() if req.created_at else None,
            "biller_name": biller_name,
            "phone_masked": masked_phone,
            "amount_naira": req.amount_kobo / 100,
            "status": req.status.value,
            "provider": req.provider,
            "failed_over_from": req.failed_over_from,
            "provider_reference": req.provider_reference,
            "failure_reason": req.failure_reason,
            "already_refunded": already_refunded,
            "needs_refund": is_phantom and not already_refunded,
        })
    return results


@router.post("/admin/vtu/refund-phantom-airtime")
async def admin_refund_phantom_airtime(
    user: DirectorOnly, confirm: bool = Query(False, description="Nothing is refunded unless this is true"),
    db: AsyncSession = Depends(get_db),
):
    """Refund customer wallets for COMPLETED VTU airtime with no supplier reference (never delivered).
    Safe by default: without confirm=true it only lists what WOULD be refunded. PENDING rows are never touched here (the
    resolver settles them with the supplier's real answer) and rows younger than an hour are left alone."""
    from datetime import timedelta
    from app.services.bill_payment_service import _refund
    stmt = (
        select(BillPaymentRequest)
        .join(Biller, BillPaymentRequest.biller_id == Biller.id)
        .where(
            and_(
                Biller.category == BillerCategory.AIRTIME,
                (BillPaymentRequest.provider == "vtu") | (BillPaymentRequest.failed_over_from.isnot(None)),
                BillPaymentRequest.status == BillPaymentStatus.COMPLETED,
                BillPaymentRequest.created_at < datetime.now(timezone.utc) - timedelta(hours=1),
                (
                    BillPaymentRequest.provider_reference.is_(None)
                    | (BillPaymentRequest.provider_reference == "")
                    | (BillPaymentRequest.provider_reference.like("DATA_%"))
                    | (BillPaymentRequest.provider_reference == "diagnose")
                ),
            )
        )
    )
    rows = (await db.execute(stmt)).scalars().all()
    refunded_count = 0
    total_refunded_kobo = 0
    refunded_ids = []
    if not confirm:
        return {"dry_run": True, "would_refund_count": len(rows),
                "would_refund_naira": sum(r.amount_kobo for r in rows) / 100, "ids": [str(r.id) for r in rows],
                "note": "Call again with confirm=true to refund these."}

    for req in rows:
        reason = "Airtime was not delivered by VTU supplier (wrong API route) — wallet refunded"
        did_refund = await _refund(db, req, reason)
        if did_refund:
            refunded_count += 1
            total_refunded_kobo += req.amount_kobo
            refunded_ids.append(str(req.id))
        req.status = BillPaymentStatus.FAILED
        req.failure_reason = reason

    await db.commit()
    logger.warning("[bills] director %s refunded %s phantom airtime payments", user.id, refunded_count)
    return {
        "dry_run": False,
        "refunded_count": refunded_count,
        "total_amount_naira": total_refunded_kobo / 100,
        "refunded_ids": refunded_ids,
    }


# ── Director: prices, commission and profit ───────────────────────────────

@router.get("/admin/pricing")
async def admin_pricing(user: DirectorOnly, category: str | None = None, supplier: str | None = None, db: AsyncSession = Depends(get_db)):
    try:
        return await bill_admin.list_prices(db, category, supplier)
    except ValueError:
        raise HTTPException(status_code=400, detail="Unknown category.")


@router.post("/admin/pricing/bulk")
async def admin_pricing_bulk(body: BulkPricing, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    try:
        changed = await bill_admin.bulk_update(
            db, category=body.category, name_contains=body.name_contains, clear_overrides=body.clear_overrides, supplier=body.supplier,
            fields=body.model_dump(include={"markup_percent", "commission_percent"}, exclude_none=True),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await db.commit()
    return {"updated": changed}


@router.put("/admin/pricing/{biller_id}")
async def admin_pricing_update(biller_id: uuid.UUID, body: PricingPatch, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    fields = {k: getattr(body, k) for k in body.model_fields_set}
    try:
        row = await bill_admin.update_price(db, biller_id, fields)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await db.commit()
    return row


@router.get("/admin/profit")
async def admin_profit(
    user: DirectorOnly, period: str = Query("today", pattern="^(today|week|month|custom)$"),
    start: date | None = None, end: date | None = None, db: AsyncSession = Depends(get_db),
):
    today = datetime.now(bill_admin.LAGOS).date()
    try:
        frm, to, label = bill_admin.range_bounds(period, today, start, end)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    report = await bill_admin.profit_report(db, frm, to)
    report["label"] = label
    return report


@router.post("/validate", response_model=ValidateBillResponse)
async def validate(
    body: ValidateBillRequest,
    user: ServiceBuyer,
    db: AsyncSession = Depends(get_db),
):
    try:
        result = await bill_payment_service.validate_bill(
            db, biller_id=body.biller_id, customer_reference=body.customer_reference,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return result


@router.post("/pay", response_model=BillPaymentRequestItem, status_code=201)
async def pay(
    body: PayBillRequest,
    user: ServiceBuyer,
    customer_id: uuid.UUID | None = Query(None, description="Required when an officer is paying on a customer's behalf"),
    db: AsyncSession = Depends(get_db),
):
    # An officer with a customer_id acts for that customer (zone-checked). Anyone else, an officer without one included, buys for themselves from their own wallet.
    is_officer = user.role == "officer" and customer_id is not None and customer_id != user.id

    from app.services.kyc_gate import require_buyer_kyc
    if not is_officer:
        require_buyer_kyc(user)
    if is_officer:
        from app.core.access import require_officer_zone_for
        await require_officer_zone_for(db, user, customer_id)   # only customers of the officer's own zone (S-17)
    from app.services.pin_service import check_pin
    await check_pin(db, user, body.pin)   # the person tapping Pay confirms with their own PIN

    try:
        request = await bill_payment_service.pay_bill(
            db,
            customer_id=customer_id if is_officer else user.id,
            biller_id=body.biller_id,
            customer_reference=body.customer_reference,
            amount_kobo=body.amount_kobo,
            quantity=body.quantity,
            validation_reference=body.validation_reference,
            initiated_by=InitiatedBy.OFFICER if is_officer else InitiatedBy.CUSTOMER,
            officer_id=user.id if is_officer else None,
            idempotency_key=body.idempotency_key,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return await _to_item(db, request)


@router.get("/requests/{request_id}", response_model=BillPaymentRequestItem)
async def get_request(request_id: uuid.UUID, user: ServiceBuyer, db: AsyncSession = Depends(get_db)):
    request = await db.get(BillPaymentRequest, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    # BUG MK-IDOR-001 FIX: this endpoint had no ownership check at all —
    # any authenticated customer could fetch any other customer's
    # bill-payment request by id. Mirrors the exact check already used
    # correctly by the analogous endpoint, identity_services.py's
    # get_request: a customer may only see their own; an officer isn't
    # restricted to their own submissions here since officers already
    # legitimately act on behalf of any customer in their zone for this
    # feature (see pay(), which lets an officer submit for any
    # customer_id, not just their own zone's — narrowing this check
    # further than that would be inconsistent with how /pay itself
    # already works).
    if user.role in ("customer", "service_worker") and request.customer_id != user.id:
        raise HTTPException(status_code=403, detail="Not your request")
    if user.role == "officer" and request.customer_id != user.id:
        from app.core.access import require_officer_zone_for
        await require_officer_zone_for(db, user, request.customer_id)   # an officer sees only their own zone's customers

    # A request still PENDING (provider was slow / said "in progress") is
    # settled here as the app polls it: Monnify is asked for the real status
    # and the request is completed, or refunded if it truly failed.
    if request.status == BillPaymentStatus.PENDING:
        age = (datetime.now(timezone.utc) - request.created_at).total_seconds()
        # Throttled: the app polls every few seconds, and each supplier check is a real call. Check at most once per interval.
        since_check = (datetime.now(timezone.utc) - request.last_checked_at).total_seconds() if request.last_checked_at else 1e9
        if age >= REQUERY_AFTER_SECONDS and since_check >= POLL_CHECK_GAP_SECONDS:
            try:
                resolved = await bill_payment_service.resolve_pending_bill(db, request.id)
                if resolved is not None:
                    request = resolved
            except Exception:
                logger.exception("Could not resolve pending bill payment %s", request.id)
                await db.rollback()
                request = await db.get(BillPaymentRequest, request_id) or request

    # A paid electricity purchase must always show its token. If it was not saved
    # at purchase time, fetch it from the provider now (token only — no money moves).
    if request.status == BillPaymentStatus.COMPLETED and not request.token:
        try:
            request = await bill_payment_service.backfill_missing_token(db, request)
        except Exception:
            logger.exception("Could not recover the token for bill payment %s", request.id)
            await db.rollback()
            request = await db.get(BillPaymentRequest, request_id) or request
    return await _to_item(db, request)


async def _to_item(db: AsyncSession, request: BillPaymentRequest) -> BillPaymentRequestItem:
    biller = await db.get(Biller, request.biller_id)
    return BillPaymentRequestItem(
        id=request.id, biller_id=request.biller_id,
        biller_name=biller.name if biller else "Unknown biller",
        biller_category=biller.category.value if biller else "unknown",
        biller_product_name=biller.product_name if biller else None,
        customer_id=request.customer_id, initiated_by=request.initiated_by.value,
        officer_id=request.officer_id, customer_reference=request.customer_reference,
        amount_kobo=request.amount_kobo, validated_account_name=request.validated_account_name,
        status=request.status.value, failure_reason=request.failure_reason,
        token=request.token, units=request.units, customer_address=request.customer_address,
        amount_charged_kobo=request.amount_charged_kobo,
        monnify_transaction_reference=request.monnify_transaction_reference,
        provider_reference=request.provider_reference if request.status == BillPaymentStatus.COMPLETED else None,
        needs_review=request.needs_review_at is not None and request.status == BillPaymentStatus.PENDING,
        created_at=request.created_at, completed_at=request.completed_at,
    )
