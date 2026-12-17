"""How a worker-handled job moved through its stages, for the director's Service Worker Command.

Stages a job passes through:  initiated (waiting in the pool) -> picked up by a worker (processing) -> [awaiting provider] -> completed | failed.
The dates come from the job itself and from its audit events (claimed, sent_to_provider, awaiting_outcome, resolved, refunded ...), so what a
director sees is what actually happened, not a guess.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.job_pool_event import JobPoolEvent
from app.models.manual_service_request import ManualServiceRequest, ManualServiceStatus
from app.models.user import User

AWAITING_EVENTS = ("sent_to_provider", "provider_send_unclear", "awaiting_outcome")

STAGE_LABEL = {"pending": "Waiting to be picked up", "processing": "Being processed", "awaiting_provider": "Awaiting provider",
               "completed": "Completed", "failed": "Failed"}
EVENT_LABEL = {"claimed": "Picked up by a worker", "sent_to_provider": "Sent to the provider", "provider_send_unclear": "Sent to the provider (answer unclear)",
               "awaiting_outcome": "Moved to awaiting outcome", "resolved": "Worker submitted the result", "sla_reclaimed": "Took too long, returned to the pool",
               "referral_expired": "Referral expired, opened to all workers", "refunded": "Customer refunded", "expired_refunded": "Expired, customer refunded"}


def stage_of(job: ManualServiceRequest) -> str:
    s = job.status.value if hasattr(job.status, "value") else str(job.status)
    return {"successful": "completed", "failed": "failed", "processing": "processing", "awaiting_provider": "awaiting_provider"}.get(s, "pending")


def _secs(a: datetime | None, b: datetime | None) -> int | None:
    return max(0, int((b - a).total_seconds())) if a and b else None


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


async def awaiting_since(db: AsyncSession, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, datetime]:
    """When each job (that is awaiting the provider) was handed over: the latest hand-over event."""
    if not job_ids:
        return {}
    rows = (await db.execute(select(JobPoolEvent.job_id, JobPoolEvent.created_at)
                             .where(JobPoolEvent.job_id.in_(job_ids), JobPoolEvent.event_type.in_(AWAITING_EVENTS))
                             .order_by(JobPoolEvent.created_at))).all()
    out: dict[uuid.UUID, datetime] = {}
    for jid, at in rows:
        out[jid] = at                       # ascending, so the last one wins
    return out


def list_fields(job: ManualServiceRequest, awaiting_at: datetime | None, now: datetime | None = None) -> dict:
    """The few timing fields each job card in the list needs."""
    now = now or datetime.now(timezone.utc)
    stage = stage_of(job)
    since = {"pending": job.created_at, "processing": job.claimed_at or job.created_at, "awaiting_provider": awaiting_at or job.updated_at or job.created_at}.get(stage)
    final = stage in ("completed", "failed")
    return {"stage": stage, "stage_label": STAGE_LABEL[stage], "stage_since": _iso(since),
            "done_at": _iso(job.completed_at) if final else None,
            "took_seconds": _secs(job.created_at, job.completed_at) if final else None,
            "open_seconds": None if final else _secs(job.created_at, now)}


async def timeline(db: AsyncSession, job: ManualServiceRequest, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    stage = stage_of(job)
    final = stage in ("completed", "failed")
    events = (await db.execute(select(JobPoolEvent).where(JobPoolEvent.job_id == job.id).order_by(JobPoolEvent.created_at))).scalars().all()
    actor_ids = {e.actor_id for e in events if e.actor_id} | {i for i in (job.claimed_by_id, job.user_id) if i}
    names = {u.id: u for u in (await db.execute(select(User).where(User.id.in_(actor_ids)))).scalars().all()} if actor_ids else {}
    worker = names.get(job.claimed_by_id) if job.claimed_by_id else None
    customer = names.get(job.user_id)

    first_claim = next((e.created_at for e in events if e.event_type == "claimed"), None) or job.claimed_at
    handed_over = next((e.created_at for e in reversed(events) if e.event_type in AWAITING_EVENTS), None)
    went_awaiting = handed_over is not None or stage == "awaiting_provider"
    if stage == "awaiting_provider" and handed_over is None:
        handed_over = job.updated_at or job.created_at

    # (key, label, at, reached?)
    seq: list[dict] = [{"key": "initiated", "label": "Request initiated", "at": job.created_at}]
    if first_claim or stage in ("processing", "awaiting_provider", "completed", "failed"):
        who = f" by {worker.full_name}" if worker and worker.full_name else ""
        seq.append({"key": "claimed", "label": f"Picked up{who}", "at": first_claim})
    if went_awaiting:
        seq.append({"key": "awaiting_provider", "label": "Sent to the provider, awaiting the outcome", "at": handed_over})
    if final:
        seq.append({"key": stage, "label": "Completed successfully" if stage == "completed" else "Failed, customer refunded", "at": job.completed_at})
    else:
        seq.append({"key": "outcome", "label": "Outcome", "at": None})

    steps = []
    current_key = {"pending": "initiated", "processing": "claimed", "awaiting_provider": "awaiting_provider"}.get(stage)
    for i, st in enumerate(seq):
        nxt_at = next((s["at"] for s in seq[i + 1:] if s["at"]), None)
        if final:
            state = "done"
        elif st["key"] == current_key:
            state = "current"
        elif st["at"]:
            state = "done"
        else:
            state = "upcoming"
        took = _secs(st["at"], nxt_at if state == "done" else (now if state == "current" else None))
        steps.append({"key": st["key"], "label": st["label"], "state": state, "at": _iso(st["at"]), "seconds_in_step": took})
    if stage in ("completed", "failed"):
        steps[-1]["seconds_in_step"] = None

    base = list_fields(job, handed_over, now)
    ev = [{"type": e.event_type, "label": EVENT_LABEL.get(e.event_type, e.event_type.replace("_", " ").capitalize()), "at": _iso(e.created_at),
           "actor": (names[e.actor_id].full_name if e.actor_id in names else None)} for e in events]
    return {
        "job": {"id": str(job.id), "service_category": job.service_category, "service_type": job.service_type, "price_kobo": job.price_kobo,
                "customer_name": customer.full_name if customer else None, "worker_name": worker.full_name if worker else None,
                "worker_type": job.worker_type or ("affiliated" if worker else None), "commission_kobo": job.worker_commission_kobo,
                "commission_status": job.commission_status.value if hasattr(job.commission_status, "value") else str(job.commission_status),
                "created_at": _iso(job.created_at), "claimed_at": _iso(job.claimed_at), "completed_at": _iso(job.completed_at),
                "dispute_id": str(job.dispute_id) if job.dispute_id else None, "note": job.worker_additional_info if stage == "awaiting_provider" else None},
        **base, "initiated_at": _iso(job.created_at), "steps": steps, "events": ev,
    }
