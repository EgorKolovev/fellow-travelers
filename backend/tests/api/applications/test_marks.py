"""Отметки заявки: место встречи, отъезд и ограничения."""

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    Transfer,
    TransferStatus,
    User,
)
from tests.api.applications.helpers import (
    ACTIONS,
    act,
    apply,
    body,
    error_code,
    get_app,
    marks,
    put_app,
    transfer_status,
    trip_at,
)
from tests.factories import (
    make_application,
    make_transfer,
)

# ---------------------------------------------------------------- marks


async def test_marks_meeting_point_toggle(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)

    on = await marks(api_client, db_session, event, {"at_meeting_point": True})
    assert on.status_code == 200
    assert on.json()["at_meeting_point"] is True
    assert (await get_app(api_client, event)).json()["at_meeting_point"] is True

    off = await marks(api_client, db_session, event, {"at_meeting_point": False})
    assert off.json()["at_meeting_point"] is False


async def test_marks_departed_sets_moment_and_is_idempotent(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)

    first = await marks(api_client, db_session, event, {"departed": True})

    assert first.status_code == 200
    moment = first.json()["departed_at"]
    assert moment is not None
    assert datetime.fromisoformat(moment).utcoffset() == timedelta(0)
    assert first.json()["status"] == "searching"  # отъезд статус не меняет

    again = await marks(api_client, db_session, event, {"departed": True})
    assert again.status_code == 200
    assert again.json()["departed_at"] == moment


async def test_marks_departed_false_without_departure_is_noop(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)

    response = await marks(api_client, db_session, event, {"departed": False})

    assert response.status_code == 200
    assert response.json()["departed_at"] is None


# `departed: false` после отъезда теперь исправляет отметку (см. test_application_edits.py)
@pytest.mark.parametrize(
    "payload",
    [
        {"at_meeting_point": True},
        {"at_meeting_point": False},
        {"departed": False, "at_meeting_point": True},
    ],
)
async def test_marks_after_departure_conflict(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, payload: dict[str, Any]
) -> None:
    await apply(api_client, db_session, event, 42)
    departed = await marks(api_client, db_session, event, {"departed": True})

    response = await marks(api_client, db_session, event, payload)

    assert response.status_code == 409
    assert error_code(response) == "ALREADY_DEPARTED"
    assert (await get_app(api_client, event)).json()["departed_at"] == (
        departed.json()["departed_at"]
    )


async def test_marks_when_cancelled_conflict(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)
    await act(api_client, db_session, event, "cancel")

    response = await marks(api_client, db_session, event, {"at_meeting_point": True})

    assert response.status_code == 409
    assert error_code(response) == "APPLICATION_LOCKED"
    assert response.json()["error"]["message"] == "Участие отменено"


@pytest.mark.parametrize(
    "payload",
    [{}, {"extra": True}, {"departed": None}, {"at_meeting_point": "maybe"}],
)
async def test_marks_validation(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, payload: dict[str, Any]
) -> None:
    await apply(api_client, db_session, event, 42)

    response = await marks(api_client, db_session, event, payload)

    assert response.status_code == 422


async def test_all_departed_marks_transfer_departed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 42)
    second = await apply(api_client, db_session, event, 101)
    transfer_id = uuid.UUID(second.json()["transfer_id"])

    await marks(api_client, db_session, event, {"departed": True})
    transfer = await db_session.get(Transfer, transfer_id)
    assert transfer is not None
    assert (await transfer_status(db_session, transfer.id)) == TransferStatus.ACTIVE
    # отметка одного не отмечает остальных
    assert (await get_app(api_client, event, 101)).json()["departed_at"] is None

    await marks(api_client, db_session, event, {"departed": True}, 101)
    assert (await transfer_status(db_session, transfer.id)) == TransferStatus.DEPARTED
    # статус заявки остаётся assigned
    assert (await get_app(api_client, event)).json()["status"] == "assigned"


@pytest.mark.parametrize("action", ACTIONS)
async def test_actions_after_departure_conflict(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, action: str
) -> None:
    await apply(api_client, db_session, event, 42)
    await marks(api_client, db_session, event, {"departed": True})

    response = await act(api_client, db_session, event, action)

    assert response.status_code == 409
    assert error_code(response) == "ALREADY_DEPARTED"
    assert response.json()["error"]["message"] == "Вы уже уехали — изменить поездку нельзя"


async def test_put_after_departure_conflict(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)
    await marks(api_client, db_session, event, {"departed": True})
    trip_id = await trip_at(db_session, event, 1)

    response = await put_app(api_client, db_session, event, body(trip_id))

    assert response.status_code == 409
    assert error_code(response) == "ALREADY_DEPARTED"


async def test_departed_member_leaving_triple_is_blocked_but_others_can_leave(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    """Двое из троих уехали, третий отменил: двое оставшихся уехали, трансфер — departed."""
    transfer = await make_transfer(db_session, event_id=event.id)
    users = [
        (await db_session.execute(select(User).where(User.telegram_id == tid))).scalar_one()
        for tid in (42, 101, 102)
    ]
    for person in users:
        await make_application(
            db_session,
            event_id=event.id,
            user_id=person.id,
            trip_id=await trip_at(db_session, event),
            transfer_id=transfer.id,
            baggage_count=0,
        )
    await marks(api_client, db_session, event, {"departed": True}, 42)
    await marks(api_client, db_session, event, {"departed": True}, 101)

    response = await act(api_client, db_session, event, "cancel", 102)

    assert response.json()["status"] == "cancelled"
    assert (await transfer_status(db_session, transfer.id)) == TransferStatus.DEPARTED
