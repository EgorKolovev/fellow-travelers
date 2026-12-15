"""PUT /my-application: создание, обновление и валидация полей."""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application,
    Event,
    User,
)
from tests.api.applications.helpers import (
    MISSING_ID,
    body,
    error_code,
    get_app,
    join,
    put_app,
    trip_at,
)
from tests.factories import (
    make_event,
    make_trip,
)

# ---------------------------------------------------------------- PUT


async def test_put_without_phone(api_client: AsyncClient, db_session: AsyncSession) -> None:
    created = await make_event(db_session)
    no_phone = await join(db_session, created, 50, phone=None)
    trip_id = await trip_at(db_session, created)

    response = await put_app(api_client, db_session, created, body(trip_id), 50)

    assert response.status_code == 403
    assert error_code(response) == "PHONE_REQUIRED"
    assert response.json()["error"]["message"] == (
        "Чтобы отправить заявку, поделитесь телефоном в боте"
    )
    count = await db_session.scalar(
        select(func.count()).select_from(Application).where(Application.user_id == no_phone.id)
    )
    assert count == 0


async def test_put_trip_of_other_event(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    foreign = await make_trip(db_session)

    response = await put_app(api_client, db_session, event, body(foreign.id))

    assert response.status_code == 422
    assert response.json()["error"]["details"]["fields"] == {"trip_id": "Рейс не найден"}


async def test_put_unknown_trip(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    response = await put_app(api_client, db_session, event, body(uuid.UUID(MISSING_ID)))

    assert response.status_code == 422
    assert response.json()["error"]["details"]["fields"] == {"trip_id": "Рейс не найден"}


async def test_put_creates_then_updates(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User
) -> None:
    trip_id = await trip_at(db_session, event)

    created = await put_app(api_client, db_session, event, body(trip_id, baggage_count=1))

    assert created.status_code == 201
    data = created.json()
    assert data["status"] == "searching"
    assert data["transfer_id"] is None
    assert data["passengers"] == 1
    assert data["event_id"] == str(event.id)
    assert data["trip"]["id"] == str(trip_id)
    assert data["trip"]["arrival_location"]["code"] == "SVO"
    assert data["at_meeting_point"] is False
    assert data["departed_at"] is None

    other_trip = await trip_at(db_session, event, 30)
    updated = await put_app(
        api_client,
        db_session,
        event,
        body(other_trip, with_companion=True, baggage_count=2, max_wait_minutes=30),
    )

    assert updated.status_code == 200
    data2 = updated.json()
    assert data2["id"] == data["id"]
    assert data2["trip"]["id"] == str(other_trip)
    assert data2["passengers"] == 2
    assert data2["baggage_count"] == 2
    assert data2["max_wait_minutes"] == 30
    count = await db_session.scalar(
        select(func.count()).select_from(Application).where(Application.user_id == user.id)
    )
    assert count == 1
    assert (await get_app(api_client, event)).json()["id"] == data["id"]


@pytest.mark.parametrize(
    ("override", "field"),
    [
        ({"max_wait_minutes": 1441}, "max_wait_minutes"),
        ({"baggage_count": 3}, "baggage_count"),
        ({"baggage_count": -1}, "baggage_count"),
        ({"extra": 1}, "extra"),
        ({"with_companion": "maybe"}, "with_companion"),
    ],
)
async def test_put_validation(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    override: dict[str, Any],
    field: str,
) -> None:
    trip_id = await trip_at(db_session, event)

    response = await put_app(api_client, db_session, event, body(trip_id, **override))

    assert response.status_code == 422
    assert field in response.json()["error"]["details"]["fields"]


@pytest.mark.parametrize("minutes", [0, 45, 90, 1440])
async def test_put_max_wait_minutes_in_range_returned_as_is(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, minutes: int
) -> None:
    trip_id = await trip_at(db_session, event)

    response = await put_app(api_client, db_session, event, body(trip_id, max_wait_minutes=minutes))

    assert response.status_code == 201
    assert response.json()["max_wait_minutes"] == minutes
    assert (await get_app(api_client, event)).json()["max_wait_minutes"] == minutes


async def test_put_max_wait_minutes_update_to_non_legacy_value(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip_id = await trip_at(db_session, event)
    await put_app(api_client, db_session, event, body(trip_id, max_wait_minutes=15))

    response = await put_app(api_client, db_session, event, body(trip_id, max_wait_minutes=45))

    assert response.status_code == 200
    assert response.json()["max_wait_minutes"] == 45
    assert (await get_app(api_client, event)).json()["max_wait_minutes"] == 45


@pytest.mark.parametrize(
    ("value", "message"),
    [
        pytest.param(1441, "Не больше 1440", id="above-max"),
        pytest.param(-1, "Не меньше 0", id="negative"),
        pytest.param("15", "Неверный тип значения", id="string"),
        pytest.param(True, "Неверный тип значения", id="bool"),
        pytest.param(15.0, "Неверный тип значения", id="float"),
        pytest.param(None, "Неверный тип значения", id="null"),
    ],
)
async def test_put_max_wait_minutes_invalid(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, value: Any, message: str
) -> None:
    trip_id = await trip_at(db_session, event)

    response = await put_app(api_client, db_session, event, body(trip_id, max_wait_minutes=value))

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["fields"] == {"max_wait_minutes": message}


async def test_put_missing_fields(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    response = await put_app(api_client, db_session, event, {})

    assert response.status_code == 422
    assert set(response.json()["error"]["details"]["fields"]) == {
        "trip_id",
        "with_companion",
        "baggage_count",
        "max_wait_minutes",
    }
