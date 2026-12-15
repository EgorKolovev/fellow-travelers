"""Экран поездки с трансфером: состав, контакты, отметки и поезда."""

from datetime import datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, LocationKind, TransportMode, User
from tests.api.applications.helpers import (
    APP_PATH,
    BASE_ARRIVAL,
    act,
    apply,
    body,
    join,
    marks,
    put_app,
    trip_at,
)
from tests.api.conftest import USER_TELEGRAM_ID, auth_headers
from tests.api.my_trip.helpers import get_trip
from tests.factories import (
    get_location,
    make_application,
    make_transfer,
    make_trip,
    make_user,
)
from tests.helpers.contract import assert_contract

# ---------------------------------------------------------------- трансфер


async def test_two_members_see_same_transfer(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, USER_TELEGRAM_ID, baggage_count=1)
    await apply(
        api_client, db_session, event, 101, minutes=10, with_companion=True, baggage_count=1
    )

    mine = (await get_trip(api_client, event.id)).json()
    theirs = (await get_trip(api_client, event.id, 101)).json()

    assert mine["application"]["status"] == "assigned"
    transfer = mine["transfer"]
    assert transfer["id"] == theirs["transfer"]["id"] == mine["application"]["transfer_id"]
    assert transfer["status"] == "active"
    assert transfer["passengers_total"] == 3
    assert transfer["baggage_total"] == 2
    assert [m["is_me"] for m in transfer["members"]] == [True, False]
    assert [m["is_me"] for m in theirs["transfer"]["members"]] == [False, True]
    other = transfer["members"][1]
    assert other["contact"]["phone"] == p2.phone
    assert other["contact"]["first_name"] == p2.first_name
    assert other["passengers"] == 2
    assert other["departed_at"] is None
    assert other["at_meeting_point"] is False
    assert transfer["members"][0]["contact"]["username"] == "ivan"


async def test_train_member_has_trip_mode(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    departure = await get_location(db_session, "MOW-LEN", LocationKind.STATION)
    arrival = await get_location(db_session, "SPB-MOS", LocationKind.STATION)
    train = await make_trip(
        db_session,
        event_id=event.id,
        mode=TransportMode.TRAIN,
        number="001А",
        departure_location_id=departure.id,
        arrival_location_id=arrival.id,
    )
    for telegram_id in (USER_TELEGRAM_ID, 101):
        await put_app(api_client, db_session, event, body(train.id), telegram_id)

    members = (await get_trip(api_client, event.id)).json()["transfer"]["members"]

    assert [m["trip_mode"] for m in members] == ["train", "train"]
    assert [m["trip_number"] for m in members] == ["001А", "001А"]


async def test_member_without_username_shows_null_username_to_fellow_traveler(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    # телефон выдаёт бот, поэтому сеем его напрямую; username приходит только из initData
    no_username = await make_user(db_session, telegram_id=105, phone="+79990000105")
    headers = auth_headers(105, username=None)  # initData без username

    joined = await api_client.post(f"/invites/{event.invite_code}/join", headers=headers)
    assert joined.status_code == 201
    assert_contract(joined, "POST", "/invites/{code}/join")

    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    trip_id = await trip_at(db_session, event, minutes=5)
    put = await api_client.put(
        f"/events/{event.id}/my-application", json=body(trip_id), headers=headers
    )
    assert put.status_code == 201
    assert_contract(put, "PUT", APP_PATH)
    assert put.json()["status"] == "assigned"

    transfer = (await get_trip(api_client, event.id)).json()["transfer"]
    assert transfer is not None
    assert transfer["passengers_total"] == 2
    me = next(member for member in transfer["members"] if member["is_me"])
    other = next(member for member in transfer["members"] if not member["is_me"])
    assert me["contact"]["username"] == "ivan"  # для контраста: у попутчика username есть
    assert other["contact"]["user_id"] == str(no_username.id)
    assert other["contact"]["username"] is None
    assert other["contact"]["phone"] == "+79990000105"


async def test_other_transfer_contacts_hidden(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    await apply(api_client, db_session, event, 101, minutes=5)
    transfer = await make_transfer(db_session, event_id=event.id)
    stranger_a = await join(db_session, event, 103)
    stranger_b = await join(db_session, event, 104)
    for person in (stranger_a, stranger_b):
        await make_application(
            db_session, event_id=event.id, user_id=person.id, transfer_id=transfer.id
        )

    data = (await get_trip(api_client, event.id)).json()

    ids = {m["contact"]["user_id"] for m in data["transfer"]["members"]}
    assert str(stranger_a.id) not in ids
    assert str(stranger_b.id) not in ids
    assert len(ids) == 2
    other = (await get_trip(api_client, event.id, 103)).json()
    assert other["transfer"]["id"] == str(transfer.id)
    assert str(p2.id) not in {m["contact"]["user_id"] for m in other["transfer"]["members"]}


async def test_go_solo_clears_transfer(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    await apply(api_client, db_session, event, 101, minutes=5)
    await act(api_client, db_session, event, "go-solo")

    data = (await get_trip(api_client, event.id)).json()

    assert data["application"]["status"] == "solo"
    assert data["transfer"] is None
    assert data["taxi"]["to"]["address"] == "Отель"


async def test_cancelled_application_visible_in_my_trip(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    await apply(api_client, db_session, event, 101, minutes=5)
    await act(api_client, db_session, event, "cancel")

    data = (await get_trip(api_client, event.id)).json()

    assert data["application"]["status"] == "cancelled"
    assert data["application"]["transfer_id"] is None
    assert data["transfer"] is None
    assert data["event"]["id"] == str(event.id)
    assert data["event"]["is_participant"] is True
    assert data["taxi"]["from"]["address"] == "Терминал D"
    assert data["taxi"]["to"]["address"] == "Отель"


async def test_marks_visible_to_fellow_traveler(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    await apply(api_client, db_session, event, 101, minutes=5)
    await marks(api_client, db_session, event, {"at_meeting_point": True}, 101)

    members = (await get_trip(api_client, event.id)).json()["transfer"]["members"]
    assert [m["at_meeting_point"] for m in members] == [False, True]

    await marks(api_client, db_session, event, {"departed": True}, 101)
    members = (await get_trip(api_client, event.id)).json()["transfer"]["members"]
    assert members[0]["departed_at"] is None
    assert members[1]["departed_at"] is not None


async def test_departed_transfer_is_returned(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    await apply(api_client, db_session, event, 101, minutes=5)
    await marks(api_client, db_session, event, {"departed": True}, USER_TELEGRAM_ID)
    await marks(api_client, db_session, event, {"departed": True}, 101)

    transfer = (await get_trip(api_client, event.id)).json()["transfer"]

    assert transfer["status"] == "departed"
    assert all(m["departed_at"] is not None for m in transfer["members"])


async def test_members_ordered_by_arrival(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, USER_TELEGRAM_ID, minutes=10)
    await apply(api_client, db_session, event, 101, minutes=0)

    members = (await get_trip(api_client, event.id)).json()["transfer"]["members"]

    assert [m["is_me"] for m in members] == [False, True]
    arrivals = [datetime.fromisoformat(m["effective_arrival"]) for m in members]
    assert arrivals == sorted(arrivals)


async def test_effective_arrival_uses_airport_offset(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)
    await apply(api_client, db_session, event, 101, minutes=5)

    members = (await get_trip(api_client, event.id)).json()["transfer"]["members"]

    # SVO — Москва, +03:00
    assert members[0]["effective_arrival"] == "2026-11-12T08:05:00+03:00"
    assert datetime.fromisoformat(members[0]["effective_arrival"]) == BASE_ARRIVAL
    assert members[0]["trip_number"].startswith("SU")
