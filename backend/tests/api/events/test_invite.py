"""GET /events/{id}/invite: ссылка-приглашение и права."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from tests.api.conftest import auth_headers
from tests.factories import make_event, make_membership
from tests.helpers.contract import assert_contract


async def test_invite_for_admin(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id, invite_code="K7Q2ZP")

    response = await api_client.get(f"/events/{event.id}/invite", headers=auth_headers())

    assert response.status_code == 200
    assert_contract(response, "GET", "/events/{event_id}/invite")
    assert response.json() == {
        "code": "K7Q2ZP",
        "link": "https://t.me/test_bot?start=join_K7Q2ZP",
    }


async def test_invite_for_participant_is_403(
    api_client: AsyncClient, db_session: AsyncSession, user: User, other_user: User
) -> None:
    event = await make_event(db_session, admin_id=other_user.id)
    await make_membership(db_session, event_id=event.id, user_id=user.id)

    response = await api_client.get(f"/events/{event.id}/invite", headers=auth_headers())

    assert response.status_code == 403
    assert_contract(response, "GET", "/events/{event_id}/invite")
    assert response.json()["error"]["code"] == "FORBIDDEN"


async def test_invite_for_stranger_is_404(
    api_client: AsyncClient, db_session: AsyncSession, user: User, other_user: User
) -> None:
    event = await make_event(db_session, admin_id=other_user.id)

    response = await api_client.get(f"/events/{event.id}/invite", headers=auth_headers())

    assert response.status_code == 404
    assert_contract(response, "GET", "/events/{event_id}/invite")
