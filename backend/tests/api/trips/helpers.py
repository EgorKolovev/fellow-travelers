"""Общие константы и хелперы тестов."""

from typing import Any

from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, LocationKind, TransportMode, Trip
from tests.api.conftest import auth_headers
from tests.factories import (
    get_location,
    make_trip,
)
from tests.helpers.contract import assert_contract

MISSING_ID = "6f1b7a52-3c9e-4f5a-9d44-1a2b3c4d5e6f"
OTHER_TELEGRAM_ID = 43


async def trip_payload(session: AsyncSession, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "mode": "flight",
        "number": "SU 1234",
        "departure_location_id": str((await get_location(session, "OVB")).id),
        "arrival_location_id": str((await get_location(session, "SVO")).id),
        "scheduled_departure": "2026-11-12T07:30:00",
        "scheduled_arrival": "2026-11-12T10:05:00",
    }
    payload.update(overrides)
    return payload


async def train_payload(session: AsyncSession, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "mode": "train",
        "number": "001а",
        "departure_location_id": str(
            (await get_location(session, "MOW-LEN", LocationKind.STATION)).id
        ),
        "arrival_location_id": str(
            (await get_location(session, "SPB-MOS", LocationKind.STATION)).id
        ),
        "scheduled_departure": "2026-11-12T07:30:00",
        "scheduled_arrival": "2026-11-12T11:05:00",
    }
    payload.update(overrides)
    return payload


def fields(response: Response) -> dict[str, str]:
    result: dict[str, str] = response.json()["error"]["details"]["fields"]
    return result


async def make_train(session: AsyncSession, event: Event, **overrides: Any) -> Trip:
    overrides.setdefault("mode", TransportMode.TRAIN)
    overrides.setdefault("number", "001А")
    overrides.setdefault(
        "departure_location_id",
        (await get_location(session, "MOW-LEN", LocationKind.STATION)).id,
    )
    overrides.setdefault(
        "arrival_location_id",
        (await get_location(session, "SPB-MOS", LocationKind.STATION)).id,
    )
    return await make_trip(session, event_id=event.id, **overrides)


async def post_trip(
    client: AsyncClient, event_id: Any, payload: dict[str, Any], telegram_id: int = 42
) -> Response:
    response = await client.post(
        f"/events/{event_id}/trips", json=payload, headers=auth_headers(telegram_id)
    )
    assert_contract(response, "POST", "/events/{event_id}/trips")
    return response


async def patch_trip(
    client: AsyncClient, trip_id: Any, payload: dict[str, Any], telegram_id: int = 42
) -> Response:
    response = await client.patch(
        f"/trips/{trip_id}", json=payload, headers=auth_headers(telegram_id)
    )
    assert_contract(response, "PATCH", "/trips/{trip_id}")
    return response


async def delete_trip(client: AsyncClient, trip_id: Any, telegram_id: int = 42) -> Response:
    response = await client.delete(f"/trips/{trip_id}", headers=auth_headers(telegram_id))
    assert_contract(response, "DELETE", "/trips/{trip_id}")
    return response
