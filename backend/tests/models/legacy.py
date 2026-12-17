"""Фикстура группы для миграций с версий 0001–0008, без зависимости от новой модели."""

import uuid
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event
from tests.factories import make_user


async def make_legacy_event(
    session: AsyncSession,
    *,
    starts_on: date = date(2026, 11, 12),
    ends_on: date = date(2026, 11, 14),
) -> Event:
    admin = await make_user(session)
    event_id = uuid.uuid4()
    await session.execute(
        text("""
            INSERT INTO events
              (id, admin_id, title, starts_on, ends_on, invite_code,
               meeting_point, pickup_point, destination)
            VALUES
              (:id, :admin, 'Слёт', :starts, :ends, :code,
               '{"address": "Терминал"}', '{"address": "Парковка"}',
               '{"address": "Отель", "lat": 55.75, "lon": 37.62}')
        """),
        {
            "id": event_id,
            "admin": admin.id,
            "starts": starts_on,
            "ends": ends_on,
            "code": event_id.hex[:6],
        },
    )
    return await session.get_one(Event, event_id)
