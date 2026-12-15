"""Правка назначенной заявки: совместимость и выход из трансфера."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.application_edits.helpers import (
    MATE_TELEGRAM_ID,
    THIRD_TELEGRAM_ID,
    _depart,
    arrival_trip,
    get_application,
    my_trip,
)
from tests.api.applications.helpers import (
    apply,
    body,
    error_code,
    put_app,
)
from tests.api.conftest import USER_TELEGRAM_ID
from tests.helpers.audit_replay import audit_rows
from tests.helpers.invariants import assert_invariants
from tests.helpers.jobs import jobs_of

# ---------------------------------------------------------------- правка назначенной


async def test_compatible_edit_stays_assigned(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
) -> None:
    event_id = event.id
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    pair = await apply(api_client, db_session, event, MATE_TELEGRAM_ID, minutes=5)
    transfer_id = pair.json()["transfer_id"]

    new_trip = await arrival_trip(db_session, event, 10)
    response = await put_app(api_client, db_session, event, body(new_trip.id))

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "assigned"
    assert data["transfer_id"] == transfer_id
    assert data["trip"]["id"] == str(new_trip.id)
    await assert_invariants(db_session, event_id)
    # попутчик видит новый рейс заявки на своём экране поездки
    view = await my_trip(api_client, event_id, MATE_TELEGRAM_ID)
    (mate_entry,) = [m for m in view["transfer"]["members"] if not m["is_me"]]
    assert mate_entry["application_id"] == data["id"]
    assert mate_entry["trip_number"] == new_trip.number


async def test_incompatible_edit_leaves_and_others_stay(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
    p3: User,
) -> None:
    event_id = event.id
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    pair = await apply(api_client, db_session, event, MATE_TELEGRAM_ID)
    third = await apply(api_client, db_session, event, THIRD_TELEGRAM_ID, minutes=5)
    transfer_id = pair.json()["transfer_id"]
    assert third.json()["transfer_id"] == transfer_id

    later = await arrival_trip(db_session, event, 180)  # на 3 часа позже при ожидании 15
    response = await put_app(api_client, db_session, event, body(later.id))

    assert response.status_code == 200
    data = response.json()
    assert (data["status"], data["transfer_id"]) == ("searching", None)
    for telegram_id in (MATE_TELEGRAM_ID, THIRD_TELEGRAM_ID):
        other = await get_application(api_client, event_id, telegram_id)
        assert other["status"] == "assigned"
        assert other["transfer_id"] == transfer_id
    # изменение применено сразу, без очереди: заданий пересчёта нет
    assert await jobs_of(db_session, event_id) == []
    await assert_invariants(db_session, event_id)
    history = await audit_rows(db_session, event_id)
    assert [(row.action, row.reason, row.actor_kind) for row in history[-2:]] == [
        ("transfer_left", "incompatible_after_change", "participant"),
        ("application_updated", None, "participant"),
    ]
    assert history[-2].application_id == uuid.UUID(data["id"])
    assert set(history[-1].details["changed_fields"]) == {"trip_id", "status"}


async def test_seek_false_on_assigned_goes_solo(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
    p3: User,
) -> None:
    event_id = event.id
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    pair = await apply(api_client, db_session, event, MATE_TELEGRAM_ID)
    await apply(api_client, db_session, event, THIRD_TELEGRAM_ID, minutes=5)
    transfer_id = pair.json()["transfer_id"]

    trip = await arrival_trip(db_session, event, 1)
    response = await put_app(api_client, db_session, event, body(trip.id, seek_companions=False))

    assert response.status_code == 200
    data = response.json()
    assert (data["status"], data["transfer_id"]) == ("solo", None)
    for telegram_id in (MATE_TELEGRAM_ID, THIRD_TELEGRAM_ID):
        other = await get_application(api_client, event_id, telegram_id)
        assert other["status"] == "assigned"
        assert other["transfer_id"] == transfer_id
    await assert_invariants(db_session, event_id)
    history = await audit_rows(db_session, event_id)
    assert [(row.action, row.reason, row.actor_kind) for row in history[-2:]] == [
        ("transfer_left", "go_solo", "participant"),
        ("application_updated", None, "participant"),
    ]


async def test_edit_ignores_departed_companion(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
    p3: User,
) -> None:
    event_id = event.id
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    pair = await apply(api_client, db_session, event, MATE_TELEGRAM_ID)
    third = await apply(api_client, db_session, event, THIRD_TELEGRAM_ID, max_wait_minutes=240)
    transfer_id = pair.json()["transfer_id"]
    assert third.json()["transfer_id"] == transfer_id
    # 101 уехал: совместимость правки 42 решают только неуехавшие (102, ждёт до 4 часов)
    await _depart(api_client, event_id, MATE_TELEGRAM_ID)

    later = await arrival_trip(db_session, event, 180)
    response = await put_app(api_client, db_session, event, body(later.id))

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "assigned"
    assert data["transfer_id"] == transfer_id
    assert data["trip"]["id"] == str(later.id)
    await assert_invariants(db_session, event_id)


async def test_edit_after_departure_conflict(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
) -> None:
    event_id = event.id
    first = await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    pair = await apply(api_client, db_session, event, MATE_TELEGRAM_ID, minutes=5)
    assert pair.json()["status"] == "assigned"
    await _depart(api_client, event_id, USER_TELEGRAM_ID)
    trip_id = (await arrival_trip(db_session, event, 1)).id

    response = await put_app(api_client, db_session, event, body(trip_id))

    assert response.status_code == 409
    assert error_code(response) == "ALREADY_DEPARTED"
    data = await get_application(api_client, event_id)
    assert data["trip"]["id"] == first.json()["trip"]["id"]  # без изменений
    assert data["status"] == "assigned"
