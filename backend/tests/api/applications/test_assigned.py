"""PUT назначенной заявки: совместимая правка остаётся в трансфере."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    User,
)
from tests.api.applications.helpers import (
    apply,
    body,
    get_app,
    put_app,
    trip_at,
)

# ---------------------------------------------------------------- assigned


async def test_put_when_assigned_applies_compatible_change(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 42)
    pair = await apply(api_client, db_session, event, 101)
    transfer_id = pair.json()["transfer_id"]
    trip_id = await trip_at(db_session, event, 1)

    response = await put_app(api_client, db_session, event, body(trip_id, baggage_count=2))

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "assigned"
    assert data["transfer_id"] == transfer_id
    assert data["baggage_count"] == 2
    assert data["trip"]["id"] == str(trip_id)
    assert (await get_app(api_client, event, 101)).json()["transfer_id"] == transfer_id
