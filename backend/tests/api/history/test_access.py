"""Доступ и валидация параметров GET /admin/history."""

from typing import Any

import pytest
from httpx import AsyncClient

from app.models import Event, User
from tests.api.conftest import USER_TELEGRAM_ID
from tests.api.history.helpers import (
    HISTORY_PATH,
    MISSING_ID,
    get_history,
)
from tests.helpers.contract import assert_contract

# ---------------------------------------------------------------- доступ


async def test_requires_auth(api_client: AsyncClient) -> None:
    response = await api_client.get(HISTORY_PATH.format(event_id=MISSING_ID))

    assert response.status_code == 401
    assert_contract(response, "GET", HISTORY_PATH)


async def test_stranger_gets_404(api_client: AsyncClient, event: Event, other_user: User) -> None:
    response = await get_history(api_client, event.id, 43)

    assert response.status_code == 404


async def test_unknown_event_gets_404(api_client: AsyncClient, admin: User) -> None:
    response = await get_history(api_client, MISSING_ID)

    assert response.status_code == 404


async def test_member_gets_403(api_client: AsyncClient, event: Event, member: User) -> None:
    response = await get_history(api_client, event.id, USER_TELEGRAM_ID)

    assert response.status_code == 403


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 201},
        {"limit": "many"},
        {"before_seq": 0},
        {"before_seq": -5},
        {"before_seq": "last"},
    ],
)
async def test_invalid_params_are_422(
    api_client: AsyncClient, event: Event, params: dict[str, Any]
) -> None:
    response = await get_history(api_client, event.id, params=params)

    assert response.status_code == 422
