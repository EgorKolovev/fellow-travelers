"""Доступ к админским действиям с трансферами: 403 и 404."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
)
from tests.api.admin_transfers.helpers import (
    APPLICATION_DEPARTED_PATH,
    MEMBERS_PATH,
    TRANSFER_DEPARTED_PATH,
    TRANSFERS_PATH,
    call,
    gathered,
)
from tests.api.conftest import OTHER_TELEGRAM_ID, USER_TELEGRAM_ID
from tests.factories import (
    make_membership,
)

# ---------------------------------------------------------------- доступ


ACCESS_CASES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("POST", TRANSFERS_PATH, {"application_ids": []}),
    ("PUT", MEMBERS_PATH, {"application_ids": []}),
    ("POST", APPLICATION_DEPARTED_PATH, None),
    ("POST", TRANSFER_DEPARTED_PATH, None),
]


@pytest.fixture
async def transfer_ids(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> dict[str, str]:
    transfer_id, (first, _) = await gathered(api_client, db_session, event.id, "Ann", "Ben")
    return {
        "event_id": str(event.id),
        "transfer_id": transfer_id,
        "application_id": str(first.id),
    }


@pytest.mark.parametrize(("method", "template", "payload"), ACCESS_CASES)
async def test_member_gets_403_and_stranger_404(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    user: Any,
    transfer_ids: dict[str, str],
    method: str,
    template: str,
    payload: Any,
) -> None:
    await make_membership(db_session, event_id=event.id, user_id=user.id)

    member = await call(
        api_client,
        method,
        template,
        expect=403,
        telegram_id=USER_TELEGRAM_ID,
        json=payload,
        **transfer_ids,
    )
    assert member.json()["error"]["code"] == "FORBIDDEN"
    stranger = await call(
        api_client,
        method,
        template,
        expect=404,
        telegram_id=OTHER_TELEGRAM_ID,
        json=payload,
        **transfer_ids,
    )
    assert stranger.json()["error"]["code"] == "NOT_FOUND"
