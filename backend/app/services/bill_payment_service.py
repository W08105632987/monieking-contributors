import logging
import re
import uuid
import asyncio
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill_payment import Biller, BillPaymentRequest, BillPaymentStatus, BillerCategory
from app.models.identity_service import InitiatedBy
from app.models.wallet import TxCategory, WalletTransaction
from app.services.wallet_service import get_or_create_wallet, debit_wallet, credit_wallet
from app.integrations.monnify_bills import get_bills_provider, MonnifyBillsError, vend_outcome
from app.integrations.gyk import get_vtu_provider, VtuError, NETWORK_SLUGS
from app.services import provider_router, supplier_health
from app.utils.audit import log_action
from app.services import bill_config, bill_pricing

from app.core import bill_messages  # noqa: E402
from app.core.config import settings  # noqa: E402

logger = logging.getLogger(__name__)

PENDING_NOTE = "We're confirming this with the network. You'll get a notification as soon as it's done."
REVIEW_NOTE = bill_messages.PENDING_CHECKING
# Prepaid electricity: the provider can say SUCCESS before the meter token exists (token "" and units "0").
# That is NOT a finished purchase: the customer has paid, but has nothing to use. It stays pending until the token arrives.
TOKEN_NOTE = "Payment received. Your electricity token is still being generated and will appear here automatically."
TOKEN_ALERT_AFTER_SECONDS = 30 * 60
# A prepaid payment the provider confirms (SUCCESS) but which still has no token AND zero units after this long was almost
# certainly applied to an outstanding balance on the meter (Monnify confirmed this happens with AEDC): no token is issued
# for it. We then finish the purchase instead of holding it forever, and keep asking for a token in the background.
NO_TOKEN_GRACE_SECONDS = 15 * 60
NO_TOKEN_NOTE = ("Payment received. No token was issued for this payment. This usually means it was used to clear an outstanding balance "
                 "on your meter. Your next purchase will give you a token as normal. If it does not, please contact support.")


def _units_are_zero(result) -> bool:
    u = _read_units(result)
    if u is None or str(u).strip() == "":
        return False        # the supplier simply did not say: that is not proof that no units were bought
    try:
        return float(str(u).replace(",", "")) == 0
    except ValueError:
        return False


def _needs_token(biller: Biller | None) -> bool:
    """Prepaid electricity always produces a token. Postpaid meters legitimately do not."""
    if not biller or biller.category != BillerCategory.ELECTRICITY:
        return False
    return "postpaid" not in f"{biller.name} {biller.product_name}".lower()


def _vend_references(request: BillPaymentRequest) -> list[str]:
    """Our own vendReference (the request id) is what Monnify's requery knows; their MFBP... transaction reference returns 404."""
    return [r for r in (str(request.id), request.monnify_transaction_reference) if r]


def _debit_reference(request: BillPaymentRequest) -> str:
    """Deterministic, so the debit for a request can always be found again
    (wallet_transactions.reference is unique)."""
    return f"BILL-{request.id.hex}"


def _reversal_reference(request: BillPaymentRequest) -> str:
    """Deterministic AND unique per request: a second refund attempt for the
    same request collides on the unique reference instead of paying twice."""
    return f"BILLREV-{request.id.hex}"


async def get_billers(db: AsyncSession, category: str) -> list[Biller]:
    result = await db.execute(
        select(Biller).where(Biller.category == category, Biller.is_active == True)  # noqa: E712
        .order_by(Biller.name)
    )
    return list(result.scalars().all())


# Where each of our categories comes from in Monnify. Confirmed from this account's
# own biller-categories response (live): Monnify keeps the network data plans in
# DATA_BUNDLE (MTN, AIRTEL, GLO, 9MOBILE, VITEL), and at least one DISCO's postpaid
# product sits under TRANSPORTATION, so that category is read too but only for
# electricity-looking billers. Several sources can feed one category of ours.
#   (our category, Monnify categoryCode, optional name filter)
ELECTRICITY_NAME = re.compile(r"electric|disco|power|distribution", re.I)
CATALOGUE_SOURCES: list[tuple[BillerCategory, str, "re.Pattern | None"]] = [
    (BillerCategory.AIRTIME, "AIRTIME", None),
    (BillerCategory.DATA, "DATA", None),
    (BillerCategory.DATA, "DATA_BUNDLE", None),
    (BillerCategory.ELECTRICITY, "ELECTRICITY", None),
    (BillerCategory.ELECTRICITY, "TRANSPORTATION", ELECTRICITY_NAME),
    (BillerCategory.CABLE_TV, "CABLE_TV", None),
    (BillerCategory.EDUCATION, "EDUCATION", None),
]
# Kept for older callers: our category -> its main Monnify code.
CATEGORY_CODE_MAP = {cat: code for cat, code, flt in CATALOGUE_SOURCES if flt is None and code != "DATA_BUNDLE"}

# Monnify's validation step is mandatory for these before a vend. Whether a
# validationReference is then needed comes from the validate-customer
# response itself (vendInstruction.requireValidationRef) — NOT from the
# product list, which doesn't carry it.
VALIDATION_REQUIRED_CATEGORIES = {
    BillerCategory.ELECTRICITY, BillerCategory.CABLE_TV, BillerCategory.EDUCATION,
}


def _price_to_kobo(raw) -> int | None:
    """Naira (str/number) -> kobo. Rounds (int(float(x) * 100) truncates:
    1234.56 * 100 == 123455.99999999999, i.e. a kobo short). A price of zero
    or less is treated as 'no fixed price' — a 0 here would otherwise make
    pay_bill charge nothing for the product."""
    if raw in (None, ""):
        return None
    try:
        kobo = int(round(float(raw) * 100))
    except (TypeError, ValueError):
        return None
    return kobo if kobo > 0 else None


# Monnify lists data bundles inside the AIRTIME category's network billers
# (e.g. biller AIRTEL has the variable "Airtel Mobile Top up" AND fixed-price
# "2GB 30 Days" plans). The Data screen and the director's data switches work
# off category = data, so fixed-price products found under AIRTIME are filed as DATA.

SYNC_CONCURRENCY = 4


def _classify(category: BillerCategory, product_name: str, price_kobo: int | None) -> BillerCategory:
    """Plain airtime is a variable amount (no fixed price). A fixed-price product
    under the AIRTIME category is a bundle, so it is filed as DATA."""
    if category == BillerCategory.AIRTIME and price_kobo is not None:
        return BillerCategory.DATA
    return category


async def _retry_once(call, delays=(1.0, 3.0)):
    """Retry transient provider/network errors, pausing between tries (1s, then 3s)."""
    for delay in delays:
        try:
            return await call()
        except MonnifyBillsError as e:
            if not e.retriable:
                raise
            await asyncio.sleep(delay)
    return await call()


async def fetch_catalogue(provider=None) -> dict:
    """
    Reads the whole catalogue from Monnify. Touches NO database, so no
    connection is held open while the (slow) HTTP calls run — the earlier
    version kept one transaction open for the whole crawl and the pooler
    killed it before the final save.

    Returns {"rows": {(biller_code, product_code): {...}}, "errors": [...],
             "samples": {...}, "all_clean": bool}.
    """
    provider = provider or get_bills_provider()
    rows: dict[tuple[str, str], dict] = {}
    errors: list[str] = []
    samples: dict[str, dict] = {}
    empty_billers: dict[str, list[str]] = {}
    biller_counts: dict[str, int] = {}
    all_clean = True
    gate = asyncio.Semaphore(SYNC_CONCURRENCY)

    async def products_for(code: str):
        async with gate:
            return await _retry_once(lambda: provider.get_biller_products(code))

    for internal_category, monnify_category_code, name_filter in CATALOGUE_SOURCES:
        try:
            billers = await _retry_once(lambda: provider.get_billers(monnify_category_code))
        except MonnifyBillsError as e:
            errors.append(f"{internal_category.value}: couldn't list billers ({e.raw})")
            all_clean = False
            continue

        if name_filter is not None:
            billers = [b for b in billers if name_filter.search(str(b.get("name") or b.get("billerName") or ""))]
        biller_counts[internal_category.value] = biller_counts.get(internal_category.value, 0) + len(billers)
        if billers:
            samples.setdefault(internal_category.value, {})["biller"] = billers[0]

        valid: list[tuple[str, str]] = []
        for biller_row in billers:
            raw_code = biller_row.get("billerCode") or biller_row.get("code")
            if not raw_code:
                errors.append(f"{internal_category.value}: a biller row had no billerCode, skipped: {biller_row}")
                all_clean = False
                continue
            code = str(raw_code)[:80]
            valid.append((code, str(biller_row.get("name") or biller_row.get("billerName") or code)[:160]))

        results = await asyncio.gather(*(products_for(code) for code, _ in valid), return_exceptions=True)

        for (biller_code, biller_name), result in zip(valid, results):
            if isinstance(result, MonnifyBillsError):
                errors.append(f"{biller_name}: couldn't list products ({result.raw})")
                all_clean = False
                continue
            if isinstance(result, BaseException):
                raise result

            if not result:
                empty_billers.setdefault(internal_category.value, []).append(biller_name)
            if result and "product" not in samples.get(internal_category.value, {}):
                samples.setdefault(internal_category.value, {})["product"] = result[0]

            for product_row in result:
                raw_product = product_row.get("productCode") or product_row.get("code")
                if not raw_product:
                    errors.append(f"{biller_name}: a product row had no productCode, skipped: {product_row}")
                    all_clean = False
                    continue
                product_code = str(raw_product)[:80]
                key = (biller_code, product_code)
                if key in rows:
                    continue   # same pair under two categories: first one wins (unique constraint)
                product_name = str(product_row.get("name") or product_row.get("productName") or product_code)[:160]
                price_type = str(product_row.get("priceType") or "").upper()
                price_kobo = None if price_type == "OPEN" else _price_to_kobo(product_row.get("amount") or product_row.get("price"))
                category = _classify(internal_category, product_name, price_kobo)
                rows[key] = {
                    "category": category,
                    "biller_name": biller_name,
                    "product_name": product_name,
                    "price_kobo": price_kobo,
                    "min_amount_kobo": _price_to_kobo(product_row.get("minAmount")),
                    "max_amount_kobo": _price_to_kobo(product_row.get("maxAmount")),
                    "requires_validation": (
                        bool(product_row.get("requireValidationRef") or product_row.get("requiresValidation"))
                        or category in VALIDATION_REQUIRED_CATEGORIES
                    ),
                }
    return {
        "rows": rows, "errors": errors, "samples": samples, "all_clean": all_clean,
        "biller_counts": biller_counts, "empty_billers": empty_billers,
    }


async def _write_catalogue(db: AsyncSession, rows: dict, deactivate_missing: bool) -> tuple[int, int]:
    """Saves the fetched catalogue. One read of the existing rows, in-memory
    upsert, one commit — a short transaction instead of hundreds of round
    trips. Existing rows are never re-activated (a director's hide stays)."""
    # ONLY Monnify's own rows: this sync deactivates products Monnify stops listing, and must never switch off VTU plans.
    existing_rows = (await db.execute(select(Biller).where(Biller.provider == "monnify"))).scalars().all()
    existing = {(b.monnify_biller_id, b.product_id): b for b in existing_rows}
    now = datetime.now(timezone.utc)
    synced = 0
    for (biller_code, product_code), r in rows.items():
        biller = existing.get((biller_code, product_code))
        if biller:
            biller.category = r["category"]
            biller.name = r["biller_name"]
            biller.product_name = r["product_name"]
            biller.price_kobo = r["price_kobo"]
            biller.min_amount_kobo = r.get("min_amount_kobo")
            biller.max_amount_kobo = r.get("max_amount_kobo")
            biller.requires_validation = r["requires_validation"]
            # commission_percent / markup_percent / customer_price_kobo are the director's — never touched here.
            biller.last_synced_at = now
        else:
            db.add(Biller(
                monnify_biller_id=biller_code, category=r["category"], name=r["biller_name"],
                product_id=product_code, product_name=r["product_name"], price_kobo=r["price_kobo"],
                min_amount_kobo=r.get("min_amount_kobo"), max_amount_kobo=r.get("max_amount_kobo"),
                commission_percent=bill_pricing.default_commission_percent(r["category"], r["biller_name"]),
                requires_validation=r["requires_validation"], is_active=True,
            ))
        synced += 1
        if synced % 150 == 0:
            await db.flush()

    deactivated = 0
    if deactivate_missing and rows:
        for key, biller in existing.items():
            if key not in rows and biller.is_active:
                biller.is_active = False
                deactivated += 1
    await db.commit()
    return synced, deactivated


async def sync_billers(db: AsyncSession) -> dict:
    """
    Populates/refreshes the billers table from Monnify's live Discovery API.
    Without this having run at least once, GET /bill-payments/billers
    always returns an empty list for every category.

    Phase 1 reads everything from Monnify (no database connection held).
    Phase 2 writes it in one short transaction, retried once if the database
    connection drops. Upserts on (monnify_biller_id, product_id) — matches the
    table's UNIQUE constraint — so re-running is always safe.

    - A director's manual hide (is_active = False) is respected: existing
      rows are never re-activated by a sync.
    - A product Monnify no longer lists is deactivated, but only when every
      category synced cleanly, so a transient error can't wipe the catalogue.
    - `samples` returns the first raw biller/product row per category so the
      real Monnify field names can be checked against what we read.
    """
    fetched = await fetch_catalogue()
    rows = fetched["rows"]
    synced = deactivated = 0
    if rows:
        for attempt in (1, 2):
            try:
                synced, deactivated = await _write_catalogue(db, rows, fetched["all_clean"])
                break
            except DBAPIError:
                await db.rollback()
                if attempt == 2:
                    raise
                logger.warning("[bills] database connection dropped while saving the catalogue — retrying once")

    counts: dict[str, int] = {}
    for r in rows.values():
        counts[r["category"].value] = counts.get(r["category"].value, 0) + 1
    return {
        "synced": synced, "deactivated": deactivated, "errors": fetched["errors"],
        "samples": fetched["samples"], "counts": counts,
        "biller_counts": fetched["biller_counts"], "empty_billers": fetched["empty_billers"],
    }


def _read_vend_instruction(result: dict) -> tuple[bool, str | None]:
    """(requires_validation_reference, validation_reference) from a
    validate-customer response."""
    if not isinstance(result, dict):
        return False, None
    instruction = result.get("vendInstruction")
    if not isinstance(instruction, dict):
        instruction = {}
    ref = result.get("validationReference") or instruction.get("validationReference")
    ref = str(ref)[:120] if ref else None
    if "requireValidationRef" in instruction:
        required = bool(instruction.get("requireValidationRef"))
    else:
        required = bool(ref)
    return required, ref


def _read_customer_name(result: dict) -> str | None:
    if not isinstance(result, dict):
        return None
    instruction = result.get("vendInstruction") if isinstance(result.get("vendInstruction"), dict) else {}
    for source in (result, instruction):
        for key in ("customerName", "customerFullName", "accountName", "customerAccountName", "fullName", "name"):
            value = source.get(key)
            if value and isinstance(value, str):
                return value[:160]
    return None


_ADDRESS_KEYS = ("address", "customerAddress", "meterAddress", "customer_address", "serviceAddress", "contactAddress", "residentialAddress")
_UNIT_KEYS = ("units", "unit", "kwh", "tokenUnits", "energyUnits", "unitsPurchased", "purchasedUnits", "tokenUnit", "totalUnits")
_UNIT_TEXT = re.compile(r"(?i)(?:units?|kwh|energy)\s*(?:purchased|bought)?\s*[:=\-]?\s*(\d+(?:\.\d+)?)\s*(?:kwh)?|(\d+(?:\.\d+)?)\s*kwh")


def _walk_for(node, keys, depth: int = 0):
    """First scalar value stored under any of `keys`, searching nested provider responses (field names differ by provider)."""
    if depth > 4:
        return None
    if isinstance(node, dict):
        for key in keys:
            value = node.get(key)
            if value is not None and not isinstance(value, (dict, list)) and str(value).strip():
                return str(value).strip()
        for value in node.values():
            if isinstance(value, (dict, list)):
                found = _walk_for(value, keys, depth + 1)
                if found:
                    return found
    elif isinstance(node, list):
        for item in node:
            found = _walk_for(item, keys, depth + 1)
            if found:
                return found
    return None


def _read_customer_address(result) -> str | None:
    value = _walk_for(result, _ADDRESS_KEYS)
    return value[:255] if value else None


def _read_units(result) -> str | None:
    """Electricity units bought (kWh) — from a units field, or out of the provider's description text."""
    value = _walk_for(result, _UNIT_KEYS)
    if not value:
        def texts(n, d=0):
            if d > 4:
                return
            if isinstance(n, dict):
                for k in ("description", "message", "responseMessage", "narration", "vendDescription"):
                    if isinstance(n.get(k), str):
                        yield n[k]
                for v in n.values():
                    if isinstance(v, (dict, list)):
                        yield from texts(v, d + 1)
            elif isinstance(n, list):
                for i in n:
                    yield from texts(i, d + 1)
        for t in texts(result):
            m = _UNIT_TEXT.search(t)
            if m:
                value = m.group(1) or m.group(2)
                break
    if not value:
        return None
    try:
        return f"{float(str(value).replace(',', '')):.2f}".rstrip("0").rstrip(".")[:40]
    except ValueError:
        return str(value)[:40]


async def sync_vtu_plans(db: AsyncSession) -> dict:
    """Pull GYKDATASUB's live data plans (all four networks, one call) into the billers table as provider='vtu'.

      * A NEW plan starts at the director's default markup (bills config, 6%); after that the markup and any fixed customer price
        belong to the director and a sync never touches them. Only the COST (price_kobo) follows the supplier.
      * A plan the supplier stops listing is deactivated, but only when the list came back whole.
      * Hidden plans stay hidden. Returns what changed, including plans whose cost rose above the customer price."""
    from decimal import Decimal
    from app.integrations.gyk import ID_TO_DISPLAY
    vtu = get_vtu_provider()
    if not vtu.configured:
        raise ValueError("GYKDATASUB is not set up yet (GYK_API_KEY is missing).")
    cfg = await bill_config.get_bills_config(db)
    default_markup = Decimal(str(cfg.get("vtu_default_markup_percent", 6)))

    errors: list[str] = []
    fetched: dict[tuple[str, str], tuple[str, dict]] = {}
    try:
        for plan in await vtu.get_all_plans():
            fetched[(f"vtu:{plan['network']}", plan["variation_code"])] = (ID_TO_DISPLAY[plan["network"]], plan)
    except VtuError as e:
        errors.append(e.raw)

    existing = {(b.monnify_biller_id, b.product_id): b for b in (await db.execute(select(Biller).where(Biller.provider == "vtu"))).scalars().all()}
    now = datetime.now(timezone.utc)
    added = updated = deactivated = 0
    cost_changes: list[dict] = []
    below_cost: list[dict] = []
    for key, (display, plan) in fetched.items():
        cost = int(round(plan["amount_naira"] * 100))
        row = existing.get(key)
        if row is None:
            db.add(Biller(monnify_biller_id=key[0], product_id=key[1], category=BillerCategory.DATA, name=display, product_name=plan["name"][:160],
                          price_kobo=cost, requires_validation=False, is_active=True, provider="vtu",
                          commission_percent=Decimal("0"), markup_percent=default_markup))
            added += 1
            continue
        if row.price_kobo != cost:
            cost_changes.append({"plan": row.product_name, "network": row.name, "from_kobo": row.price_kobo, "to_kobo": cost})
        row.price_kobo, row.product_name, row.name, row.last_synced_at = cost, plan["name"][:160], display, now
        updated += 1
        if row.customer_price_kobo is not None and row.customer_price_kobo < cost:
            below_cost.append({"plan": row.product_name, "network": row.name, "cost_kobo": cost, "customer_price_kobo": row.customer_price_kobo})
    if not errors and fetched:
        for key, row in existing.items():
            if key not in fetched and row.is_active:
                row.is_active = False
                deactivated += 1
    await db.commit()
    if below_cost:
        try:
            from app.services.alert_service import raise_alert
            await raise_alert(severity="warning", category="bills", dedupe_key="vtu:below_cost",
                              title=f"{len(below_cost)} VTU plan(s) now cost more than the price customers pay (sales blocked until you raise them)",
                              detail={"examples": below_cost[:5]})
        except Exception:  # noqa: BLE001
            pass
    return {"added": added, "updated": updated, "deactivated": deactivated, "errors": errors, "total": len(fetched),
            "cost_changes": cost_changes[:50], "below_cost": below_cost[:50], "default_markup_percent": float(default_markup)}


async def validate_bill(
    db: AsyncSession, *, biller_id: uuid.UUID, customer_reference: str,
) -> dict:
    biller = await db.get(Biller, biller_id)
    if not biller or not biller.is_active:
        raise ValueError("Biller not found or unavailable")

    if not biller.requires_validation:
        # Airtime/data — nothing to confirm, the phone number IS the target.
        return {"validation_reference": None, "validated_account_name": None, "customer_address": None, "requires_validation": False}

    provider = get_bills_provider()
    try:
        result = await provider.validate_customer(
            product_code=biller.product_id,
            customer_id=customer_reference,
        )
    except MonnifyBillsError as e:
        raise ValueError(e.message)

    required, ref = _read_vend_instruction(result)
    if required and not ref:
        raise ValueError("The bills provider did not return a validation reference. Please try again.")

    return {
        "validation_reference": ref if required else None,
        "validated_account_name": _read_customer_name(result),
        "customer_address": _read_customer_address(result),
        "requires_validation": True,
    }


async def _enforce_director_rules(db: AsyncSession, biller: Biller, customer_reference: str, amount_kobo: int | None) -> None:
    """Server-side enforcement of the director's switches — the app hides
    things too, but only this check is authoritative."""
    cfg = await bill_config.get_bills_config(db)
    cat = biller.category
    if cat == BillerCategory.AIRTIME and not cfg["airtime_enabled"]:
        raise ValueError("Airtime purchases are temporarily unavailable.")
    if cat == BillerCategory.DATA:
        if not cfg["data_enabled"]:
            raise ValueError("Data purchases are temporarily unavailable.")
        vtu = _prov(biller) == "vtu"        # VTU = plans sold through GYKDATASUB. Monnify plans (even ones with "VTU" in the name) are Standard.
        if vtu and not cfg["data_vtu_enabled"]:
            raise ValueError("VTU data is temporarily unavailable.")
        if vtu and (not provider_router.vtu_ready() or await provider_router.is_down("vtu")):
            raise ValueError("VTU data is temporarily unavailable. Please choose Standard plans.")
        if not vtu and not cfg["data_standard_enabled"]:
            raise ValueError("Standard data is temporarily unavailable.")
        if not vtu and cfg["data_vtu_enabled"] and provider_router.vtu_ready() and await provider_router.is_down("monnify"):
            raise ValueError("Standard data is temporarily unavailable. Please choose VTU plans.")
    if cat in (BillerCategory.ELECTRICITY, BillerCategory.CABLE_TV) and not cfg["bills_enabled"]:
        raise ValueError("Bill payments are temporarily unavailable.")
    if cat in (BillerCategory.AIRTIME, BillerCategory.DATA):
        net = bill_config.network_of_biller_name(biller.name)
        if net and not cfg["networks"].get(net, True):
            raise ValueError(f"{net} purchases are temporarily unavailable.")
        phone = bill_config.normalize_phone(customer_reference)
        if not phone:
            raise ValueError("Enter a valid Nigerian phone number.")
        detected = bill_config.detect_network(phone)
        if net and detected and detected != net and cfg.get("strict_network_check"):
            # Off by default: number portability means a prefix proves nothing, and a wrong-network purchase is rejected by the
            # supplier and refunded anyway. The director can switch this on to block the mismatch outright.
            raise ValueError(f"This number looks like a {detected} line, not {net}. Check the network.")
    if cat == BillerCategory.AIRTIME and amount_kobo:
        naira = amount_kobo / 100
        if naira < cfg["min_airtime_naira"] or naira > cfg["max_airtime_naira"]:
            raise ValueError(f"Airtime must be between ₦{cfg['min_airtime_naira']:,} and ₦{cfg['max_airtime_naira']:,}.")


async def _validate_for_vend(provider, biller: Biller, customer_reference: str) -> tuple[str | None, str | None, str | None]:
    """
    Server-side validation, run again at payment time so it can't be skipped
    or tampered with by the client. Returns (validation_reference_to_send,
    validated_name). The reference is only returned when Monnify says the
    vend needs one (requireValidationRef) — it must NOT be sent otherwise.

    Billers that require validation (electricity, cable, education): any
    failure blocks the payment. Airtime/data: validation is best-effort —
    if it errors we carry on and let the vend itself accept or reject.
    """
    strict = bool(biller.requires_validation)
    try:
        result = await provider.validate_customer(product_code=biller.product_id, customer_id=customer_reference)
    except MonnifyBillsError as e:
        if strict:
            raise ValueError(e.message)
        logger.info("[bills] best-effort validation skipped for %s: %s", biller.product_id, e.raw)
        return None, None, None

    required, ref = _read_vend_instruction(result)
    name = _read_customer_name(result)
    address = _read_customer_address(result)
    if required and not ref:
        if strict:
            raise ValueError("The bills provider did not return a validation reference. Please try again.")
        return None, name, address
    return (ref if required else None), name, address


_TOKEN_KEYS = ("token", "tokenCode", "tokenValue", "meterToken", "electricityToken", "pin", "stsToken")
_TOKEN_TEXT = re.compile(r"(?i)token\s*(?:no\.?|number|code)?\s*[:=\-]?\s*((?:\d[\s-]?){10,30})")


def _find_token(node, depth: int = 0) -> str | None:
    """Look for a token anywhere in a provider response — the field name and nesting differ between providers."""
    if depth > 4:
        return None
    if isinstance(node, dict):
        for key in _TOKEN_KEYS:
            value = node.get(key)
            if value is not None and not isinstance(value, (dict, list)) and str(value).strip():
                return str(value).strip()
        for value in node.values():
            if isinstance(value, (dict, list)):
                found = _find_token(value, depth + 1)
                if found:
                    return found
        for key in ("description", "message", "responseMessage", "narration", "vendDescription"):
            value = node.get(key)
            if isinstance(value, str):
                match = _TOKEN_TEXT.search(value)
                if match:
                    return match.group(1).strip()
    elif isinstance(node, list):
        for item in node:
            found = _find_token(item, depth + 1)
            if found:
                return found
    return None


def _extract_token(result: dict) -> str | None:
    token = _find_token(result)
    return token[:60] if token else None


def _mark_completed(request: BillPaymentRequest, result: dict) -> None:
    request.status = BillPaymentStatus.COMPLETED
    request.token = _extract_token(result) or request.token   # present for electricity, null otherwise
    request.units = _read_units(result) or request.units       # kWh bought (electricity)
    if request.token and not request.units:
        # Helps diagnose a provider that does not send units: field NAMES only, never values (the token is a secret).
        logger.info("[bills] electricity vend %s had no units field; response keys=%s", request.id, sorted(result.keys()) if isinstance(result, dict) else type(result).__name__)
    request.customer_address = _read_customer_address(result) or request.customer_address
    request.amount_charged_kobo = request.amount_kobo
    request.failure_reason = None
    request.completed_at = datetime.now(timezone.utc)


async def _refund(db: AsyncSession, request: BillPaymentRequest, reason: str) -> bool:
    """Give the customer their money back. Idempotent — never refunds the
    same request twice (the reversal reference is unique per request).
    Returns True if a refund was made now."""
    reference = _reversal_reference(request)
    already = (await db.execute(
        select(WalletTransaction.id).where(WalletTransaction.reference == reference)
    )).first()
    if already:
        return False
    wallet = await get_or_create_wallet(db, request.customer_id)
    await credit_wallet(
        db, wallet=wallet, amount_kobo=request.amount_kobo, category=TxCategory.REVERSAL,
        reference=reference, description=f"Refund — bill payment failed ({reason})"[:250],
        initiated_by=request.officer_id or request.customer_id,
        related_entity_type="bill_payment", related_entity_id=request.id,
    )
    return True


async def _notify_customer(db: AsyncSession, request: BillPaymentRequest, title: str, body: str) -> None:
    """Tell the customer how a payment that was pending ended. Best effort, in its own savepoint: a notification problem
    must never undo a settlement or a refund."""
    try:
        from app.models.notification import NotificationType
        from app.services.notification_service import send_notification
        async with db.begin_nested():
            await send_notification(db, user_id=request.customer_id, title=title, body=body, type=NotificationType.INFO,
                                    related_entity_id=request.id, deep_link_url=f"/bill-payments/{request.id}/receipt")
    except Exception:  # noqa: BLE001
        logger.exception("[bills] could not notify the customer about %s", request.id)


def _alert_review(request: BillPaymentRequest, title: str, **detail) -> None:
    try:
        from app.services.alert_service import raise_alert_soon
        raise_alert_soon(severity="warning", category="bills", dedupe_key=f"bills:review:{request.id}", title=title,
                         detail={"request_id": str(request.id), "phone_last4": str(request.customer_reference)[-4:],
                                 "amount_naira": request.amount_kobo / 100, **detail})
    except Exception:  # noqa: BLE001
        logger.exception("[bills] could not raise the review alert for %s", request.id)


async def _apply_outcome(db: AsyncSession, request: BillPaymentRequest, outcome: str, result: dict, *, notify: bool = False) -> None:
    """Move a request to its final state from a confirmed vend/requery outcome.
    `notify` = tell the customer (used when the outcome arrives later, not while they are watching the pay screen).
    Does NOT commit — the caller does."""
    reference = result.get("transactionReference") if isinstance(result, dict) else None
    if reference:
        if _prov(request) == "vtu":
            request.provider_reference = str(reference)[:120]
        else:
            request.monnify_transaction_reference = str(reference)[:120]
    actor = request.officer_id or request.customer_id

    if outcome == "SUCCESS" and _needs_token(await db.get(Biller, request.biller_id)) and not _extract_token(result):
        # Paid, but no token yet: do not call this successful. Keep it pending (money stays with the request, nothing is refunded)
        # and let the resolver pick the token up the moment the provider has it.
        created = getattr(request, "created_at", None)
        age = (datetime.now(timezone.utc) - created).total_seconds() if created else 0
        if age >= NO_TOKEN_GRACE_SECONDS and _units_are_zero(result):
            logger.warning("[bills] request %s: SUCCESS, no token and 0 units after %ds: finishing as 'no token issued' (likely an outstanding balance was cleared)", request.id, age)
            _mark_completed(request, result)
            request.failure_reason = NO_TOKEN_NOTE
        else:
            logger.warning("[bills] request %s: provider says SUCCESS but returned no token yet; keeping it pending", request.id)
            request.status = BillPaymentStatus.PENDING
            request.failure_reason = TOKEN_NOTE
        await db.flush()
    elif outcome == "SUCCESS":
        _mark_completed(request, result)
        request.needs_review_at = None
        await db.flush()
        await log_action(
            db, actor_id=actor, action="bill_payment.completed",
            entity_type="bill_payment_request", entity_id=str(request.id),
            new_value={"amount_kobo": request.amount_kobo},
        )
        if notify:
            await _notify_customer(db, request, "Your purchase went through", "Your payment has been completed. Tap to see the receipt.")
    elif outcome == "FAILED":
        reason = (
            (result.get("responseMessage") or result.get("message")) if isinstance(result, dict) else None
        )
        if reason:
            logger.info("[bills] request %s failed at provider: %s", request.id, reason)
        reason = bill_messages.failure_text(reason)          # the customer only ever sees one of our own sentences
        try:
            await _refund(db, request, str(reason))
        except HTTPException as e:
            # The money could not be returned (for example the wallet is frozen). Do NOT mark the payment failed and do NOT
            # loop silently: keep it pending, flag it, and tell a director so a person can return the money.
            logger.error("[bills] refund of %s was refused (%s); holding it for review", request.id, e.detail)
            request.needs_review_at = request.needs_review_at or datetime.now(timezone.utc)
            request.failure_reason = bill_messages.REFUND_ON_HOLD
            _alert_review(request, "A failed bill payment could not be refunded automatically", refund_blocked=str(e.detail)[:120])
            await db.flush()
            return
        request.status = BillPaymentStatus.FAILED
        request.failure_reason = str(reason)
        request.needs_review_at = None
        await db.flush()
        await log_action(
            db, actor_id=actor, action="bill_payment.failed_refunded",
            entity_type="bill_payment_request", entity_id=str(request.id),
            new_value={"amount_kobo": request.amount_kobo, "reason": str(reason)[:200]},
        )
        if notify:
            await _notify_customer(db, request, "Your purchase didn't go through", f"{reason} Tap to see the details.")
    else:
        if request.needs_review_at is None:
            request.failure_reason = PENDING_NOTE
        await db.flush()


def _prov(obj) -> str:
    """Which supplier a biller/request belongs to. Real rows always have it; tolerant of duck-typed objects (older tests, scripts)."""
    return getattr(obj, "provider", None) or "monnify"


def _definite_provider_failure(name: str, result: dict, error) -> bool:
    """True only when the supplier DEFINITELY bought nothing AND the cause is on the supplier's side (not the customer's input).
    This is the only situation in which another supplier may be tried."""
    if error is not None:
        if getattr(error, "ambiguous", False):
            return False
        if name == "vtu":
            return error.kind == "provider"
        return not provider_router.looks_like_customer_error(getattr(error, "raw", "") or getattr(error, "message", ""))
    if vend_outcome(result) == "FAILED":
        return not provider_router.looks_like_customer_error(str((result or {}).get("responseMessage") or (result or {}).get("message") or ""))
    return False


async def _vend_once(name: str, biller: Biller, request: BillPaymentRequest, sale, customer_reference: str, validation_reference: str | None):
    """One attempt at ONE supplier -> (result dict, error or None). Never raises."""
    try:
        if name == "vtu":
            vtu = get_vtu_provider()
            phone = bill_config.normalize_phone(customer_reference) or customer_reference
            key = str(request.id)                      # sent along as our reference (the supplier may ignore it: it has no idempotency)
            if _prov(biller) == "vtu":
                network = biller.monnify_biller_id.split(":", 1)[-1]
                result = await vtu.buy_data(network=network, phone=phone, variation_code=biller.product_id, idempotency_key=key)
            else:
                network = provider_router.network_slug(biller)
                if not network:
                    return {}, VtuError("We could not complete this purchase right now.", code="no_network", raw="cannot map biller to a VTU network")
                result = await vtu.buy_airtime(network=network, phone=phone, amount_naira=sale.vend_kobo / 100, idempotency_key=key)
            if "_error" in result:
                return {}, result["_error"]            # a 200 reply that said "error", already classified definite / ambiguous
            return result, None
        # Monnify: vend_reference = this request's own id, stable across any retry, so a repeated call is the same vend.
        result = await get_bills_provider().vend_bill(
            product_code=biller.product_id, customer_id=customer_reference, amount_kobo=sale.vend_kobo,
            vend_reference=str(request.id), validation_reference=validation_reference)
        return result, None
    except (MonnifyBillsError, VtuError) as e:
        return {}, e
    except Exception as e:  # noqa: BLE001 -- anything unexpected is treated as ambiguous: hold the money, check later
        logger.exception("[bills] unexpected error vending %s via %s", request.id, name)
        return {}, MonnifyBillsError(f"unexpected: {e}", ambiguous=True)


async def _vend_with_failover(request, biller, sale, customer_reference, validation_reference, attempts):
    first = attempts[0]
    result: dict = {}
    error = None
    for index, name in enumerate(attempts):
        request.provider = name
        result, error = await _vend_once(name, biller, request, sale, customer_reference, validation_reference)
        if error is not None and name == "vtu" and getattr(error, "infra", False):
            # Their PLATFORM is unwell (unreadable reply, 5xx, timeout, database error text): count it even though the purchase itself is
            # held, so the supplier is paused after 1-2 of these instead of after dozens of customers are stuck behind it.
            incident_id = await supplier_health.note_infra_fault(name, fatal=bool(getattr(error, "fatal", False)), reason=getattr(error, "raw", "") or "")
            if incident_id:
                request.incident_id = incident_id
        if not _definite_provider_failure(name, result, error):
            await provider_router.note_success(name)
            break
        detail = getattr(error, "raw", None) or str((result or {}).get("responseMessage") or "")
        # "Product not supported" says THIS product is wrong, not that the supplier is down: it still fails over, but it must
        # not count towards switching the whole supplier off for everybody.
        tripped = False if bill_messages.is_catalogue_error(detail) else await provider_router.note_failure(name)
        logger.warning("[bills] %s could not serve request %s (%s)%s", name, request.id, detail, "; marking it down" if tripped else "")
        if index + 1 < len(attempts):
            request.failed_over_from = first
            try:
                from app.services.alert_service import raise_alert_soon
                raise_alert_soon(severity="warning", category="provider", dedupe_key=f"failover:{name}",
                                 title=f"{name.upper()} could not serve a purchase, switching to {attempts[index + 1].upper()}",
                                 detail={"supplier": name, "backup": attempts[index + 1], "reason": detail[:200]})
            except Exception:  # noqa: BLE001
                pass
    if _prov(request) == first:
        request.failed_over_from = None
    return result, error


DUPLICATE_WINDOW_SECONDS = 60


async def _request_by_key(db: AsyncSession, customer_id: uuid.UUID, key: str) -> BillPaymentRequest | None:
    return (await db.execute(
        select(BillPaymentRequest).where(BillPaymentRequest.customer_id == customer_id, BillPaymentRequest.idempotency_key == key)
    )).scalar_one_or_none()


async def pay_bill(
    db: AsyncSession, *,
    customer_id: uuid.UUID,
    biller_id: uuid.UUID,
    customer_reference: str,
    amount_kobo: int | None,
    quantity: int = 1,
    validation_reference: str | None = None,   # accepted for API compatibility, ignored — see _validate_for_vend
    initiated_by: InitiatedBy,
    officer_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,        # the app sends one key per purchase intent; a retry with the same key returns the original
) -> BillPaymentRequest:
    """
    Money-safe order of operations:

      1. Validate, then DEBIT the wallet and COMMIT a PENDING request. The
         customer's money is now reserved and durable, and a locked wallet
         can't be spent twice.
      2. Call Monnify (no database locks held while we wait on the network).
      3. Settle from what Monnify actually said:
           SUCCESS            -> COMPLETED
           FAILED / rejected  -> refund the debit, FAILED
           in progress, timeout, unknown -> stay PENDING with the money held;
                                 resolve_pending_bill() requeries later.
         If step 3 itself fails, the request simply stays PENDING and the
         resolver finishes it — a vend is never lost or paid for twice.
    """
    key = (idempotency_key or "").strip()[:80] or None
    if key:
        # A retry of a purchase we already took (the first call timed out, the customer tapped Pay again, the network
        # replayed the request): return the original. Never debit twice for one intent.
        existing = await _request_by_key(db, customer_id, key)
        if existing is not None:
            return existing

    biller = await db.get(Biller, biller_id)
    if not biller or not biller.is_active:
        raise ValueError("Biller not found or unavailable")

    await _enforce_director_rules(db, biller, customer_reference, amount_kobo)

    # Resolve the ACTUAL amount to charge. For fixed-price products
    # (data plans, education PINs) the biller's own price is authoritative
    # — we never trust whatever the client sent. For variable-amount
    # billers (airtime, electricity) the customer's typed amount is the
    # only source of truth, so it's required here.
    sale = bill_pricing.quote(biller, amount_kobo=amount_kobo, quantity=quantity)
    resolved_amount_kobo = sale.charge_kobo          # what the customer's wallet pays
    # Monnify's own limits for variable-amount products (airtime from ₦100, electricity from ₦1,000 ...)
    if not bill_pricing.is_fixed(biller):
        low, high = getattr(biller, "min_amount_kobo", None), getattr(biller, "max_amount_kobo", None)
        if low and sale.vend_kobo < low:
            raise ValueError(f"The minimum for this product is ₦{low / 100:,.0f}.")
        if high and sale.vend_kobo > high:
            raise ValueError(f"The maximum for this product is ₦{high / 100:,.0f}.")

    # Never sell a supplier plan below what it costs us (the supplier may have raised its price since the last sync).
    if _prov(biller) == "vtu" and sale.charge_kobo < sale.vend_kobo:
        logger.error("[bills] VTU plan %s would sell below cost (charge %s < cost %s): refusing", biller.id, sale.charge_kobo, sale.vend_kobo)
        raise ValueError("This plan is temporarily unavailable. Please choose another.")

    try:
        cfg = await bill_config.get_bills_config(db)
    except Exception:  # noqa: BLE001 -- routing must never block a purchase: fall back to the defaults (Monnify first)
        logger.exception("[bills] could not read the bills config for routing; using defaults")
        cfg = dict(bill_config.DEFAULTS)
    attempts = await provider_router.providers_for(biller, cfg)
    # Server-side validation: authoritative, ignores any client-supplied reference, and only yields one when Monnify says the
    # vend needs it. Only Monnify products have it (VTU plans and VTU-served airtime never do).
    vend_validation_reference = validated_name = validated_address = None
    if _prov(biller) == "monnify":
        vend_validation_reference, validated_name, validated_address = await _validate_for_vend(get_bills_provider(), biller, customer_reference)

    if not key:
        # Client sent no key (an old app version, an officer tool): still refuse an identical purchase made seconds ago.
        recent = (await db.execute(
            select(BillPaymentRequest.id).where(
                BillPaymentRequest.customer_id == customer_id, BillPaymentRequest.biller_id == biller_id,
                BillPaymentRequest.customer_reference == str(customer_reference).strip(),
                BillPaymentRequest.amount_kobo == resolved_amount_kobo,
                BillPaymentRequest.status.in_([BillPaymentStatus.PENDING, BillPaymentStatus.COMPLETED]),
                BillPaymentRequest.created_at > datetime.now(timezone.utc) - timedelta(seconds=DUPLICATE_WINDOW_SECONDS),
            ).limit(1)
        )).first()
        if recent:
            raise ValueError(bill_messages.DUPLICATE)

    # Balance pre-check — a cheap early exit; debit_wallet below is the real,
    # row-locked check.
    wallet = await get_or_create_wallet(db, customer_id)
    if wallet.balance_kobo < resolved_amount_kobo:
        raise ValueError("Insufficient wallet balance.")

    request = BillPaymentRequest(
        customer_id=customer_id,
        initiated_by=initiated_by,
        officer_id=officer_id,
        biller_id=biller_id,
        # Stored in full on purpose: the VTU reconciler matches this phone number against the supplier's history,
        # and customers and directors need to see the real phone / meter / smartcard number on receipts.
        # Only NIN and BVN are masked in this system (see identity_services).
        customer_reference=str(customer_reference).strip(),
        amount_kobo=resolved_amount_kobo,
        vend_amount_kobo=sale.vend_kobo,
        commission_kobo=sale.commission_kobo,
        markup_kobo=sale.markup_kobo,
        validation_reference=vend_validation_reference,
        validated_account_name=validated_name,
        customer_address=validated_address,
        provider=attempts[0],
        status=BillPaymentStatus.PENDING,
        idempotency_key=key,
    )
    db.add(request)
    try:
        await db.flush()
    except IntegrityError:
        # Two taps raced past the check above and the unique index caught the second one: hand back the first.
        await db.rollback()
        existing = await _request_by_key(db, customer_id, key) if key else None
        if existing is not None:
            return existing
        raise

    # ── 1. Reserve the money ──────────────────────────────────────
    try:
        await debit_wallet(
            db, wallet=wallet, amount_kobo=resolved_amount_kobo, category=TxCategory.CHARGE,
            reference=_debit_reference(request), description=f"{biller.name} — {biller.product_name}"[:250],
            initiated_by=officer_id or customer_id,
            related_entity_type="bill_payment", related_entity_id=request.id,
        )
    except HTTPException as e:
        # Insufficient balance (lost a race with another spend) or frozen wallet.
        raise ValueError(str(e.detail))
    # Record that we are ABOUT to call the supplier, durably, before doing it. A pending request that has no vend_sent_at was
    # never sent (the server restarted between the debit and the call) and can be refunded with certainty; one that has it may
    # have been delivered and is only ever settled from what the supplier says.
    request.vend_sent_at = datetime.now(timezone.utc)
    await db.commit()   # debit + PENDING request + "about to send" are now durable

    # ── 2. Vend (with a safe failover for airtime) ───────────────
    result, vend_error = await _vend_with_failover(request, biller, sale, customer_reference, vend_validation_reference, attempts)

    # ── 3. Settle ─────────────────────────────────────────────────
    try:
        if vend_error is not None and vend_error.ambiguous:
            # Timeout / dropped connection / 5xx: Monnify may have paid it.
            # Keep the money held and let the resolver requery.
            await _apply_outcome(db, request, "PENDING", {})
        elif vend_error is not None:
            # A definite rejection (could not connect, or the supplier said no).
            logger.warning("[bills] vend %s rejected: %s", request.id, vend_error.raw)
            await _apply_outcome(db, request, "FAILED", {"message": vend_error.message})
        else:
            await _apply_outcome(db, request, vend_outcome(result), result)
        await db.commit()
    except Exception:
        logger.exception("[bills] could not settle request %s — left PENDING for resolve_pending_bill()", request.id)
        await db.rollback()
        await db.refresh(request)

    # ── 4. Fast-settle for suppliers that acknowledge as "processing" (VTU) ────────
    # When the supplier queues the vend synchronously (returning "processing"), it typically
    # confirms within 2–4 seconds. Giving it a brief window allows the customer's PIN
    # modal ("Processing your payment…") to resolve directly to COMPLETED or FAILED,
    # preventing the jarring flash of an intermediate "Pending" badge on the receipt.
    if request.status == BillPaymentStatus.PENDING and _prov(request) == "vtu":
        for wait in (2.5, 2.0):
            await asyncio.sleep(wait)
            try:
                resolved = await resolve_pending_bill(db, request.id)
                if resolved is not None and resolved.status != BillPaymentStatus.PENDING:
                    request = resolved
                    break
            except Exception:
                pass

    return request


async def resolve_pending_bill(db: AsyncSession, request_id: uuid.UUID, *, history_cache_seconds: float = 0) -> BillPaymentRequest | None:
    """
    Settle a PENDING request. Safe to call any number of times, from anywhere (a status poll, the sweeper, a script): the row
    is locked while it runs and a refund can only ever happen once.

    Every pending payment now has an ending:
      * never sent to the supplier (server restarted mid-payment)  -> refunded after BILLS_NEVER_SENT_AFTER_SECONDS
      * supplier confirms success                                  -> COMPLETED (customer notified)
      * supplier confirms failure                                  -> refunded, FAILED (customer notified)
      * supplier cannot say, after BILLS_REVIEW_AFTER_MINUTES      -> flagged for a director, customer told we are checking
      * supplier still cannot say, after BILLS_AUTO_REFUND_AFTER_HOURS -> refunded to the customer, FAILED, director alerted
    The customer's money is never held without a deadline, and a purchase that MAY have been delivered is never refunded early.
    """
    request = (await db.execute(
        select(BillPaymentRequest).where(BillPaymentRequest.id == request_id)
        .with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if request is None or request.status != BillPaymentStatus.PENDING:
        await db.commit()   # release the lock
        return request

    now = datetime.now(timezone.utc)
    age_seconds = (now - request.created_at).total_seconds() if request.created_at else 0
    notify = age_seconds > 20          # the customer is not staring at the pay screen any more: tell them how it ended
    request.last_checked_at = now

    # 1. Never sent: nothing can have been bought, so a refund is certain to be right.
    if request.vend_sent_at is None and age_seconds >= settings.BILLS_NEVER_SENT_AFTER_SECONDS:
        logger.warning("[bills] request %s was debited but never sent to a supplier: refunding", request.id)
        await _apply_outcome(db, request, "FAILED", {"message": "never sent"}, notify=notify)
        await db.commit()
        return request

    # Was this purchase caught in a supplier incident (their platform was broken while it waited)? Then their silence is not evidence.
    incident = None
    if _prov(request) == "vtu":
        incident = await supplier_health.incident_for(db, "vtu", request.vend_sent_at or request.created_at)
        if incident is not None and request.incident_id is None:
            request.incident_id = incident.id
            if request.needs_review_at is None:
                request.needs_review_at = now
    if request.incident_id is not None:
        await _incident_note(db, request)

    # 2. Ask the supplier.
    result = None
    proven_absent = False
    if _prov(request) == "vtu":
        # The supplier cannot look a purchase up by our reference, so we match it in their wallet history.
        claimed_refs = set((await db.execute(
            select(BillPaymentRequest.provider_reference)
            .where(
                BillPaymentRequest.customer_reference == request.customer_reference,
                BillPaymentRequest.provider == "vtu",
                BillPaymentRequest.status == BillPaymentStatus.COMPLETED,
                BillPaymentRequest.provider_reference.isnot(None),
                BillPaymentRequest.id != request.id,
            )
        )).scalars().all())
        face_kobo = request.vend_amount_kobo or request.amount_kobo
        vtu = get_vtu_provider()
        if await provider_router.is_down("vtu"):
            found = None                 # paused for an incident: do not hammer a platform we know is broken
        else:
            found = await vtu.find_purchase(
                phone=request.customer_reference, since=request.created_at, exclude_references=claimed_refs,
                reference=request.provider_reference, amount_naira=face_kobo / 100, cache_seconds=history_cache_seconds,
            )
            fault = getattr(vtu, "last_fault", None)
            if found is None and fault is not None:
                # An unreadable history is itself a sign their platform is unwell: it counts towards pausing them.
                await supplier_health.note_infra_fault("vtu", fatal=bool(fault.fatal), reason=fault.raw)
        silent = bool(found and found.get("vendStatus") == "NOT_FOUND")
        # NOT_FOUND is NOT "failed": the history may simply not show it yet, or show it under a shape we cannot read. It becomes a
        # refund only (a) when the supplier was healthy throughout and the 24 h deadline below passes, or (b) when an incident
        # closed and the repaired history was PROVEN complete (every purchase we know was delivered reappeared in it).
        proven_absent = silent and incident is not None and supplier_health.silence_is_proof(incident, request.vend_sent_at)
        result = None if silent else found
    else:
        provider = get_bills_provider()
        for reference in _vend_references(request):
            try:
                result = await provider.requery_bill(reference)
                break
            except MonnifyBillsError as e:
                logger.info("[bills] requery of %s by %s failed: %s", request.id, reference, e.raw)

    if proven_absent:
        logger.warning("[bills] request %s absent from a history proven complete after incident %s: refunding", request.id, request.incident_id)
        await _apply_outcome(db, request, "FAILED", {"message": "not confirmed"}, notify=True)
        await db.commit()
        return request

    # 3. The supplier gave an answer: settle from it.
    if result is not None:
        try:
            await _apply_outcome(db, request, vend_outcome(result), result, notify=notify)
            if request.status == BillPaymentStatus.PENDING:
                _escalate_if_old(request, age_seconds)
            await db.commit()
        except Exception:
            logger.exception("[bills] could not settle pending request %s", request.id)
            await db.rollback()
            await db.refresh(request)
        return request

    # 4. The supplier cannot say. Give it until the deadline, then return the customer's money.
    # A payment caught in a supplier incident is held longer (BILLS_INCIDENT_HOLD_HOURS): the supplier may well have delivered while its
    # platform could not say so. After that cap the customer's money comes back and a director is told to check with the supplier.
    hard_deadline = (settings.BILLS_INCIDENT_HOLD_HOURS if request.incident_id else settings.BILLS_AUTO_REFUND_AFTER_HOURS) * 3600
    try:
        if hard_deadline and age_seconds >= hard_deadline:
            logger.error("[bills] request %s unconfirmed after %.1fh: refunding the customer", request.id, age_seconds / 3600)
            _alert_review(request, "An unconfirmed bill payment was refunded at the deadline: check it with the supplier",
                          hours=round(age_seconds / 3600, 1), supplier=_prov(request), incident=str(request.incident_id) if request.incident_id else None)
            await _apply_outcome(db, request, "FAILED", {"message": "not confirmed"}, notify=True)
        else:
            _escalate_if_old(request, age_seconds)
        await db.commit()
    except Exception:
        logger.exception("[bills] could not update pending request %s", request.id)
        await db.rollback()
        await db.refresh(request)
    return request


async def _incident_note(db: AsyncSession, request: BillPaymentRequest) -> None:
    """Tell the customer, once, that a supplier problem (not their money) is why this is slow, and when the money comes back."""
    if request.status != BillPaymentStatus.PENDING or request.failure_reason in (bill_messages.SUPPLIER_INCIDENT, TOKEN_NOTE):
        return
    request.failure_reason = bill_messages.SUPPLIER_INCIDENT
    await _notify_customer(db, request, "Your data purchase is being confirmed", bill_messages.SUPPLIER_INCIDENT)


def _escalate_if_old(request: BillPaymentRequest, age_seconds: float) -> None:
    """After BILLS_REVIEW_AFTER_MINUTES still pending: flag it once for a director and tell the customer, in plain words,
    that we are checking and when their money comes back if it cannot be completed. Electricity waiting for a token keeps its
    own wording."""
    review_minutes = settings.BILLS_REVIEW_AFTER_MINUTES if _prov(request) == "vtu" else settings.BILLS_REVIEW_AFTER_MINUTES_MONNIFY
    if age_seconds < review_minutes * 60 or request.status != BillPaymentStatus.PENDING:
        return
    if request.needs_review_at is None:
        request.needs_review_at = datetime.now(timezone.utc)
        if request.incident_id is None:        # an incident raises ONE alert for all of its payments, not one per payment
            _alert_review(request, "A bill payment has been pending for a long time and needs a human check",
                          minutes=int(age_seconds / 60), supplier=_prov(request))
    if request.failure_reason != TOKEN_NOTE and request.incident_id is None:
        request.failure_reason = REVIEW_NOTE


async def backfill_missing_token(db: AsyncSession, request: BillPaymentRequest) -> BillPaymentRequest:
    """
    A COMPLETED electricity purchase whose token was never saved (the provider
    sent it in a shape we did not read, or only after the first response):
    ask the provider again and store the token. Only the token is written —
    status and money are never touched here. Safe to call repeatedly; it does
    nothing once a token is stored or for non-electricity products.
    """
    if request.status != BillPaymentStatus.COMPLETED or request.token:
        return request
    biller = await db.get(Biller, request.biller_id)
    if not biller or biller.category != BillerCategory.ELECTRICITY:
        return request

    provider = get_bills_provider()
    for reference in _vend_references(request):
        try:
            result = await provider.requery_bill(reference)
        except MonnifyBillsError as e:
            logger.info("[bills] token requery of %s by %s failed: %s", request.id, reference, e.raw)
            continue
        token = _extract_token(result) if isinstance(result, dict) else None
        if token:
            request.token = token
            request.units = _read_units(result) or request.units
            if request.failure_reason == NO_TOKEN_NOTE:
                request.failure_reason = None          # the token did arrive after all
            await db.commit()
            logger.info("[bills] recovered missing token for request %s", request.id)
            return request
    return request



def _recheck_gap_seconds(age_seconds: float) -> float:
    """How long to leave a pending payment alone between supplier checks: often when it is new, gently when it is old,
    but never 'never' (the old sweeper stopped looking after 3 days)."""
    if age_seconds < 3600:
        return 90
    if age_seconds < 24 * 3600:
        return 600
    return 1800


async def sweep_pending_bills(db: AsyncSession, *, limit: int = 100) -> dict:
    """
    Settle PENDING bill payments without waiting for the customer to reopen the app. EVERY pending payment is covered, however
    old: the least recently checked goes first, and each is re-checked on a back-off so a long list cannot starve newer
    payments or hammer the supplier. Prepaid electricity stuck without a token for over 30 minutes alerts the directors ONCE;
    it is never auto-refunded because the provider said SUCCESS.
    """
    from app.core.redis_client import get_redis
    from app.models.notification import NotificationType
    from app.models.user import User, UserRole
    from app.services.notification_service import send_notification

    now = datetime.now(timezone.utc)
    candidates = (await db.execute(
        select(BillPaymentRequest.id, BillPaymentRequest.created_at, BillPaymentRequest.last_checked_at)
        .where(BillPaymentRequest.status == BillPaymentStatus.PENDING,
               BillPaymentRequest.created_at < now - timedelta(seconds=30))
        .order_by(func.coalesce(BillPaymentRequest.last_checked_at, BillPaymentRequest.created_at))
        .limit(limit * 4)
    )).all()
    ids = []
    for rid, created, checked in candidates:
        if checked is not None and (now - checked).total_seconds() < _recheck_gap_seconds((now - created).total_seconds()):
            continue
        ids.append(rid)
        if len(ids) >= limit:
            break
    settled = alerted = 0
    for rid in ids:
        try:
            request = await resolve_pending_bill(db, rid, history_cache_seconds=60)   # one history read serves the whole sweep
        except Exception:
            logger.exception("[bills] sweep could not resolve %s", rid)
            await db.rollback()
            continue
        if request is None:
            continue
        if request.status != BillPaymentStatus.PENDING:
            settled += 1
            continue
        if request.failure_reason == TOKEN_NOTE and (now - request.created_at).total_seconds() > TOKEN_ALERT_AFTER_SECONDS:
            try:
                first = await get_redis().set(f"bills:token-alert:{request.id}", "1", nx=True, ex=7 * 86400)
            except Exception:  # noqa: BLE001
                first = False
            if first:
                directors = (await db.execute(select(User.id).where(User.role == UserRole.DIRECTOR))).scalars().all()
                for uid in directors:
                    await send_notification(
                        db, user_id=uid, title="Electricity token delayed",
                        body=f"A prepaid electricity payment of N{request.amount_kobo / 100:,.2f} has been paid for over 30 minutes with no token. Provider reference: {request.id}. Please contact Monnify.",
                        type=NotificationType.INFO, related_entity_id=request.id, deep_link_url="/director/journal",
                    )
                await db.commit()
                alerted += 1
    # Purchases already marked complete that never got a token (older behaviour): keep asking for it.
    recovered = 0
    missing = (await db.execute(
        select(BillPaymentRequest).where(
            BillPaymentRequest.status == BillPaymentStatus.COMPLETED, BillPaymentRequest.token.is_(None),
            BillPaymentRequest.completed_at > now - timedelta(hours=24))
        .order_by(BillPaymentRequest.completed_at).limit(limit)
    )).scalars().all()
    for request in missing:
        try:
            if (await backfill_missing_token(db, request)).token:
                recovered += 1
        except Exception:
            logger.exception("[bills] sweep could not recover the token for %s", request.id)
            await db.rollback()
    return {"checked": len(ids), "settled": settled, "alerted": alerted, "tokens_recovered": recovered}
