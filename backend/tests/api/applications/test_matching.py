"""Подбор: сборка пары, вместимость, совместимость и дополнение трансферов."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    Transfer,
    TransferOrigin,
    TransferStatus,
    User,
)
from tests.api.applications.helpers import (
    apply,
    get_app,
    join,
    marks,
    members_of,
    transfer_count,
    transfer_status,
    trip_at,
)
from tests.factories import (
    make_application,
    make_event,
    make_membership,
    make_transfer,
)
from tests.helpers.audit_replay import assert_history_matches_transfers, audit_rows

# ---------------------------------------------------------------- подбор


async def test_two_compatible_are_assigned(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    first = await apply(api_client, db_session, event, 42)
    second = await apply(api_client, db_session, event, 101, minutes=5)

    assert first.status_code == 201
    assert first.json()["status"] == "searching"
    assert second.status_code == 201
    assert second.json()["status"] == "assigned"
    transfer_id = second.json()["transfer_id"]
    assert transfer_id is not None
    mine = (await get_app(api_client, event)).json()
    assert mine["status"] == "assigned"
    assert mine["transfer_id"] == transfer_id
    assert await transfer_count(db_session, event) == 1
    transfer = await db_session.get(Transfer, uuid.UUID(transfer_id))
    assert transfer is not None
    assert (await transfer_status(db_session, transfer.id)) == TransferStatus.ACTIVE


async def test_example_a_b(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    # А: 10:00, ждёт 15 мин; Б: 10:10, ждёт 0
    await apply(api_client, db_session, event, 42, minutes=0, max_wait_minutes=15)
    second = await apply(api_client, db_session, event, 101, minutes=10, max_wait_minutes=0)

    assert second.json()["status"] == "assigned"
    assert (await get_app(api_client, event)).json()["status"] == "assigned"


async def test_incompatible_wait_stays_searching(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 42, minutes=0, max_wait_minutes=0)
    second = await apply(api_client, db_session, event, 101, minutes=10, max_wait_minutes=15)

    assert second.json()["status"] == "searching"
    assert (await get_app(api_client, event)).json()["status"] == "searching"
    assert await transfer_count(db_session, event) == 0


async def test_four_passengers_not_assembled(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 42, with_companion=True)
    second = await apply(api_client, db_session, event, 101, with_companion=True)

    assert second.json()["status"] == "searching"
    assert await transfer_count(db_session, event) == 0


async def test_companion_counts_as_two_passengers(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 42, with_companion=True)
    second = await apply(api_client, db_session, event, 101)
    third = await apply(api_client, db_session, event, 102)

    assert second.json()["status"] == "assigned"  # 2 + 1 = 3 пассажира
    assert second.json()["passengers"] == 1
    assert third.json()["status"] == "searching"


async def test_baggage_limit(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 42, baggage_count=2)
    second = await apply(api_client, db_session, event, 101, baggage_count=1)

    assert second.json()["status"] == "searching"


async def test_different_arrival_airports_not_mixed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 42)
    second = await apply(api_client, db_session, event, 101, arrival="OVB")

    assert second.json()["status"] == "searching"
    assert second.json()["trip"]["arrival_location"]["code"] == "OVB"


async def test_other_event_not_mixed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User
) -> None:
    other_event = await make_event(db_session)
    stranger = await join(db_session, other_event, 103)
    await apply(api_client, db_session, other_event, stranger.telegram_id)
    await make_membership(db_session, event_id=other_event.id, user_id=user.id)

    response = await apply(api_client, db_session, event, 42)

    assert response.json()["status"] == "searching"
    assert await transfer_count(db_session, event) == 0
    assert await transfer_count(db_session, other_event) == 0


async def test_departed_not_matched(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 42)
    assert (await marks(api_client, db_session, event, {"departed": True})).status_code == 200

    second = await apply(api_client, db_session, event, 101)

    assert second.json()["status"] == "searching"
    assert (await get_app(api_client, event)).json()["status"] == "searching"


async def test_third_joins_existing_pair(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 42)
    pair = await apply(api_client, db_session, event, 101)
    transfer_id = pair.json()["transfer_id"]

    third = await apply(api_client, db_session, event, 102)

    assert third.status_code == 201
    assert third.json()["status"] == "assigned"
    assert third.json()["transfer_id"] == transfer_id
    for telegram_id in (42, 101):
        assert (await get_app(api_client, event, telegram_id)).json()["transfer_id"] == transfer_id
    assert await transfer_count(db_session, event) == 1
    assert await members_of(db_session, transfer_id) == 3
    joined = [
        row for row in await audit_rows(db_session, event.id) if row.action == "transfer_joined"
    ]
    assert [(row.reason, row.actor_kind, str(row.transfer_id)) for row in joined] == [
        ("auto_match", "system", transfer_id)
    ]
    assert joined[0].application_id == uuid.UUID(third.json()["id"])
    await assert_history_matches_transfers(db_session, event.id)


async def test_fourth_waits_for_full_transfer_then_pairs_with_fifth(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101)
    await apply(api_client, db_session, event, 102)  # третий: машина полная
    fourth = await join(db_session, event, 103)
    fifth = await join(db_session, event, 104)

    waiting = await apply(api_client, db_session, event, fourth.telegram_id)
    paired = await apply(api_client, db_session, event, fifth.telegram_id)

    assert waiting.json()["status"] == "searching"
    assert paired.json()["status"] == "assigned"
    assert (
        paired.json()["transfer_id"]
        == (await get_app(api_client, event, 103)).json()["transfer_id"]
    )
    assert await transfer_count(db_session, event) == 2


async def test_no_join_when_member_of_transfer_departed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 42)
    pair = await apply(api_client, db_session, event, 101)
    await marks(api_client, db_session, event, {"departed": True}, 42)

    third = await apply(api_client, db_session, event, 102)

    assert third.json()["status"] == "searching"
    assert third.json()["transfer_id"] is None
    assert await members_of(db_session, pair.json()["transfer_id"]) == 2


async def test_no_join_to_admin_transfer(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User, p2: User, p3: User
) -> None:
    transfer = await make_transfer(db_session, event_id=event.id, origin=TransferOrigin.ADMIN)
    for person in (user, p2):
        await make_application(
            db_session,
            event_id=event.id,
            user_id=person.id,
            trip_id=await trip_at(db_session, event),
            transfer_id=transfer.id,
            baggage_count=0,
        )

    third = await apply(api_client, db_session, event, 102)

    assert third.json()["status"] == "searching"
    assert await members_of(db_session, str(transfer.id)) == 2


async def test_no_join_when_companion_does_not_fit(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 42)
    pair = await apply(api_client, db_session, event, 101)

    third = await apply(api_client, db_session, event, 102, with_companion=True)  # 2 + 2 = 4

    assert third.json()["status"] == "searching"
    assert await members_of(db_session, pair.json()["transfer_id"]) == 2


async def test_no_join_when_baggage_exceeds_limit(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 42, baggage_count=1)
    pair = await apply(api_client, db_session, event, 101, baggage_count=1)

    third = await apply(api_client, db_session, event, 102, baggage_count=1)  # 1 + 1 + 1 = 3 > 2

    assert third.json()["status"] == "searching"
    assert await members_of(db_session, pair.json()["transfer_id"]) == 2


async def test_new_full_group_beats_joining_pair(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    await apply(api_client, db_session, event, 101)
    pair = await apply(api_client, db_session, event, 102)
    # двое ждут и друг с другом совместимы: сервис к такому состоянию не приводит, ставим фабрикой
    waiting = [
        await make_application(
            db_session,
            event_id=event.id,
            trip_id=await trip_at(db_session, event),
            baggage_count=0,
        )
        for _ in range(2)
    ]

    response = await apply(api_client, db_session, event, 42)

    assert response.json()["status"] == "assigned"
    assert response.json()["transfer_id"] != pair.json()["transfer_id"]
    assert await transfer_count(db_session, event) == 2
    assert await members_of(db_session, pair.json()["transfer_id"]) == 2
    assert await members_of(db_session, response.json()["transfer_id"]) == 3
    for application in waiting:
        await db_session.refresh(application)
        assert str(application.transfer_id) == response.json()["transfer_id"]


async def test_third_picks_one_of_two_incompatible(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User, p3: User
) -> None:
    # 42 и 101 несовместимы по багажу, поэтому сначала ждут; 102 с багажом 0 садится к одному из них
    await apply(api_client, db_session, event, 42, baggage_count=2)
    await apply(api_client, db_session, event, 101, baggage_count=2)

    third = await apply(api_client, db_session, event, 102, baggage_count=0)

    assert third.json()["status"] == "assigned"
    assert await transfer_count(db_session, event) == 1
