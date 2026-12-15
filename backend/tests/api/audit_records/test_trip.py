"""История правок рейса админом."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, TripSource, User
from tests.api.audit_records.helpers import brief, rows
from tests.api.trips.helpers import patch_trip
from tests.factories import (
    get_location,
    make_trip,
)

# ---------------------------------------------------------------- рейс


async def test_patch_trip_writes_trip_updated_from_admin(
    api_client: AsyncClient, db_session: AsyncSession, admin_event: Event, user: User
) -> None:
    trip = await make_trip(db_session, event_id=admin_event.id)  # прилёт 05:05 UTC

    response = await patch_trip(api_client, trip.id, {"estimated_arrival": "2026-11-12T09:15:00"})

    assert response.status_code == 200
    (row,) = await rows(db_session, admin_event)
    assert brief(row) == ("trip_updated", "admin_edit", "admin", user.id, None)
    assert (row.trip_id, row.application_id, row.transfer_id) == (trip.id, None, None)
    # Шереметьево — UTC+3: 09:15 местного — 06:15 UTC
    assert row.details == {
        "changed_fields": ["estimated_arrival"],
        "effective_arrival_before": "2026-11-12T05:05:00+00:00",
        "effective_arrival_after": "2026-11-12T06:15:00+00:00",
    }


async def test_patch_trip_lists_only_really_changed_fields(
    api_client: AsyncClient, db_session: AsyncSession, admin_event: Event
) -> None:
    trip = await make_trip(db_session, event_id=admin_event.id, source=TripSource.PROVIDER)
    kgd = await get_location(db_session, "KGD")

    await patch_trip(
        api_client,
        trip.id,
        {
            "number": trip.number.lower(),  # после нормализации то же значение
            "scheduled_departure": trip.scheduled_departure.isoformat(),  # то же значение
            "arrival_location_id": str(kgd.id),
            "scheduled_arrival": "2026-11-12T09:00:00",  # Калининград, UTC+2: 07:00 UTC
        },
    )

    (row,) = await rows(db_session, admin_event)
    assert row.details == {
        "changed_fields": ["arrival_location_id", "scheduled_arrival", "source"],
        "effective_arrival_before": "2026-11-12T05:05:00+00:00",
        "effective_arrival_after": "2026-11-12T07:00:00+00:00",
    }


async def test_patch_trip_without_changes_writes_nothing(
    api_client: AsyncClient, db_session: AsyncSession, admin_event: Event
) -> None:
    trip = await make_trip(db_session, event_id=admin_event.id)

    same = await patch_trip(
        api_client,
        trip.id,
        {
            "number": trip.number,
            "departure_location_id": str(trip.departure_location_id),
            "arrival_location_id": str(trip.arrival_location_id),
            "scheduled_arrival": trip.scheduled_arrival.isoformat(),
            "estimated_arrival": None,
        },
    )
    empty = await patch_trip(api_client, trip.id, {})

    assert (same.status_code, empty.status_code) == (200, 200)
    assert await rows(db_session, admin_event) == []


async def test_failed_patch_trip_writes_nothing(
    api_client: AsyncClient, db_session: AsyncSession, admin_event: Event, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=admin_event.id)
    foreign = await make_trip(db_session, event_id=event.id)

    invalid = await patch_trip(api_client, trip.id, {"scheduled_departure": "2026-11-12T20:00:00"})
    forbidden = await patch_trip(api_client, foreign.id, {"number": "SU7"})

    assert (invalid.status_code, forbidden.status_code) == (422, 403)
    assert await rows(db_session, admin_event) == []
    assert await rows(db_session, event) == []
