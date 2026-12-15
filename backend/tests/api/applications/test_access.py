"""Доступ к заявке: 401, 404 и 403."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    User,
)
from tests.api.applications.helpers import (
    ACTIONS,
    APP_PATH,
    MISSING_ID,
    act,
    body,
    error_code,
    get_app,
    marks,
    put_app,
    transfer_count,
    trip_at,
)
from tests.api.conftest import auth_headers
from tests.factories import (
    make_event,
    make_user,
)
from tests.helpers.contract import assert_contract

# ---------------------------------------------------------------- доступ


@pytest.mark.parametrize(
    ("method", "suffix"),
    [
        ("GET", ""),
        ("PUT", ""),
        ("POST", "/go-solo"),
        ("POST", "/resume-search"),
        ("POST", "/cancel"),
        ("PUT", "/marks"),
    ],
)
async def test_requires_auth(api_client: AsyncClient, method: str, suffix: str) -> None:
    response = await api_client.request(method, f"/events/{MISSING_ID}/my-application{suffix}")

    assert response.status_code == 401
    assert_contract(response, method, f"{APP_PATH}{suffix}")


async def test_stranger_gets_404(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, other_user: User
) -> None:
    trip_id = await trip_at(db_session, event)
    headers = auth_headers(43)
    url = f"/events/{event.id}/my-application"

    responses = [
        (await api_client.get(url, headers=headers), "GET", ""),
        (await api_client.put(url, json=body(trip_id), headers=headers), "PUT", ""),
        (await api_client.post(f"{url}/go-solo", headers=headers), "POST", "/go-solo"),
        (await api_client.post(f"{url}/resume-search", headers=headers), "POST", "/resume-search"),
        (await api_client.post(f"{url}/cancel", headers=headers), "POST", "/cancel"),
        (
            await api_client.put(f"{url}/marks", json={"departed": True}, headers=headers),
            "PUT",
            "/marks",
        ),
    ]

    for response, method, suffix in responses:
        assert response.status_code == 404
        assert_contract(response, method, f"{APP_PATH}{suffix}")
    assert await transfer_count(db_session, event) == 0


async def test_admin_without_membership(
    api_client: AsyncClient, db_session: AsyncSession, other_user: User
) -> None:
    event = await make_event(db_session, admin_id=other_user.id)
    trip_id = await trip_at(db_session, event)
    headers = auth_headers(43)
    url = f"/events/{event.id}/my-application"

    put = await api_client.put(url, json=body(trip_id), headers=headers)
    assert put.status_code == 403
    assert error_code(put) == "FORBIDDEN"
    assert put.json()["error"]["message"] == "Чтобы подать заявку, вступите в группу по приглашению"
    assert_contract(put, "PUT", APP_PATH)
    assert (await get_app_status(api_client, event, 43)) == 404
    for method, suffix in [
        ("POST", "/go-solo"),
        ("POST", "/resume-search"),
        ("POST", "/cancel"),
        ("PUT", "/marks"),
    ]:
        response = await api_client.request(
            method, f"{url}{suffix}", headers=headers, json={"departed": True}
        )
        assert response.status_code == 403
        assert error_code(response) == "FORBIDDEN"
        assert_contract(response, method, f"{APP_PATH}{suffix}")


async def test_admin_without_membership_and_phone_gets_forbidden(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    admin = await make_user(db_session, telegram_id=60, phone=None)
    event = await make_event(db_session, admin_id=admin.id)
    trip_id = await trip_at(db_session, event)

    response = await put_app(api_client, db_session, event, body(trip_id), 60)

    assert response.status_code == 403
    assert error_code(response) == "FORBIDDEN"


async def get_app_status(client: AsyncClient, event: Event, telegram_id: int) -> int:
    response = await get_app(client, event, telegram_id)
    return response.status_code


async def test_member_without_application_gets_404(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    response = await get_app(api_client, event)
    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Заявка не найдена"

    for action in ACTIONS:
        response = await act(api_client, db_session, event, action)
        assert response.status_code == 404
        assert error_code(response) == "NOT_FOUND"
    response = await marks(api_client, db_session, event, {"departed": True})
    assert response.status_code == 404
