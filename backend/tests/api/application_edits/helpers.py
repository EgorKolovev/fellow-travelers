"""Общие константы и хелперы тестов."""

import uuid
from datetime import timedelta
from typing import Any

from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, Trip
from tests.api.applications.helpers import (
    BASE_ARRIVAL,
)
from tests.api.conftest import USER_TELEGRAM_ID, auth_headers
from tests.factories import make_trip
from tests.helpers.contract import assert_contract

MATE_TELEGRAM_ID = 101
THIRD_TELEGRAM_ID = 102
ADMIN_TELEGRAM_ID = 500
APP_PATH = "/events/{event_id}/my-application"


# ---------------------------------------------------------------- хелперы


async def arrival_trip(session: AsyncSession, event: Event, minutes: int = 0) -> Trip:
    """Рейс прилёта в SVO через `minutes` после базового времени."""
    return await make_trip(
        session, event_id=event.id, scheduled_arrival=BASE_ARRIVAL + timedelta(minutes=minutes)
    )


async def get_application(
    client: AsyncClient, event_id: uuid.UUID, telegram_id: int = USER_TELEGRAM_ID
) -> dict[str, Any]:
    response = await client.get(
        f"/events/{event_id}/my-application", headers=auth_headers(telegram_id)
    )
    assert_contract(response, "GET", APP_PATH)
    data: dict[str, Any] = response.json()
    return data


async def set_marks(
    client: AsyncClient,
    event_id: uuid.UUID,
    payload: dict[str, Any],
    telegram_id: int = USER_TELEGRAM_ID,
) -> Response:
    """Отметки без локальной проверки целостности: она не знает про уехавший трансфер-«остаток»."""
    response = await client.put(
        f"/events/{event_id}/my-application/marks", json=payload, headers=auth_headers(telegram_id)
    )
    assert_contract(response, "PUT", f"{APP_PATH}/marks")
    return response


async def my_trip(client: AsyncClient, event_id: uuid.UUID, telegram_id: int) -> dict[str, Any]:
    response = await client.get(f"/events/{event_id}/my-trip", headers=auth_headers(telegram_id))
    assert_contract(response, "GET", "/events/{event_id}/my-trip")
    data: dict[str, Any] = response.json()
    return data


async def _depart(client: AsyncClient, event_id: uuid.UUID, telegram_id: int) -> None:
    await set_marks(client, event_id, {"departed": True}, telegram_id)
