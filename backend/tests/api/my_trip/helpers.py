"""Общие константы и хелперы тестов."""

import uuid

from httpx import AsyncClient, Response

from tests.api.conftest import USER_TELEGRAM_ID, auth_headers
from tests.helpers.contract import assert_contract

MISSING_ID = "6f1b7a52-3c9e-4f5a-9d44-1a2b3c4d5e6f"
TRIP_PATH = "/events/{event_id}/my-trip"


async def get_trip(
    client: AsyncClient, event_id: uuid.UUID | str, telegram_id: int = USER_TELEGRAM_ID
) -> Response:
    response = await client.get(f"/events/{event_id}/my-trip", headers=auth_headers(telegram_id))
    assert_contract(response, "GET", TRIP_PATH)
    return response
