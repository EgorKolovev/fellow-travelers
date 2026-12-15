"""PATCH /events/{id}: частичное обновление и валидация."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from tests.api.conftest import auth_headers
from tests.api.events.helpers import (
    CHAT_URL_MESSAGE,
    INVALID_CHAT_URLS,
    MISSING_ID,
    VALID_CHAT_URLS,
    error_fields,
    event_payload,
)
from tests.factories import make_event, make_membership
from tests.helpers.contract import assert_contract


async def test_patch_updates_only_given_field(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id, chat_url="https://t.me/my_group_chat")

    response = await api_client.patch(
        f"/events/{event.id}", json={"title": "Новое имя"}, headers=auth_headers()
    )

    assert response.status_code == 200
    assert_contract(response, "PATCH", "/events/{event_id}")
    body = response.json()
    assert body["title"] == "Новое имя"
    assert body["starts_on"] == "2026-11-12"
    assert body["ends_on"] == "2026-11-14"
    assert body["meeting_point"]["address"] == "Терминал D"
    assert body["destination"]["address"] == "Отель"
    assert body["chat_url"] == "https://t.me/my_group_chat"
    assert body["join_open"] is True


async def test_patch_updates_points_and_dates(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id)

    response = await api_client.patch(
        f"/events/{event.id}",
        json={
            "starts_on": "2026-11-20",
            "ends_on": "2026-11-22",
            "meeting_point": {"address": "Терминал B"},
            "pickup_point": {"address": "Выход 5", "lat": 1, "lon": 2},
            "meeting_instruction": "Новая инструкция",
        },
        headers=auth_headers(),
    )

    assert_contract(response, "PATCH", "/events/{event_id}")
    body = response.json()
    assert body["starts_on"] == "2026-11-20"
    assert body["meeting_point"]["address"] == "Терминал B"
    assert body["pickup_point"] == {"address": "Выход 5", "lat": 1.0, "lon": 2.0}
    assert body["meeting_instruction"] == "Новая инструкция"


async def test_patch_null_pickup_point_resets_it(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(
        db_session, admin_id=user.id, pickup_point={"address": "П2", "lat": None, "lon": None}
    )

    response = await api_client.patch(
        f"/events/{event.id}", json={"pickup_point": None}, headers=auth_headers()
    )

    assert_contract(response, "PATCH", "/events/{event_id}")
    body = response.json()
    assert body["pickup_point"] == body["meeting_point"]
    await db_session.refresh(event)
    assert event.pickup_point is None


async def test_patch_null_chat_url_removes_it(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id, chat_url="https://t.me/my_group_chat")

    response = await api_client.patch(
        f"/events/{event.id}", json={"chat_url": None}, headers=auth_headers()
    )

    assert_contract(response, "PATCH", "/events/{event_id}")
    assert response.json()["chat_url"] is None


@pytest.mark.parametrize("chat_url", VALID_CHAT_URLS)
async def test_patch_accepts_telegram_chat_url(
    api_client: AsyncClient, db_session: AsyncSession, user: User, chat_url: str
) -> None:
    event = await make_event(db_session, admin_id=user.id)

    response = await api_client.patch(
        f"/events/{event.id}", json={"chat_url": chat_url}, headers=auth_headers()
    )

    assert response.status_code == 200
    assert_contract(response, "PATCH", "/events/{event_id}")
    assert response.json()["chat_url"] == chat_url


@pytest.mark.parametrize("chat_url", INVALID_CHAT_URLS)
async def test_patch_rejects_non_telegram_chat_url(
    api_client: AsyncClient, db_session: AsyncSession, user: User, chat_url: str
) -> None:
    event = await make_event(db_session, admin_id=user.id)

    response = await api_client.patch(
        f"/events/{event.id}", json={"chat_url": chat_url}, headers=auth_headers()
    )

    assert response.status_code == 422
    assert_contract(response, "PATCH", "/events/{event_id}")
    assert error_fields(response)["chat_url"] == CHAT_URL_MESSAGE


async def test_patch_join_open_false(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id)

    response = await api_client.patch(
        f"/events/{event.id}", json={"join_open": False}, headers=auth_headers()
    )

    assert_contract(response, "PATCH", "/events/{event_id}")
    assert response.json()["join_open"] is False
    await db_session.refresh(event)
    assert event.join_open is False


async def test_patch_empty_body_changes_nothing(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id)

    response = await api_client.patch(f"/events/{event.id}", json={}, headers=auth_headers())

    assert_contract(response, "PATCH", "/events/{event_id}")
    assert response.json()["title"] == "Конференция"


@pytest.mark.parametrize(
    "field",
    [
        "title",
        "starts_on",
        "ends_on",
        "meeting_point",
        "destination",
        "meeting_instruction",
        "join_open",
    ],
)
async def test_patch_null_for_required_field_is_422(
    api_client: AsyncClient, db_session: AsyncSession, user: User, field: str
) -> None:
    event = await make_event(db_session, admin_id=user.id)

    response = await api_client.patch(
        f"/events/{event.id}", json={field: None}, headers=auth_headers()
    )

    assert response.status_code == 422
    assert_contract(response, "PATCH", "/events/{event_id}")
    assert field in error_fields(response)


async def test_patch_unknown_field_is_422(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id)

    response = await api_client.patch(
        f"/events/{event.id}", json={"invite_code": "ZZZZZZ"}, headers=auth_headers()
    )

    assert response.status_code == 422
    assert_contract(response, "PATCH", "/events/{event_id}")


async def test_patch_ends_on_before_current_starts_on_is_422(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id)

    response = await api_client.patch(
        f"/events/{event.id}", json={"ends_on": "2026-11-01"}, headers=auth_headers()
    )

    assert response.status_code == 422
    assert_contract(response, "PATCH", "/events/{event_id}")
    assert error_fields(response) == {"ends_on": "Дата окончания раньше даты начала"}
    await db_session.refresh(event)
    assert event.ends_on.isoformat() == "2026-11-14"


async def test_patch_starts_on_after_current_ends_on_is_422(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id)

    response = await api_client.patch(
        f"/events/{event.id}", json={"starts_on": "2026-12-01"}, headers=auth_headers()
    )

    assert response.status_code == 422
    assert_contract(response, "PATCH", "/events/{event_id}")
    assert "ends_on" in error_fields(response)


async def test_patch_by_participant_is_403(
    api_client: AsyncClient, db_session: AsyncSession, user: User, other_user: User
) -> None:
    event = await make_event(db_session, admin_id=other_user.id)
    await make_membership(db_session, event_id=event.id, user_id=user.id)

    response = await api_client.patch(
        f"/events/{event.id}", json={"title": "Взлом"}, headers=auth_headers()
    )

    assert response.status_code == 403
    assert_contract(response, "PATCH", "/events/{event_id}")
    assert response.json()["error"]["code"] == "FORBIDDEN"


async def test_patch_by_stranger_is_404(
    api_client: AsyncClient, db_session: AsyncSession, user: User, other_user: User
) -> None:
    event = await make_event(db_session, admin_id=other_user.id)

    response = await api_client.patch(
        f"/events/{event.id}", json={"title": "Взлом"}, headers=auth_headers()
    )

    assert response.status_code == 404
    assert_contract(response, "PATCH", "/events/{event_id}")


async def test_patch_missing_event_is_404(api_client: AsyncClient, user: User) -> None:
    response = await api_client.patch(
        f"/events/{MISSING_ID}", json={"title": "X"}, headers=auth_headers()
    )

    assert response.status_code == 404
    assert_contract(response, "PATCH", "/events/{event_id}")


async def test_patch_of_one_event_leaves_other_untouched(
    api_client: AsyncClient, user: User
) -> None:
    first = await api_client.post("/events", json=event_payload(), headers=auth_headers())
    second = await api_client.post("/events", json=event_payload(), headers=auth_headers())
    assert_contract(first, "POST", "/events")
    assert_contract(second, "POST", "/events")

    patched = await api_client.patch(
        f"/events/{first.json()['id']}",
        json={
            "title": "Другая группа",
            "destination": {"address": "Другой отель", "lat": 1.5, "lon": 2.5},
        },
        headers=auth_headers(),
    )
    assert patched.status_code == 200
    assert_contract(patched, "PATCH", "/events/{event_id}")
    assert patched.json()["title"] == "Другая группа"
    assert patched.json()["destination"]["address"] == "Другой отель"

    response = await api_client.get(f"/events/{second.json()['id']}", headers=auth_headers())

    assert response.status_code == 200
    assert_contract(response, "GET", "/events/{event_id}")
    body = response.json()
    assert body["title"] == "Конференция"
    assert body["starts_on"] == "2026-11-12"
    assert body["ends_on"] == "2026-11-14"
    assert body["meeting_point"] == {"address": "Терминал D", "lat": 55.97, "lon": 37.41}
    assert body["destination"] == {"address": "Отель", "lat": None, "lon": None}
    assert body["pickup_point"] == body["meeting_point"]
    assert body["meeting_instruction"] == "У стойки информации"
    assert body["chat_url"] is None
    assert body["join_open"] is True
