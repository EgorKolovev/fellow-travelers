"""Общие константы и хелперы тестов."""

import uuid
from datetime import timedelta
from typing import Any

from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application,
    Notification,
)
from tests.api.admin.helpers import ADMIN_TELEGRAM_ID, BASE
from tests.api.conftest import auth_headers
from tests.factories import (
    get_location,
    make_application,
    make_membership,
    make_trip,
    make_user,
)
from tests.helpers.contract import assert_contract

PARTICIPANTS_PATH = "/events/{event_id}/admin/participants"
TRANSFERS_PATH = "/events/{event_id}/admin/transfers"
MEMBERS_PATH = "/events/{event_id}/admin/transfers/{transfer_id}/members"
TRANSFER_DEPARTED_PATH = "/events/{event_id}/admin/transfers/{transfer_id}/departed"
APPLICATION_DEPARTED_PATH = "/events/{event_id}/admin/applications/{application_id}/departed"

FEW_IDS_MESSAGE = "Нужно минимум две заявки"


async def call(
    client: AsyncClient,
    method: str,
    template: str,
    *,
    expect: int,
    telegram_id: int = ADMIN_TELEGRAM_ID,
    json: Any = None,
    **path: str,
) -> Response:
    """Запрос к админскому эндпоинту: статус и контракт проверяются сразу."""
    response = await client.request(
        method, template.format(**path), json=json, headers=auth_headers(telegram_id)
    )
    assert response.status_code == expect, response.text
    assert_contract(response, method, template)
    return response


async def applicant(
    session: AsyncSession,
    event_id: uuid.UUID,
    name: str,
    minutes: int,
    *,
    arrival_code: str = "SVO",
    **kw: Any,
) -> Application:
    """Участник с заявкой: его рейс прилетает в `arrival_code` через `minutes` после BASE."""
    user = await make_user(session, first_name=name, phone=f"+7999{name}")
    await make_membership(session, event_id=event_id, user_id=user.id)
    trip = await make_trip(
        session,
        event_id=event_id,
        arrival_location_id=(await get_location(session, arrival_code)).id,
        scheduled_arrival=BASE + timedelta(minutes=minutes),
    )
    return await make_application(
        session, event_id=event_id, user_id=user.id, trip_id=trip.id, **kw
    )


async def gathered(
    client: AsyncClient,
    session: AsyncSession,
    event_id: uuid.UUID,
    *names: str,
    minutes: int = 0,
    spacing: int = 10,
) -> tuple[str, list[Application]]:
    """Трансфер, собранный через API: состав переносится по истории (нужно для инвариантов)."""
    apps = [
        await applicant(session, event_id, name, minutes + i * spacing)
        for i, name in enumerate(names)
    ]
    response = await call(
        client,
        "POST",
        TRANSFERS_PATH,
        expect=201,
        event_id=str(event_id),
        json={"application_ids": [str(a.id) for a in apps]},
    )
    assert len(response.json()["members"]) == len(apps)
    return str(response.json()["id"]), apps


async def pending_notifications(session: AsyncSession, event_id: uuid.UUID) -> list[Notification]:
    """Все уведомления группы: воркер в тестах не работает, поставленные остаются pending."""
    stmt = (
        select(Notification)
        .where(Notification.event_id == event_id)
        .order_by(Notification.created_at, Notification.id)
        .execution_options(populate_existing=True)
    )
    return list((await session.scalars(stmt)).all())


def member_ids(response: Response) -> set[str]:
    return {m["application_id"] for m in response.json()["members"]}
