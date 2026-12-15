"""GET /events/{id}: чтение группы и права доступа."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from tests.api.conftest import auth_headers
from tests.api.events.helpers import (
    MISSING_ID,
    error_fields,
)
from tests.factories import make_event, make_membership
from tests.helpers.contract import assert_contract


async def test_get_event_as_admin(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id)

    response = await api_client.get(f"/events/{event.id}", headers=auth_headers())

    assert response.status_code == 200
    assert_contract(response, "GET", "/events/{event_id}")
    body = response.json()
    assert body["id"] == str(event.id)
    assert body["is_admin"] is True
    assert body["is_participant"] is False
    assert body["pickup_point"] == body["meeting_point"]


async def test_get_event_as_participant(
    api_client: AsyncClient, db_session: AsyncSession, user: User, other_user: User
) -> None:
    event = await make_event(db_session, admin_id=other_user.id)
    await make_membership(db_session, event_id=event.id, user_id=user.id)

    response = await api_client.get(f"/events/{event.id}", headers=auth_headers())

    assert response.status_code == 200
    assert_contract(response, "GET", "/events/{event_id}")
    assert response.json()["is_admin"] is False
    assert response.json()["is_participant"] is True


async def test_get_event_returns_explicit_pickup_point(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(
        db_session, admin_id=user.id, pickup_point={"address": "П2", "lat": None, "lon": None}
    )

    response = await api_client.get(f"/events/{event.id}", headers=auth_headers())

    assert_contract(response, "GET", "/events/{event_id}")
    assert response.json()["pickup_point"]["address"] == "П2"


async def test_get_event_by_stranger_is_404(
    api_client: AsyncClient, db_session: AsyncSession, user: User, other_user: User
) -> None:
    event = await make_event(db_session, admin_id=other_user.id)

    response = await api_client.get(f"/events/{event.id}", headers=auth_headers())

    assert response.status_code == 404
    assert_contract(response, "GET", "/events/{event_id}")
    assert response.json()["error"]["code"] == "NOT_FOUND"


async def test_get_missing_event_is_404(api_client: AsyncClient, user: User) -> None:
    response = await api_client.get(f"/events/{MISSING_ID}", headers=auth_headers())

    assert response.status_code == 404
    assert_contract(response, "GET", "/events/{event_id}")
    assert response.json()["error"]["message"] == "Группа не найдена"


async def test_get_event_invalid_uuid_is_422(api_client: AsyncClient, user: User) -> None:
    response = await api_client.get("/events/not-a-uuid", headers=auth_headers())

    assert response.status_code == 422
    assert_contract(response, "GET", "/events/{event_id}")
    assert "event_id" in error_fields(response)
