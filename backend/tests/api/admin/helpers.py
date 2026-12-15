"""Общие константы и хелперы тестов."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ApplicationStatus, Event, User
from tests.api.conftest import auth_headers
from tests.factories import (
    make_application,
    make_membership,
    make_transfer,
    make_trip,
    make_user,
)
from tests.helpers.contract import assert_contract

MISSING_ID = "6f1b7a52-3c9e-4f5a-9d44-1a2b3c4d5e6f"
PARTICIPANTS_PATH = "/events/{event_id}/admin/participants"
TRANSFERS_PATH = "/events/{event_id}/admin/transfers"
ADMIN_TELEGRAM_ID = 500
BASE = datetime(2026, 11, 12, 5, 5, tzinfo=UTC)

COUNTER_KEYS = ["expected", "searching", "assigned", "solo", "at_meeting_point", "departed"]


async def get_participants(
    client: AsyncClient,
    event_id: uuid.UUID | str,
    telegram_id: int = ADMIN_TELEGRAM_ID,
    params: Any = None,
) -> Response:
    response = await client.get(
        f"/events/{event_id}/admin/participants",
        params=params,
        headers=auth_headers(telegram_id),
    )
    assert_contract(response, "GET", PARTICIPANTS_PATH)
    return response


async def get_transfers(
    client: AsyncClient, event_id: uuid.UUID | str, telegram_id: int = ADMIN_TELEGRAM_ID
) -> Response:
    response = await client.get(
        f"/events/{event_id}/admin/transfers", headers=auth_headers(telegram_id)
    )
    assert_contract(response, "GET", TRANSFERS_PATH)
    return response


def counters(response: Response) -> list[int]:
    data = response.json()["counters"]
    assert list(data) == COUNTER_KEYS
    return [data[k] for k in COUNTER_KEYS]


def names(response: Response) -> list[str]:
    return [p["contact"]["first_name"] for p in response.json()["participants"]]


async def person(session: AsyncSession, event: Event, name: str, **kw: Any) -> User:
    user = await make_user(session, first_name=name, phone=f"+7999{name}", **kw)
    await make_membership(session, event_id=event.id, user_id=user.id)
    return user


async def trip_at(session: AsyncSession, event: Event, minutes: int = 0) -> uuid.UUID:
    trip = await make_trip(
        session, event_id=event.id, scheduled_arrival=BASE + timedelta(minutes=minutes)
    )
    return trip.id


async def applied(
    session: AsyncSession,
    event: Event,
    name: str,
    minutes: int,
    status: ApplicationStatus = ApplicationStatus.SEARCHING,
    *,
    transfer_id: uuid.UUID | None = None,
    trip_id: uuid.UUID | None = None,
    last_name: str | None = None,
    **kw: Any,
) -> User:
    user = await person(session, event, name, last_name=last_name)
    if trip_id is None:
        trip_id = await trip_at(session, event, minutes)
    if transfer_id is None:
        kw["status"] = status
    await make_application(
        session,
        event_id=event.id,
        user_id=user.id,
        trip_id=trip_id,
        transfer_id=transfer_id,
        **kw,
    )
    return user


async def mixed_group(session: AsyncSession, event: Event) -> dict[str, Any]:
    """9 человек: B2 searching, C2+D1 (T1), E1 solo, F2 cancelled, G2+H1 (T2), A без заявки."""
    await person(session, event, "Alla")
    await applied(session, event, "Bob", 0, with_companion=True, at_meeting_point=True)
    t1 = await make_transfer(session, event_id=event.id)
    await applied(
        session, event, "Cora", 10, transfer_id=t1.id, with_companion=True, at_meeting_point=True
    )
    await applied(session, event, "Dan", 20, transfer_id=t1.id)
    await applied(session, event, "Eve", 30, ApplicationStatus.SOLO, at_meeting_point=True)
    await applied(
        session,
        event,
        "Fay",
        35,
        ApplicationStatus.CANCELLED,
        with_companion=True,
        at_meeting_point=True,
    )
    t2 = await make_transfer(session, event_id=event.id)
    await applied(
        session,
        event,
        "Gus",
        40,
        transfer_id=t2.id,
        with_companion=True,
        at_meeting_point=True,
        departed_at=BASE,
    )
    await applied(session, event, "Hal", 50, transfer_id=t2.id)
    return {"t1": t1, "t2": t2}
