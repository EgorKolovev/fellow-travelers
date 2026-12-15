"""GET /admin/transfers: список трансферов группы."""

from datetime import timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, TransferStatus, User
from tests.api.admin.helpers import (
    BASE,
    applied,
    get_transfers,
    trip_at,
)
from tests.factories import (
    make_application,
    make_event,
    make_membership,
    make_transfer,
)

# ---------------------------------------------------------------- трансферы


async def test_transfers_empty(api_client: AsyncClient, event: Event) -> None:
    response = await get_transfers(api_client, event.id)

    assert response.status_code == 200
    assert response.json() == []


async def test_transfers_order_and_content(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, admin: User
) -> None:
    later = await make_transfer(db_session, event_id=event.id)
    earlier = await make_transfer(db_session, event_id=event.id)
    await applied(db_session, event, "L1", 50, transfer_id=later.id, with_companion=True)
    await applied(db_session, event, "L2", 60, transfer_id=later.id)
    await applied(db_session, event, "E1", 5, transfer_id=earlier.id)
    # админ сам в трансфере — всё равно is_me=false
    admin_trip = await trip_at(db_session, event, 70)
    await make_membership(db_session, event_id=event.id, user_id=admin.id)
    await make_application(
        db_session, event_id=event.id, user_id=admin.id, trip_id=admin_trip, transfer_id=earlier.id
    )

    response = await get_transfers(api_client, event.id)

    data = response.json()
    assert [t["id"] for t in data] == [str(earlier.id), str(later.id)]
    assert [m["contact"]["first_name"] for m in data[0]["members"]] == ["E1", "Ivan"]
    assert data[1]["passengers_total"] == 3
    assert all(not m["is_me"] for t in data for m in t["members"])
    assert data[0]["members"][0]["contact"]["phone"] == "+7999E1"


async def test_transfers_tie_broken_by_created_at(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await trip_at(db_session, event, 0)
    first = await make_transfer(db_session, event_id=event.id)
    second = await make_transfer(db_session, event_id=event.id)
    # created_at у обоих может совпасть в одной транзакции — разводим явно
    first.created_at = BASE
    second.created_at = BASE + timedelta(seconds=1)
    await db_session.flush()
    for transfer, name in ((second, "S"), (first, "F")):
        await applied(db_session, event, name, 0, transfer_id=transfer.id, trip_id=trip)

    data = (await get_transfers(api_client, event.id)).json()

    assert [t["id"] for t in data] == [str(first.id), str(second.id)]


async def test_departed_transfer_is_listed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    done = await make_transfer(db_session, event_id=event.id, status=TransferStatus.DEPARTED)
    await applied(db_session, event, "A", 0, transfer_id=done.id, departed_at=BASE)
    await applied(db_session, event, "B", 5, transfer_id=done.id, departed_at=BASE)

    data = (await get_transfers(api_client, event.id)).json()

    assert [t["status"] for t in data] == ["departed"]
    assert all(m["departed_at"] is not None for m in data[0]["members"])


async def test_other_group_transfers_hidden(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    other = await make_event(db_session)
    foreign = await make_transfer(db_session, event_id=other.id)
    await applied(db_session, other, "X", 0, transfer_id=foreign.id)
    await applied(db_session, other, "Y", 5, transfer_id=foreign.id)

    assert (await get_transfers(api_client, event.id)).json() == []
