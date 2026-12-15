"""Доступ к админским спискам участников и трансферов."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.admin.helpers import (
    MISSING_ID,
    PARTICIPANTS_PATH,
    TRANSFERS_PATH,
    get_participants,
    get_transfers,
)
from tests.api.conftest import USER_TELEGRAM_ID
from tests.factories import (
    make_membership,
)
from tests.helpers.contract import assert_contract

# ---------------------------------------------------------------- доступ


@pytest.mark.parametrize("path", [PARTICIPANTS_PATH, TRANSFERS_PATH])
async def test_requires_auth(api_client: AsyncClient, path: str) -> None:
    response = await api_client.get(path.format(event_id=MISSING_ID))

    assert response.status_code == 401
    assert_contract(response, "GET", path)


async def test_stranger_gets_404(api_client: AsyncClient, event: Event, other_user: User) -> None:
    assert (await get_participants(api_client, event.id, 43)).status_code == 404
    assert (await get_transfers(api_client, event.id, 43)).status_code == 404


async def test_unknown_event_gets_404(api_client: AsyncClient, admin: User) -> None:
    assert (await get_participants(api_client, MISSING_ID)).status_code == 404
    assert (await get_transfers(api_client, MISSING_ID)).status_code == 404


async def test_member_gets_403(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User
) -> None:
    await make_membership(db_session, event_id=event.id, user_id=user.id)

    assert (await get_participants(api_client, event.id, USER_TELEGRAM_ID)).status_code == 403
    assert (await get_transfers(api_client, event.id, USER_TELEGRAM_ID)).status_code == 403


@pytest.mark.parametrize(
    "params",
    [
        {"status": "bogus"},
        {"status": ["searching", "bogus"]},
        {"trip_id": "not-a-uuid"},
        {"arrival_location_id": "not-a-uuid"},
    ],
)
async def test_invalid_filter_is_422(
    api_client: AsyncClient, event: Event, params: dict[str, Any]
) -> None:
    response = await get_participants(api_client, event.id, params=params)

    assert response.status_code == 422
