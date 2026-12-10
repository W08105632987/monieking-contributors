"""The director's to-do list and duty badges."""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import DirectorOnly
from app.services import director_todo

router = APIRouter(prefix="/director-todo", tags=["director-todo"])


@router.get("")
async def my_todo(director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Everything waiting for this director, most urgent first. Cheap enough to poll."""
    return await director_todo.build(db, director)


@router.get("/duties")
async def duties(director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """The Cooperative and Groups duties each director holds (shown as badges)."""
    return await director_todo.duties(db)
