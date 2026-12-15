"""GET /admin/participants: состав, фильтры, порядок и счётчики."""

from datetime import timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ApplicationStatus, Event, User
from tests.api.admin.helpers import (
    BASE,
    MISSING_ID,
    applied,
    counters,
    get_participants,
    mixed_group,
    names,
    person,
    trip_at,
)
from tests.factories import (
    get_location,
    make_event,
    make_membership,
    make_trip,
)

# ---------------------------------------------------------------- участники


async def test_empty_group(api_client: AsyncClient, event: Event) -> None:
    response = await get_participants(api_client, event.id)

    assert response.status_code == 200
    assert response.json()["participants"] == []
    assert counters(response) == [0, 0, 0, 0, 0, 0]


async def test_mixed_group(api_client: AsyncClient, db_session: AsyncSession, event: Event) -> None:
    groups = await mixed_group(db_session, event)

    response = await get_participants(api_client, event.id)

    assert response.status_code == 200
    # expected = 2+6+1 (cancelled не в счёт); at_meeting_point = 2+2+1+2 без cancelled
    assert response.json()["counters"] == {
        "expected": 9,
        "searching": 2,
        "assigned": 6,
        "solo": 1,
        "at_meeting_point": 7,
        "departed": 2,
    }
    participants = response.json()["participants"]
    assert names(response) == ["Bob", "Cora", "Dan", "Eve", "Fay", "Gus", "Hal", "Alla"]
    by_name = {p["contact"]["first_name"]: p for p in participants}
    assert by_name["Alla"]["application"] is None
    assert by_name["Alla"]["contact"]["phone"] == "+7999Alla"
    bob = by_name["Bob"]["application"]
    assert bob["status"] == "searching"
    assert bob["passengers"] == 2
    assert bob["at_meeting_point"] is True
    assert bob["transfer_id"] is None
    assert by_name["Cora"]["application"]["transfer_id"] == str(groups["t1"].id)
    assert by_name["Hal"]["application"]["transfer_id"] == str(groups["t2"].id)
    assert by_name["Gus"]["application"]["departed_at"] is not None
    assert by_name["Fay"]["application"]["status"] == "cancelled"


async def test_filter_single_status(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await mixed_group(db_session, event)
    unfiltered = counters(await get_participants(api_client, event.id))

    response = await get_participants(api_client, event.id, params={"status": "assigned"})

    assert names(response) == ["Cora", "Dan", "Gus", "Hal"]
    assert counters(response) == unfiltered


async def test_filter_two_statuses(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await mixed_group(db_session, event)
    unfiltered = counters(await get_participants(api_client, event.id))

    response = await get_participants(
        api_client, event.id, params={"status": ["searching", "solo"]}
    )

    assert names(response) == ["Bob", "Eve"]
    assert counters(response) == unfiltered


async def test_filter_cancelled_excludes_no_application(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await mixed_group(db_session, event)

    response = await get_participants(api_client, event.id, params={"status": "cancelled"})

    assert names(response) == ["Fay"]


async def test_filter_trip_and_combination(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    shared = await trip_at(db_session, event, 5)
    await applied(db_session, event, "Ann", 0, trip_id=shared)
    await applied(db_session, event, "Ben", 0, ApplicationStatus.SOLO, trip_id=shared)
    await applied(db_session, event, "Cat", 60)
    await person(db_session, event, "Zed")
    unfiltered = counters(await get_participants(api_client, event.id))

    by_trip = await get_participants(api_client, event.id, params={"trip_id": str(shared)})
    combined = await get_participants(
        api_client, event.id, params={"trip_id": str(shared), "status": "solo"}
    )
    none = await get_participants(
        api_client, event.id, params={"trip_id": str(shared), "status": "cancelled"}
    )

    assert names(by_trip) == ["Ann", "Ben"]
    assert names(combined) == ["Ben"]
    assert names(none) == []
    assert counters(by_trip) == counters(combined) == unfiltered == [3, 2, 0, 1, 0, 0]
    # без фильтра участник без заявки в списке
    assert names(await get_participants(api_client, event.id)) == ["Ann", "Ben", "Cat", "Zed"]


async def test_filter_unknown_trip_gives_empty(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await mixed_group(db_session, event)

    response = await get_participants(api_client, event.id, params={"trip_id": MISSING_ID})

    assert response.json()["participants"] == []
    assert counters(response)[0] == 9


async def test_filter_arrival_location(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    svo = (await get_location(db_session, "SVO")).id
    dme = (await get_location(db_session, "DME")).id
    to_svo = await make_trip(
        db_session, event_id=event.id, arrival_location_id=svo, scheduled_arrival=BASE
    )
    to_dme = await make_trip(
        db_session,
        event_id=event.id,
        arrival_location_id=dme,
        scheduled_arrival=BASE + timedelta(minutes=30),
    )
    await applied(db_session, event, "Ann", 0, trip_id=to_svo.id)
    await applied(db_session, event, "Ben", 0, trip_id=to_dme.id)
    await person(db_session, event, "Zed")  # без заявки
    unfiltered = counters(await get_participants(api_client, event.id))

    by_svo = await get_participants(api_client, event.id, params={"arrival_location_id": str(svo)})
    by_dme = await get_participants(api_client, event.id, params={"arrival_location_id": str(dme)})

    assert names(by_svo) == ["Ann"]
    assert names(by_dme) == ["Ben"]
    assert counters(by_svo) == counters(by_dme) == unfiltered
    # без фильтра в списке все, включая участника без заявки; фильтр его убирает
    assert names(await get_participants(api_client, event.id)) == ["Ann", "Ben", "Zed"]


async def test_order(api_client: AsyncClient, db_session: AsyncSession, event: Event) -> None:
    same = await trip_at(db_session, event, 20)
    await person(db_session, event, "Yuri")
    await person(db_session, event, "Anna")
    await applied(db_session, event, "Zoe", 0, trip_id=same)
    await applied(db_session, event, "Mia", 0, trip_id=same)
    await applied(db_session, event, "Kim", 0, trip_id=same, last_name="B")
    await applied(db_session, event, "Kim", 0, trip_id=same, last_name="A")
    await applied(db_session, event, "Late", 90)
    # расчётное прибытие раньше расписания меняет порядок
    early = await make_trip(
        db_session,
        event_id=event.id,
        scheduled_arrival=BASE + timedelta(minutes=200),
        estimated_arrival=BASE + timedelta(minutes=1),
    )
    await applied(db_session, event, "Est", 0, trip_id=early.id)

    response = await get_participants(api_client, event.id)

    assert names(response) == ["Est", "Kim", "Kim", "Mia", "Zoe", "Late", "Anna", "Yuri"]
    kims = [
        p["contact"]["last_name"]
        for p in response.json()["participants"]
        if p["contact"]["first_name"] == "Kim"
    ]
    assert kims == ["A", "B"]


async def test_admin_as_member_is_listed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, admin: User
) -> None:
    await make_membership(db_session, event_id=event.id, user_id=admin.id)

    response = await get_participants(api_client, event.id)

    assert names(response) == ["Ivan"]
    assert response.json()["participants"][0]["application"] is None


async def test_admin_without_membership_not_listed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await person(db_session, event, "Ann")

    assert names(await get_participants(api_client, event.id)) == ["Ann"]


async def test_other_group_not_included(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    other = await make_event(db_session)
    await applied(db_session, other, "Alien", 0)
    await applied(db_session, event, "Ann", 0)

    response = await get_participants(api_client, event.id)

    assert names(response) == ["Ann"]
    assert counters(response) == [1, 1, 0, 0, 0, 0]
