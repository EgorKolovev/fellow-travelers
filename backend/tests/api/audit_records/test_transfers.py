"""История сборки, дополнения и выхода из трансферов."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.applications.helpers import (
    act,
    apply,
    body,
    get_app,
    join,
    put_app,
    trip_at,
)
from tests.api.audit_records.helpers import brief, rows
from tests.factories import (
    make_application,
    make_transfer,
)
from tests.helpers.audit_replay import assert_history_matches_transfers

# ---------------------------------------------------------------- выход из трансфера


@pytest.mark.parametrize(
    ("action", "reason", "status"),
    [("go-solo", "go_solo", "solo"), ("cancel", "cancel", "cancelled")],
)
async def test_leave_pair_writes_leave_remaining_and_dissolution(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    user: User,
    p2: User,
    action: str,
    reason: str,
    status: str,
) -> None:
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101)
    transfer_id = uuid.UUID((await get_app(api_client, event)).json()["transfer_id"])
    other = (await get_app(api_client, event, 101)).json()

    await act(api_client, db_session, event, action)

    created, left, remaining_left, dissolved = (await rows(db_session, event))[-4:]
    assert created.action == "transfer_created"
    assert brief(left) == ("transfer_left", reason, "participant", user.id, user.id)
    assert left.transfer_id == transfer_id
    assert left.details == {"from_status": "assigned", "to_status": status}
    # оставшегося выводит тот же участник: actor — он, subject — оставшийся
    assert brief(remaining_left) == ("transfer_left", "member_left", "participant", user.id, p2.id)
    assert remaining_left.application_id == uuid.UUID(other["id"])
    assert remaining_left.details == {"from_status": "assigned", "to_status": "searching"}
    assert brief(dissolved)[:4] == ("transfer_dissolved", "member_left", "participant", user.id)
    assert dissolved.subject_user_id is None
    assert dissolved.transfer_id == transfer_id
    assert dissolved.details == {"application_ids": [other["id"]]}
    await assert_history_matches_transfers(db_session, event.id)


async def test_leave_pair_with_waiting_third_writes_new_transfer_with_auto_fill(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101, minutes=10)
    await apply(api_client, db_session, event, 102, minutes=20)  # к паре 42 + 101 не подходит

    await act(api_client, db_session, event, "cancel")

    tail = (await rows(db_session, event))[-4:]
    assert [row.action for row in tail] == [
        "transfer_left",
        "transfer_left",
        "transfer_dissolved",
        "transfer_created",
    ]
    rematch = tail[-1]
    assert brief(rematch) == ("transfer_created", "auto_fill", "system", None, None)
    assert rematch.transfer_id != tail[0].transfer_id
    assert len(rematch.details["application_ids"]) == 2
    await assert_history_matches_transfers(db_session, event.id)


async def test_put_that_joins_writes_transfer_joined_from_system(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 101)
    pair = await apply(api_client, db_session, event, 102)
    third = await apply(api_client, db_session, event, 42)

    submitted, joined = (await rows(db_session, event))[-2:]
    assert brief(submitted)[:4] == ("application_submitted", None, "participant", user.id)
    assert brief(joined) == ("transfer_joined", "auto_match", "system", None, user.id)
    assert joined.application_id == uuid.UUID(third.json()["id"])
    assert joined.transfer_id == uuid.UUID(pair.json()["transfer_id"])
    assert joined.details == {}
    await assert_history_matches_transfers(db_session, event.id)


async def test_resume_search_that_joins_writes_status_then_transfer_joined(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 101)
    await apply(api_client, db_session, event, 102)
    await apply(api_client, db_session, event, 42, seek_companions=False)

    await act(api_client, db_session, event, "resume-search")

    actions = [(row.action, row.reason, row.actor_kind) for row in await rows(db_session, event)]
    assert actions[-2:] == [
        ("status_changed", "resume_search", "participant"),
        ("transfer_joined", "auto_match", "system"),
    ]
    await assert_history_matches_transfers(db_session, event.id)


async def test_leave_triple_with_waiting_fourth_writes_leave_then_auto_fill_join(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User, p2: User, p3: User
) -> None:
    p4 = await join(db_session, event, 103)
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101)
    triple = await apply(api_client, db_session, event, 102)
    fourth = await apply(api_client, db_session, event, p4.telegram_id)

    await act(api_client, db_session, event, "go-solo")

    left, joined = (await rows(db_session, event))[-2:]
    assert brief(left) == ("transfer_left", "go_solo", "participant", user.id, user.id)
    assert brief(joined) == ("transfer_joined", "auto_fill", "system", None, p4.id)
    assert joined.application_id == uuid.UUID(fourth.json()["id"])
    assert left.transfer_id == joined.transfer_id == uuid.UUID(triple.json()["transfer_id"])
    await assert_history_matches_transfers(db_session, event.id)


async def test_leave_triple_writes_only_leaver(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User, p2: User, p3: User
) -> None:
    transfer = await make_transfer(db_session, event_id=event.id)
    for person in (user, p2, p3):
        await make_application(
            db_session,
            event_id=event.id,
            user_id=person.id,
            trip_id=await trip_at(db_session, event),
            transfer_id=transfer.id,
            baggage_count=0,
        )

    await act(api_client, db_session, event, "go-solo")

    (row,) = await rows(db_session, event)
    assert brief(row) == ("transfer_left", "go_solo", "participant", user.id, user.id)
    assert row.transfer_id == transfer.id


async def test_failed_scenarios_write_nothing(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101)
    before = len(await rows(db_session, event))
    # ровно те же данные, что в заявке: trip_at() создаёт новый рейс, он бы изменил trip_id
    trip_id = uuid.UUID((await get_app(api_client, event)).json()["trip"]["id"])

    # назначенную заявку теми же данными можно менять (MVP): 200, но ничего не изменилось —
    # ни записи истории, ни подбора; несуществующий рейс по-прежнему отказ
    unchanged = await put_app(api_client, db_session, event, body(trip_id))
    unknown = await put_app(api_client, db_session, event, body(uuid.uuid4()))  # 422: нет рейса

    assert (unchanged.status_code, unknown.status_code) == (200, 422)
    assert len(await rows(db_session, event)) == before


async def test_failed_put_without_phone_writes_nothing(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User
) -> None:
    user.phone = None
    await db_session.flush()
    trip_id = await trip_at(db_session, event)

    response = await put_app(api_client, db_session, event, body(trip_id))

    assert response.status_code == 403
    assert await rows(db_session, event) == []
