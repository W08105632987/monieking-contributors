"""Bills Operations Center (director only): health, stuck payments, reconciliation against the Monnify wallet, and a searchable
timeline of every airtime, data and bill payment. Reads are free; the three actions are audited and need a written reason."""
import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import DirectorOnly
from app.models.bill_center import BillReconAck, BillReconRun
from app.services import bill_reconciliation as recon
from app.services import bills_center_service as svc
from app.services import wallet_events
from app.utils.audit import log_action

router = APIRouter(prefix="/director/bills-center", tags=["bills-center"])


def _period(start: date | None, end: date | None) -> tuple[date, date]:
    from app.services.monnify_center_service import WAT
    today = datetime.now(WAT).date()
    end = end or today
    start = start or end - timedelta(days=1)
    if start > end:
        raise HTTPException(status_code=422, detail="The start date is after the end date.")
    if (end - start).days > 31:
        raise HTTPException(status_code=422, detail="Reconcile at most 31 days at a time.")
    return start, end


@router.get("/overview")
async def overview(director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await svc.overview(db)


@router.get("/queue")
async def queue(director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await svc.queue(db)


@router.get("/search")
async def search(director: DirectorOnly, q: str = Query(..., min_length=3, max_length=80), db: AsyncSession = Depends(get_db)):
    return await svc.search(db, q)


@router.get("/payments/{request_id}")
async def payment_detail(request_id: uuid.UUID, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await svc.detail(db, request_id)


class Decision(BaseModel):
    note: str = Field(..., min_length=10, max_length=300)
    supplier_reference: str | None = Field(None, max_length=120)


@router.post("/payments/{request_id}/recheck")
async def recheck(request_id: uuid.UUID, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await svc.recheck(db, request_id, director)


@router.post("/payments/{request_id}/refund")
async def refund(request_id: uuid.UUID, body: Decision, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await svc.force_refund(db, request_id, director, body.note)


@router.post("/payments/{request_id}/complete")
async def complete(request_id: uuid.UUID, body: Decision, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await svc.force_complete(db, request_id, director, body.note, body.supplier_reference)


@router.get("/incidents")
async def incident_list(director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await svc.incidents(db)


@router.get("/incidents/{incident_id}")
async def incident_detail(incident_id: uuid.UUID, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await svc.incident_detail(db, incident_id)


@router.get("/incidents/{incident_id}/export.csv")
async def incident_export(incident_id: uuid.UUID, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    from fastapi.responses import Response
    return Response(await svc.incident_csv(db, incident_id), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="incident-{incident_id}.csv"'})


class BulkItem(BaseModel):
    id: uuid.UUID
    decision: str = Field(..., pattern="^(delivered|refund)$")
    supplier_reference: str | None = Field(None, max_length=120)


class BulkResolve(BaseModel):
    note: str = Field(..., min_length=10, max_length=300)
    items: list[BulkItem] = Field(..., max_length=500)
    dry_run: bool = True          # safe by default: nothing changes until the caller says dry_run=false


@router.post("/incidents/{incident_id}/resolve-bulk")
async def incident_resolve_bulk(incident_id: uuid.UUID, body: BulkResolve, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await svc.bulk_resolve(db, incident_id, director, [i.model_dump() for i in body.items], body.note, dry_run=body.dry_run)


class IncidentClose(BaseModel):
    note: str = Field(..., min_length=10, max_length=300)


@router.post("/incidents/{incident_id}/mark-resolved")
async def incident_mark_resolved(incident_id: uuid.UUID, body: IncidentClose, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await svc.mark_incident_resolved(db, incident_id, director, body.note)


@router.get("/wallet-events")
async def wallet_event_list(director: DirectorOnly, direction: str | None = Query(None, pattern="^(debit|credit)$"),
                            matched: str | None = Query(None, pattern="^(yes|no)$"), limit: int = Query(50, ge=1, le=200),
                            offset: int = Query(0, ge=0), db: AsyncSession = Depends(get_db)):
    return await svc.events(db, direction=direction, matched=matched, limit=limit, offset=offset)


@router.post("/wallet-events/import-statement")
async def import_statement(director: DirectorOnly, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    """A Monnify wallet statement CSV (Balances > Download Statement). Safe to upload twice: each line is stored once."""
    raw = await file.read(5_000_001)
    if len(raw) > 5_000_000:
        raise HTTPException(status_code=413, detail="That file is over 5 MB. Download a shorter period.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    result = await wallet_events.import_statement(db, text)
    await log_action(db, actor_id=director.id, action="bill_center.import_statement", entity_type="monnify_wallet_events", entity_id="statement",
                     new_value={k: result[k] for k in ("rows", "new", "problem_count")})
    await db.commit()
    return result


@router.post("/reconcile")
async def run(director: DirectorOnly, start: date | None = None, end: date | None = None, db: AsyncSession = Depends(get_db)):
    s, e = _period(start, end)
    return await recon.run_reconciliation(db, s, e, actor_id=director.id)


@router.get("/reconcile/runs")
async def runs(director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(BillReconRun).order_by(BillReconRun.created_at.desc()).limit(30))).scalars().all()
    return [{"id": str(r.id), "ran_at": r.created_at.isoformat(), "period_start": r.period_start.isoformat(), "period_end": r.period_end.isoformat(), "summary": r.summary} for r in rows]


@router.get("/reconcile/runs/{run_id}")
async def run_detail(run_id: uuid.UUID, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    r = await db.get(BillReconRun, run_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Run not found")
    acks = {a.finding_key: a.note for a in (await db.execute(select(BillReconAck))).scalars().all()}
    findings = [{**f, "acknowledged": f["key"] in acks, "ack_note": acks.get(f["key"])} for f in r.findings]
    return {"id": str(r.id), "ran_at": r.created_at.isoformat(), "period_start": r.period_start.isoformat(), "period_end": r.period_end.isoformat(), "summary": r.summary, "findings": findings}


class Ack(BaseModel):
    key: str = Field(..., min_length=3, max_length=160)
    kind: str = Field(..., min_length=3, max_length=40)
    note: str = Field(..., min_length=5, max_length=300)


@router.post("/reconcile/acknowledge")
async def acknowledge(body: Ack, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Close a finding with a written reason (for example 'Monnify reversed it on 29 Nov, ref ...')."""
    existing = await db.get(BillReconAck, body.key)
    if existing:
        existing.note, existing.acked_by = body.note, director.id
    else:
        db.add(BillReconAck(finding_key=body.key, kind=body.kind, note=body.note, acked_by=director.id))
    await log_action(db, actor_id=director.id, action="bill_center.acknowledge", entity_type="bill_recon_finding", entity_id=body.key[:100], new_value={"note": body.note})
    await db.commit()
    return {"ok": True}
