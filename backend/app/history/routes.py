"""GET /api/v1/history — the single History feed."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import ServiceBuyer
from app.history import service as svc

router = APIRouter(prefix="/history", tags=["history"])


@router.get("")
async def history(user: ServiceBuyer, customer_id: uuid.UUID | None = Query(None),
                  limit: int = Query(80, ge=1, le=200), db: AsyncSession = Depends(get_db)):
    role = user.role.value if hasattr(user.role, "value") else str(user.role)
    on_behalf = role == "officer" and customer_id is not None and customer_id != user.id
    target = customer_id if on_behalf else user.id      # officers and workers without a customer_id see their own history
    return await svc.build_feed(db, actor_id=user.id, is_officer=on_behalf, customer_id=target, limit=limit)
