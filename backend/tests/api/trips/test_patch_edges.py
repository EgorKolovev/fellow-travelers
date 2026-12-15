"""PATCH /trips/{id}: граничные проверки времени вылета и прибытия."""

from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event
from tests.api.trips.helpers import (
    fields,
    patch_trip,
)
from tests.factories import (
    make_trip,
)


async def test_patch_estimated_arrival_before_departure(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=event.id)  # вылет 02:30 UTC

    response = await patch_trip(
        api_client, trip.id, {"estimated_arrival": "2026-11-12T05:00:00+05:00"}
    )

    assert response.status_code == 422
    assert fields(response) == {"estimated_arrival": "Расчётное прибытие должно быть позже вылета"}


async def test_patch_departure_after_stored_estimated_arrival(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_trip(
        db_session,
        event_id=event.id,
        scheduled_arrival=datetime(2026, 11, 12, 9, 0, tzinfo=UTC),
        estimated_arrival=datetime(2026, 11, 12, 5, 0, tzinfo=UTC),
    )

    response = await patch_trip(api_client, trip.id, {"scheduled_departure": "2026-11-12T12:00:00"})

    assert response.status_code == 422
    assert fields(response) == {"estimated_arrival": "Расчётное прибытие должно быть позже вылета"}
