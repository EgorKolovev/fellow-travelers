"""Исправление отметки «Уехал» и возврат в трансфер."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, TransferStatus, User
from app.services.jobs import JobOutcome, process_next
from tests.api.application_edits.helpers import (
    ADMIN_TELEGRAM_ID,
    MATE_TELEGRAM_ID,
    _depart,
    get_application,
    set_marks,
)
from tests.api.applications.helpers import (
    apply,
    error_code,
    join,
    transfer_status,
)
from tests.api.conftest import USER_TELEGRAM_ID
from tests.api.trips.helpers import patch_trip
from tests.factories import make_event, make_membership
from tests.helpers.audit_replay import assert_history_matches_transfers, audit_rows
from tests.helpers.invariants import assert_invariants
from tests.helpers.jobs import shared_session_factory

# ---------------------------------------------------------------- исправление «Уехал»


async def test_undo_departure_returns_to_active_compatible_transfer(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
) -> None:
    event_id = event.id
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    pair = await apply(api_client, db_session, event, MATE_TELEGRAM_ID, minutes=5)
    transfer_id = pair.json()["transfer_id"]
    await _depart(api_client, event_id, USER_TELEGRAM_ID)

    undone = await set_marks(api_client, event_id, {"departed": False})

    assert undone.status_code == 200
    data = undone.json()
    assert data["departed_at"] is None
    assert data["status"] == "assigned"
    assert data["transfer_id"] == transfer_id
    await assert_invariants(db_session, event_id)
    history = await audit_rows(db_session, event_id)
    assert [row.details for row in history[-2:]] == [
        {"at_meeting_point": False, "departed": True},
        {"at_meeting_point": False, "departed": False},
    ]


async def test_undo_departure_when_transfer_became_incompatible(
    api_client: AsyncClient,
    db_session: AsyncSession,
    user: User,
    admin: User,
) -> None:
    event = await make_event(db_session, admin_id=admin.id)
    event_id = event.id
    await make_membership(db_session, event_id=event_id, user_id=user.id)
    await join(db_session, event, MATE_TELEGRAM_ID)
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    pair = await apply(api_client, db_session, event, MATE_TELEGRAM_ID, minutes=5)
    mate_trip_id = uuid.UUID(pair.json()["trip"]["id"])
    await _depart(api_client, event_id, USER_TELEGRAM_ID)
    # пока 42 «уехал», рейс попутчика задержали на 3 часа: воркер пересчитал, состав не совместим
    patched = await patch_trip(
        api_client,
        mate_trip_id,
        {"estimated_arrival": "2026-11-12T08:05:00+00:00"},
        ADMIN_TELEGRAM_ID,
    )
    assert patched.status_code == 200
    assert await process_next(shared_session_factory(db_session)) == JobOutcome.DONE

    undone = await set_marks(api_client, event_id, {"departed": False})

    assert undone.status_code == 200
    data = undone.json()
    assert (data["status"], data["transfer_id"]) == ("searching", None)
    mate_app = await get_application(api_client, event_id, MATE_TELEGRAM_ID)
    assert (mate_app["status"], mate_app["transfer_id"]) == ("searching", None)
    await assert_invariants(db_session, event_id)
    history = await audit_rows(db_session, event_id)
    assert [(row.action, row.reason) for row in history[-3:]] == [
        ("transfer_left", "incompatible_after_change"),  # 42 вышел при исправлении отметки
        ("transfer_left", "member_left"),  # 101 остался один
        ("transfer_dissolved", "member_left"),
    ]


async def test_undo_departure_after_transfer_departed(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
) -> None:
    event_id = event.id
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    pair = await apply(api_client, db_session, event, MATE_TELEGRAM_ID, minutes=5)
    transfer_id = uuid.UUID(pair.json()["transfer_id"])
    await _depart(api_client, event_id, USER_TELEGRAM_ID)
    await _depart(api_client, event_id, MATE_TELEGRAM_ID)
    assert (await transfer_status(db_session, transfer_id)) == TransferStatus.DEPARTED
    await assert_invariants(db_session, event_id)

    undone = await set_marks(api_client, event_id, {"departed": False})

    assert undone.status_code == 200
    data = undone.json()
    assert (data["status"], data["transfer_id"]) == ("searching", None)
    # уехавший трансфер не восстановился и не сломался: попутчик остался в нём уехавшим
    mate_app = await get_application(api_client, event_id, MATE_TELEGRAM_ID)
    assert mate_app["status"] == "assigned"
    assert mate_app["transfer_id"] == str(transfer_id)
    assert mate_app["departed_at"] is not None
    assert (await transfer_status(db_session, transfer_id)) == TransferStatus.DEPARTED
    # полный инвариант «в трансфере >= 2» здесь неприменим: уехавший трансфер с одним
    # уехавшим участником — легальный остаток; составы по истории восстанавливаются
    await assert_history_matches_transfers(db_session, event_id)


async def test_undo_departure_keeps_solo(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
) -> None:
    event_id = event.id
    await apply(api_client, db_session, event, USER_TELEGRAM_ID, seek_companions=False)
    await _depart(api_client, event_id, USER_TELEGRAM_ID)

    undone = await set_marks(api_client, event_id, {"departed": False})

    assert undone.status_code == 200
    data = undone.json()
    assert (data["status"], data["departed_at"], data["transfer_id"]) == ("solo", None, None)
    await assert_invariants(db_session, event_id)


async def test_repeat_departed_is_idempotent(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
) -> None:
    event_id = event.id
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    pair = await apply(api_client, db_session, event, MATE_TELEGRAM_ID, minutes=5)
    transfer_id = pair.json()["transfer_id"]
    await _depart(api_client, event_id, USER_TELEGRAM_ID)
    first = await set_marks(api_client, event_id, {"departed": True})
    moment = first.json()["departed_at"]

    again = await set_marks(api_client, event_id, {"departed": True})

    assert again.status_code == 200
    assert again.json()["departed_at"] == moment
    assert again.json()["status"] == "assigned"
    assert again.json()["transfer_id"] == transfer_id


async def test_meeting_point_after_departure_conflict(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
) -> None:
    event_id = event.id
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    await apply(api_client, db_session, event, MATE_TELEGRAM_ID, minutes=5)
    departed = await set_marks(api_client, event_id, {"departed": True})

    response = await set_marks(api_client, event_id, {"at_meeting_point": True})

    assert response.status_code == 409
    assert error_code(response) == "ALREADY_DEPARTED"
    assert (await get_application(api_client, event_id))["departed_at"] == (
        departed.json()["departed_at"]
    )
