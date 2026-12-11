import uuid
from datetime import date, datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import DirectorOrAdmin
from app.models.settings import SystemConfig, PendingRateChange, PendingRateChangeStatus
from app.schemas.settings import (
    SystemConfigItem, SystemConfigUpdate,
    RateChangeRequest, RateChangePreview, PendingRateChangeResponse, RateChangeEditRequest, CompanyYearUpdate,
)
from app.services import company_year as CY
from app.services import settings_registry as REG
from app.services.settings_service import get_config_value, set_config_value
from app.utils.audit import log_action

router = APIRouter(prefix="/settings", tags=["settings"])

# Keys that require the deferred-change flow instead of an immediate PATCH —
# these affect a per-customer number that's already locked in for the year.
DEFERRED_KEYS = {"food_card_rate_kobo"}


# ── Plain immediate settings ────────────────────────────────────
@router.get("/sms-fee")
async def get_sms_fee(db: AsyncSession = Depends(get_db)):
    """Fetch the active monthly SMS subscription fee configured by Directors."""
    from app.services.sms_service import get_fee_kobo
    fee_kobo = await get_fee_kobo(db)
    return {
        "sms_fee_per_sms_kobo": fee_kobo,
        "sms_fee_per_sms_naira": fee_kobo / 100,
        # kept so older app versions don't break; nothing is billed monthly any more
        "monthly_sms_fee_kobo": 0,
        "monthly_sms_fee_naira": 0,
    }


@router.get("/food-card-window")
async def get_food_card_window(db: AsyncSession = Depends(get_db)):
    """Fetch food card enrollment window for customer and portal awareness."""
    open_from = await get_config_value(db, "food_card_open_from", default="2026-01-01")
    open_until = await get_config_value(db, "food_card_open_until", default="2026-11-30")
    try:
        rate_kobo = int(await get_config_value(db, "food_card_rate_kobo", default="100000"))
    except (TypeError, ValueError):
        rate_kobo = 100000
    today = datetime.now(timezone.utc).date()

    is_open = True
    if open_from:
        try:
            if today < date.fromisoformat(open_from):
                is_open = False
        except ValueError:
            pass
    if open_until:
        try:
            if today > date.fromisoformat(open_until):
                is_open = False
        except ValueError:
            pass

    return {
        "open_from": open_from,
        "open_until": open_until,
        "is_open": is_open,
        "today": str(today),
        # The live daily rate, so no screen has to hard-code a number that a director can change.
        "rate_kobo": rate_kobo,
    }


@router.get("/registry")
async def settings_registry(director: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    """Everything the Business Settings page renders: groups, each setting with its current value, limits,
    plain-language explanation and any other screen that can change the same value."""
    rows = {r.key: r for r in (await db.execute(select(SystemConfig).where(SystemConfig.key.in_(list(REG.BY_KEY))))).scalars().all()}
    items = [REG.to_public(d, rows[d.key].value if d.key in rows else None, rows[d.key].updated_at if d.key in rows else None) for d in REG.DEFS]
    return {"groups": REG.GROUPS, "settings": items, "retired": [{"key": k, "why": v} for k, v in REG.RETIRED.items()]}


async def _company_year_payload(db: AsyncSession, today: date) -> dict:
    cy = await CY.load(db)
    scheduled = (await db.execute(select(PendingRateChange).where(PendingRateChange.status == PendingRateChangeStatus.SCHEDULED))).scalars().all()
    return {
        "year_end": CY.fmt_md(cy.end),
        "year_start": CY.fmt_md(cy.start),
        "start_is_auto": cy.start_is_auto,
        "next_year_start": CY.next_year_start(today, cy.start).isoformat(),
        "scheduled_changes": [{"id": str(c.id), "setting_key": c.setting_key, "effective_date": c.effective_date.isoformat(),
                               "customers_told": c.notified_at is not None} for c in scheduled],
    }


@router.get("/company-year")
async def get_company_year(director: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    """The company's official year-end and year-start, which decide when "next year" changes take effect.
    (The cooperative has its own year-end in the cooperative settings and does not use this.)"""
    return await _company_year_payload(db, datetime.now(timezone.utc).date())


@router.put("/company-year")
async def set_company_year(body: CompanyYearUpdate, director: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    """Set the year-end (and optionally the year-start; blank means the day after the year-end). Changes already
    scheduled for next year move to the new year-start, except ones customers were already told about."""
    today = datetime.now(timezone.utc).date()
    try:
        cy = await CY.save(db, year_end=body.year_end, year_start=body.year_start, actor_id=director.id)
    except CY.CompanyYearError as e:
        raise HTTPException(status_code=422, detail=str(e))
    result = await CY.redate_scheduled(db, today=today, start=cy.start, actor_id=director.id)
    out = await _company_year_payload(db, today)
    out.update(result)
    return out


@router.get("", response_model=list[SystemConfigItem])
async def list_settings(director: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SystemConfig).order_by(SystemConfig.key))
    return result.scalars().all()


@router.patch("/{key}", response_model=SystemConfigItem)
async def update_setting(
    key: str,
    body: SystemConfigUpdate,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
):
    if key in DEFERRED_KEYS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"'{key}' can't be changed immediately — it affects an already-locked-in "
                "customer rate. Use POST /settings/rate-changes instead; the change will "
                "take effect when the next company year starts."
            ),
        )
    if key in REG.RETIRED:
        raise HTTPException(status_code=400, detail=REG.RETIRED[key])
    d = REG.BY_KEY.get(key)
    if d is None:
        raise HTTPException(status_code=400, detail=f"'{key}' is not an editable business setting.")
    try:
        value = REG.validate(d, body.value)
    except REG.SettingError as e:
        raise HTTPException(status_code=422, detail=str(e))
    # Enrollment dates must stay in order (checked against the other date as it is stored now).
    if key in ("food_card_open_from", "food_card_open_until"):
        other_key = "food_card_open_until" if key == "food_card_open_from" else "food_card_open_from"
        other = await get_config_value(db, other_key, default=REG.BY_KEY[other_key].default)
        a, b = (value, other) if key == "food_card_open_from" else (other, value)
        if a and b and a > b:
            raise HTTPException(status_code=422, detail="The enrollment opening date must be on or before the closing date.")
    try:
        row = await set_config_value(db, key=key, value=value, updated_by=director.id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return row


# ── Deferred rate changes ───────────────────────────────────────
@router.post("/rate-changes/preview", response_model=RateChangePreview)
async def preview_rate_change(
    body: RateChangeRequest,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
):
    if body.setting_key not in DEFERRED_KEYS:
        raise HTTPException(status_code=400, detail=f"'{body.setting_key}' does not use the deferred-change flow")

    current_value = await get_config_value(db, body.setting_key)
    if current_value is None:
        raise HTTPException(status_code=404, detail="Unknown setting key")

    today = datetime.now(timezone.utc).date()
    effective_date = await CY.next_effective_date(db, today)

    return RateChangePreview(
        setting_key=                     body.setting_key,
        current_value_kobo=              int(current_value),
        new_value_kobo=                  body.new_value_kobo,
        effective_date=                  effective_date,
        days_until_effective=            (effective_date - today).days,
        customers_will_be_notified_on=   effective_date - timedelta(days=1),
    )


@router.post("/rate-changes", response_model=PendingRateChangeResponse, status_code=201)
async def create_rate_change(
    body: RateChangeRequest,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
):
    if body.setting_key not in DEFERRED_KEYS:
        raise HTTPException(status_code=400, detail=f"'{body.setting_key}' does not use the deferred-change flow")

    current_value = await get_config_value(db, body.setting_key)
    if current_value is None:
        raise HTTPException(status_code=404, detail="Unknown setting key")

    # Enforce "one active pending change per setting" at the app level too
    # (the DB also has a partial unique index as a hard backstop)
    existing = await db.execute(
        select(PendingRateChange).where(
            PendingRateChange.setting_key == body.setting_key,
            PendingRateChange.status == PendingRateChangeStatus.SCHEDULED,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail="A change is already scheduled for this setting. Edit or cancel it instead of creating a new one.",
        )

    today = datetime.now(timezone.utc).date()
    effective_date = await CY.next_effective_date(db, today)

    change = PendingRateChange(
        setting_key=        body.setting_key,
        current_value_kobo= int(current_value),
        new_value_kobo=      body.new_value_kobo,
        effective_date=      effective_date,
        created_by=           director.id,
    )
    db.add(change)
    await db.flush()

    await log_action(
        db,
        actor_id=    director.id,
        action=      "rate_change.scheduled",
        entity_type= "pending_rate_change",
        entity_id=   str(change.id),
        new_value=   {"setting_key": body.setting_key, "new_value_kobo": body.new_value_kobo, "effective_date": str(effective_date)},
    )

    resp = PendingRateChangeResponse.model_validate(change)
    resp.days_until_effective = (effective_date - today).days
    return resp


@router.get("/rate-changes", response_model=list[PendingRateChangeResponse])
async def list_rate_changes(director: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(PendingRateChange).order_by(PendingRateChange.created_at.desc()))
    rows = result.scalars().all()
    today = datetime.now(timezone.utc).date()
    out = []
    for row in rows:
        resp = PendingRateChangeResponse.model_validate(row)
        if row.status == PendingRateChangeStatus.SCHEDULED:
            resp.days_until_effective = (row.effective_date - today).days
        out.append(resp)
    return out


@router.patch("/rate-changes/{change_id}", response_model=PendingRateChangeResponse)
async def edit_rate_change(
    change_id: uuid.UUID,
    body: RateChangeEditRequest,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(PendingRateChange).where(PendingRateChange.id == change_id))
    change = result.scalar_one_or_none()
    if not change:
        raise HTTPException(status_code=404, detail="Pending rate change not found")
    if change.status != PendingRateChangeStatus.SCHEDULED:
        raise HTTPException(status_code=400, detail=f"Can't edit a change that is already {change.status.value}")
    if change.notified_at is not None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Customers were already notified of this change — the number they were "
                "told can't be silently changed now. Contact engineering to issue a correction notice instead."
            ),
        )

    old_value = change.new_value_kobo
    change.new_value_kobo = body.new_value_kobo
    await db.flush()

    await log_action(
        db,
        actor_id=    director.id,
        action=      "rate_change.edited",
        entity_type= "pending_rate_change",
        entity_id=   str(change.id),
        old_value=   {"new_value_kobo": old_value},
        new_value=   {"new_value_kobo": body.new_value_kobo},
    )

    today = datetime.now(timezone.utc).date()
    resp = PendingRateChangeResponse.model_validate(change)
    resp.days_until_effective = (change.effective_date - today).days
    return resp


@router.delete("/rate-changes/{change_id}", status_code=200)
async def cancel_rate_change(
    change_id: uuid.UUID,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(PendingRateChange).where(PendingRateChange.id == change_id))
    change = result.scalar_one_or_none()
    if not change:
        raise HTTPException(status_code=404, detail="Pending rate change not found")
    if change.status != PendingRateChangeStatus.SCHEDULED:
        raise HTTPException(status_code=400, detail=f"Can't cancel a change that is already {change.status.value}")
    if change.notified_at is not None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Customers were already notified of this change — it can no longer be "
                "silently cancelled. Contact engineering to issue a correction notice instead."
            ),
        )

    change.status       = PendingRateChangeStatus.CANCELLED
    change.cancelled_by = director.id
    change.cancelled_at = datetime.now(timezone.utc)
    await db.flush()

    await log_action(
        db,
        actor_id=    director.id,
        action=      "rate_change.cancelled",
        entity_type= "pending_rate_change",
        entity_id=   str(change.id),
    )

    return {"message": "Pending rate change cancelled"}
