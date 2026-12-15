"""go-solo, cancel и resume-search: выход, пересборка и статусы."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    User,
)
from tests.api.applications.helpers import (
    act,
    apply,
    body,
    get_app,
    join,
    marks,
    members_of,
    put_app,
    transfer_count,
    trip_at,
)
from tests.factories import (
    make_application,
    make_transfer,
)
from tests.helpers.audit_replay import assert_history_matches_transfers, audit_rows

# ---------------------------------------------------------------- go-solo / cancel


@pytest.mark.parametrize(("action", "status"), [("go-solo", "solo"), ("cancel", "cancelled")])
async def test_leave_pair_dissolves_transfer(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
    action: str,
    status: str,
) -> None:
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101)

    response = await act(api_client, db_session, event, action)

    assert response.status_code == 200
    assert response.json()["status"] == status
    assert response.json()["transfer_id"] is None
    other = (await get_app(api_client, event, 101)).json()
    assert other["status"] == "searching"
    assert other["transfer_id"] is None
    assert await transfer_count(db_session, event) == 0


@pytest.mark.parametrize(("action", "status"), [("go-solo", "solo"), ("cancel", "cancelled")])
async def test_leave_pair_rematches_remaining_with_free(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
    p3: User,
    action: str,
    status: str,
) -> None:
    # 102 прилетает на 20 минут позже 42, ждущей 15: к паре 42 + 101 не садится, но с 101 совместима
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101, minutes=10)
    waiting = await apply(api_client, db_session, event, 102, minutes=20)
    assert waiting.json()["status"] == "searching"

    response = await act(api_client, db_session, event, action)

    assert response.json()["status"] == status
    second = (await get_app(api_client, event, 101)).json()
    third = (await get_app(api_client, event, 102)).json()
    assert second["status"] == third["status"] == "assigned"
    assert second["transfer_id"] == third["transfer_id"] is not None
    assert await transfer_count(db_session, event) == 1


@pytest.mark.parametrize(("action", "status"), [("go-solo", "solo"), ("cancel", "cancelled")])
async def test_leave_pair_remaining_joins_other_open_transfer(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
    p3: User,
    action: str,
    status: str,
) -> None:
    p4 = await join(db_session, event, 103)
    await apply(api_client, db_session, event, p3.telegram_id)
    other = await apply(api_client, db_session, event, p4.telegram_id)
    other_id = other.json()["transfer_id"]
    # со спутником 42 не помещается в чужой трансфер (2 + 2 пассажира), поэтому ждёт
    await apply(api_client, db_session, event, 42, with_companion=True)
    # пара с 42 размещает две заявки, чужой трансфер — одну, поэтому 101 садится к 42
    pair = await apply(api_client, db_session, event, 101)
    assert pair.json()["transfer_id"] != other_id

    response = await act(api_client, db_session, event, action)

    assert response.json()["status"] == status
    remaining = (await get_app(api_client, event, 101)).json()
    assert remaining["status"] == "assigned"
    assert remaining["transfer_id"] == other_id
    assert await transfer_count(db_session, event) == 1
    assert await members_of(db_session, other_id) == 3


@pytest.mark.parametrize(("action", "status"), [("go-solo", "solo"), ("cancel", "cancelled")])
async def test_leave_triple_fills_place_from_searching(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
    p3: User,
    action: str,
    status: str,
) -> None:
    p4 = await join(db_session, event, 103)
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101)
    triple = await apply(api_client, db_session, event, 102)
    transfer_id = triple.json()["transfer_id"]
    waiting = await apply(api_client, db_session, event, p4.telegram_id)
    assert waiting.json()["status"] == "searching"  # машина полная

    response = await act(api_client, db_session, event, action)

    assert response.json()["status"] == status
    assert response.json()["transfer_id"] is None
    newcomer = (await get_app(api_client, event, p4.telegram_id)).json()
    assert (newcomer["status"], newcomer["transfer_id"]) == ("assigned", transfer_id)
    assert await transfer_count(db_session, event) == 1
    assert await members_of(db_session, transfer_id) == 3
    history = await audit_rows(db_session, event.id)
    assert [(row.action, row.reason, row.actor_kind) for row in history[-2:]] == [
        ("transfer_left", action.replace("-", "_"), "participant"),
        ("transfer_joined", "auto_fill", "system"),
    ]
    assert history[-1].application_id == uuid.UUID(newcomer["id"])
    assert history[-1].transfer_id == uuid.UUID(transfer_id)
    await assert_history_matches_transfers(db_session, event.id)


async def test_leave_triple_without_waiting_leaves_place_free(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101)
    triple = await apply(api_client, db_session, event, 102)

    await act(api_client, db_session, event, "go-solo")
    # свободное место осталось: новая совместимая заявка дополняет пару снова
    p4 = await join(db_session, event, 103)
    late = await apply(api_client, db_session, event, p4.telegram_id)

    assert late.json()["status"] == "assigned"
    assert late.json()["transfer_id"] == triple.json()["transfer_id"]


@pytest.mark.parametrize(("action", "status"), [("go-solo", "solo"), ("cancel", "cancelled")])
async def test_leave_triple_keeps_others_together(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
    p3: User,
    action: str,
    status: str,
) -> None:
    transfer = await make_transfer(db_session, event_id=event.id)
    for telegram_id in (42, 101, 102):
        person = (
            await db_session.execute(select(User).where(User.telegram_id == telegram_id))
        ).scalar_one()
        await make_application(
            db_session,
            event_id=event.id,
            user_id=person.id,
            trip_id=await trip_at(db_session, event),
            transfer_id=transfer.id,
            baggage_count=0,
        )

    response = await act(api_client, db_session, event, action)

    assert response.json()["status"] == status
    for telegram_id in (101, 102):
        other = (await get_app(api_client, event, telegram_id)).json()
        assert other["status"] == "assigned"
        assert other["transfer_id"] == str(transfer.id)
    assert await transfer_count(db_session, event) == 1


async def test_go_solo_is_idempotent_and_from_searching(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)

    first = await act(api_client, db_session, event, "go-solo")
    second = await act(api_client, db_session, event, "go-solo")

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["status"] == "solo"


async def test_cancel_resets_meeting_mark_and_is_idempotent(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)
    await marks(api_client, db_session, event, {"at_meeting_point": True})

    first = await act(api_client, db_session, event, "cancel")
    second = await act(api_client, db_session, event, "cancel")

    assert first.json()["status"] == "cancelled"
    assert first.json()["at_meeting_point"] is False
    assert second.json() == first.json()


async def test_cancel_then_resume_search_rematches(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101)
    await act(api_client, db_session, event, "cancel")

    resumed = await act(api_client, db_session, event, "resume-search")

    assert resumed.status_code == 200
    assert resumed.json()["status"] == "assigned"
    assert (await get_app(api_client, event, 101)).json()["status"] == "assigned"
    assert (
        resumed.json()["transfer_id"]
        == (await get_app(api_client, event, 101)).json()["transfer_id"]
    )
    assert await transfer_count(db_session, event) == 1


async def test_resume_search_without_partners_searches(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)
    await act(api_client, db_session, event, "cancel")

    resumed = await act(api_client, db_session, event, "resume-search")

    assert resumed.json()["status"] == "searching"


async def test_resume_search_noop_when_searching_or_assigned(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    searching = await apply(api_client, db_session, event, 42)
    again = await act(api_client, db_session, event, "resume-search")
    assert again.json() == searching.json()

    await apply(api_client, db_session, event, 101)
    assigned = await get_app(api_client, event)
    again = await act(api_client, db_session, event, "resume-search")
    assert again.json() == assigned.json()
    assert await transfer_count(db_session, event) == 1


async def test_put_cancelled_returns_to_searching_and_matches(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 101)
    first = await apply(api_client, db_session, event, 42)
    assert first.json()["status"] == "assigned"
    await act(api_client, db_session, event, "cancel")
    trip_id = await trip_at(db_session, event, 2)

    response = await put_app(api_client, db_session, event, body(trip_id))

    assert response.status_code == 200
    assert response.json()["status"] == "assigned"
