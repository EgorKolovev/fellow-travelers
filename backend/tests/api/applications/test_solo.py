"""Заявка в статусе solo: правки и возврат в поиск."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    User,
)
from tests.api.applications.helpers import (
    act,
    apply,
    body,
    get_app,
    join,
    put_app,
    trip_at,
)

# ---------------------------------------------------------------- solo


async def test_put_when_solo_updates_and_stays_solo(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 101)
    await apply(api_client, db_session, event, 42)
    await act(api_client, db_session, event, "go-solo")
    await act(api_client, db_session, event, "go-solo")
    other = await join(db_session, event, 110)
    await apply(api_client, db_session, event, other.telegram_id)  # свободная совместимая
    trip_id = await trip_at(db_session, event, 1)

    response = await put_app(
        api_client, db_session, event, body(trip_id, baggage_count=2, with_companion=True)
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "solo"
    assert data["baggage_count"] == 2
    assert data["passengers"] == 2
    assert data["trip"]["id"] == str(trip_id)
    assert data["transfer_id"] is None


async def test_solo_resume_search_matches(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 101)
    await apply(api_client, db_session, event, 42, max_wait_minutes=0)
    # 101 и 42 собрались; 42 уходит в solo, 101 снова ищет
    await act(api_client, db_session, event, "go-solo")

    resumed = await act(api_client, db_session, event, "resume-search")

    assert resumed.json()["status"] == "assigned"
    assert (await get_app(api_client, event, 101)).json()["status"] == "assigned"
