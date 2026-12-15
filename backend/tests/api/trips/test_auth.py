"""Требование авторизации для всех эндпоинтов рейсов."""

import pytest
from httpx import AsyncClient

from tests.api.trips.helpers import (
    MISSING_ID,
)
from tests.helpers.contract import assert_contract

# ---------------------------------------------------------------- 401


@pytest.mark.parametrize(
    ("method", "url", "template"),
    [
        ("GET", f"/events/{MISSING_ID}/trips", "/events/{event_id}/trips"),
        ("POST", f"/events/{MISSING_ID}/trips", "/events/{event_id}/trips"),
        ("PATCH", f"/trips/{MISSING_ID}", "/trips/{trip_id}"),
        ("DELETE", f"/trips/{MISSING_ID}", "/trips/{trip_id}"),
    ],
)
async def test_requires_auth(api_client: AsyncClient, method: str, url: str, template: str) -> None:
    response = await api_client.request(method, url)

    assert response.status_code == 401
    assert_contract(response, method, template)
