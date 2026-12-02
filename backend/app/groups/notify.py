"""Member notifications. In-app first; SMS only for people who opted in (and then only with the fee shown)."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import NotificationType
from app.services.notification_service import send_notification

log = logging.getLogger(__name__)


async def tell(db: AsyncSession, user_ids, title: str, body: str, *, group_id=None, kind: NotificationType = NotificationType.INFO, link: str | None = None) -> None:
    link = link or (f"/groups/{group_id}" if group_id else "/groups")
    for uid in dict.fromkeys(user_ids):          # one message each, in order
        try:
            await send_notification(db, user_id=uid, title=title, body=body, type=kind, related_entity_id=group_id, deep_link_url=link)
        except Exception as e:  # a notification problem must never undo a money action
            log.warning("group notification failed for %s: %s", uid, e)
