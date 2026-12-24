from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import DirectorOrAdmin
from app.services import maintenance
from app.services.settings_service import set_config_value

router = APIRouter(tags=["maintenance"])


class MaintenanceBody(BaseModel):
    on: bool
    message: Optional[str] = Field(None, max_length=300)
    eta: Optional[str] = Field(None, max_length=40)   # ISO time the directors expect to be back, optional
    kind: Literal["hard", "soft"] = "hard"           # hard: pause the app. soft: ask everyone who is signed in to log out


@router.get("/maintenance")
async def get_maintenance(db: AsyncSession = Depends(get_db)):
    """Public: the app asks this, even before sign-in, to know whether to show the maintenance screen."""
    s = await maintenance.state(db)
    return {"on": s["on"], "message": s["message"], "eta": s["eta"], "started_at": s["started_at"], "kind": s["kind"]}


@router.put("/maintenance")
async def set_maintenance(body: MaintenanceBody, director: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    """Director: turn maintenance on or off. Directors and admins keep full access while it is on."""
    await set_config_value(db, key="maintenance_mode", value="true" if body.on else "false", updated_by=director.id)
    await set_config_value(db, key="maintenance_message", value=(body.message or "").strip(), updated_by=director.id)
    await set_config_value(db, key="maintenance_eta", value=(body.eta or "").strip(), updated_by=director.id)
    await set_config_value(db, key="maintenance_kind", value=body.kind if body.on else "hard", updated_by=director.id)
    await set_config_value(db, key="maintenance_started_at", value=datetime.now(timezone.utc).isoformat() if body.on else "", updated_by=director.id)
    maintenance.invalidate()
    s = await maintenance.state(db)
    return {"on": s["on"], "message": s["message"], "eta": s["eta"], "started_at": s["started_at"], "kind": s["kind"]}


@router.get("/maintenance/online")
async def who_is_online(director: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    """Director: who is signed in right now (seen in the last 5 minutes), and, while a "please log out" maintenance is on, who has not logged out yet."""
    from sqlalchemy import text
    s = await maintenance.state(db)
    since = datetime.now(timezone.utc).timestamp() - 300
    cutoff = datetime.fromtimestamp(since, tz=timezone.utc)
    rows = (await db.execute(text(
        "SELECT u.id::text, u.full_name, u.role::text, max(a.at) AS last_seen FROM access_events a JOIN users u ON u.id = a.user_id "
        "WHERE a.at >= :c AND u.role::text NOT IN ('director','admin') GROUP BY u.id, u.full_name, u.role ORDER BY last_seen DESC LIMIT 200"), {"c": cutoff})).all()
    started = s["started_at"]
    out_ids: set[str] = set()
    if s["on"] and started:
        try:
            t0 = datetime.fromisoformat(started)
            out_ids = {r[0] for r in (await db.execute(text("SELECT DISTINCT user_id::text FROM access_events WHERE route LIKE '%/auth/logout' AND at >= :t AND user_id IS NOT NULL"), {"t": t0})).all()}
        except ValueError:
            pass
    people = [{"id": r[0], "name": r[1], "role": r[2], "last_seen": r[3].isoformat(), "logged_out": r[0] in out_ids} for r in rows]
    return {"on": s["on"], "kind": s["kind"], "online": len(people), "still_signed_in": sum(1 for p in people if not p["logged_out"]), "people": people}
