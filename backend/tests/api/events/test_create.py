"""POST /events: создание группы и валидация полей."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from app.services import events as events_service
from tests.api.conftest import auth_headers
from tests.api.events.helpers import (
    CHAT_URL_MESSAGE,
    INVALID_CHAT_URLS,
    INVITE_CODE_RE,
    VALID_CHAT_URLS,
    error_fields,
    event_payload,
)
from tests.factories import make_event
from tests.helpers.contract import assert_contract


async def test_create_event(api_client: AsyncClient, db_session: AsyncSession, user: User) -> None:
    response = await api_client.post("/events", json=event_payload(), headers=auth_headers())

    assert response.status_code == 201
    assert_contract(response, "POST", "/events")
    body = response.json()
    assert "meeting_point" not in body
    assert "pickup_point" not in body
    assert body["title"] == "Конференция"
    assert body["starts_on"] == "2026-11-12"
    assert body["ends_on"] == "2026-11-14"
    assert body["destination"] == {"address": "Отель", "lat": None, "lon": None}
    assert body["meeting_instruction"] == "У стойки информации"
    assert body["chat_url"] is None
    assert body["join_open"] is True
    assert body["is_admin"] is True
    assert body["is_participant"] is False
    stored = (
        await db_session.execute(select(Event).where(Event.id == uuid.UUID(body["id"])))
    ).scalar_one()
    assert stored.admin_id == user.id
    assert INVITE_CODE_RE.match(stored.invite_code)


async def test_create_event_with_destination_and_chat(api_client: AsyncClient, user: User) -> None:
    payload = event_payload(
        destination={"address": "Парковка П2", "lat": 55.9, "lon": 37.4},
        chat_url="https://t.me/+abc",
    )

    response = await api_client.post("/events", json=payload, headers=auth_headers())

    assert_contract(response, "POST", "/events")
    body = response.json()
    assert body["destination"]["address"] == "Парковка П2"
    assert body["chat_url"] == "https://t.me/+abc"


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"title": "   "}, "title"),
        ({"title": "x" * 201}, "title"),
        ({"ends_on": "2026-11-11"}, "ends_on"),
        ({"destination": {"address": "A", "lat": 55.0}}, "destination"),
        ({"destination": {"address": "A", "lat": 91, "lon": 0}}, "destination.lat"),
        ({"destination": {"address": "   "}}, "destination.address"),
        ({"destination": {"address": "A", "lon": 181, "lat": 0}}, "destination.lon"),
        ({"destination": {"address": "A", "lon": 37, "lat": True}}, "destination.lat"),
        ({"meeting_point": {"address": "A"}}, "meeting_point"),
        ({"pickup_point": None}, "pickup_point"),
        ({"surprise": 1}, "surprise"),
        ({"chat_url": "ftp://example.com/x"}, "chat_url"),
        ({"chat_url": "https://t.me/" + "a" * 200}, "chat_url"),
        ({"meeting_instruction": "x" * 2001}, "meeting_instruction"),
    ],
)
async def test_create_event_validation(
    api_client: AsyncClient, user: User, overrides: dict[str, Any], field: str
) -> None:
    response = await api_client.post(
        "/events", json=event_payload(**overrides), headers=auth_headers()
    )

    assert response.status_code == 422
    assert_contract(response, "POST", "/events")
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert field in error_fields(response)


@pytest.mark.parametrize("chat_url", VALID_CHAT_URLS)
async def test_create_event_accepts_telegram_chat_url(
    api_client: AsyncClient, user: User, chat_url: str
) -> None:
    response = await api_client.post(
        "/events", json=event_payload(chat_url=chat_url), headers=auth_headers()
    )

    assert response.status_code == 201
    assert_contract(response, "POST", "/events")
    assert response.json()["chat_url"] == chat_url


@pytest.mark.parametrize("chat_url", INVALID_CHAT_URLS)
async def test_create_event_rejects_non_telegram_chat_url(
    api_client: AsyncClient, user: User, chat_url: str
) -> None:
    response = await api_client.post(
        "/events", json=event_payload(chat_url=chat_url), headers=auth_headers()
    )

    assert response.status_code == 422
    assert_contract(response, "POST", "/events")
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert error_fields(response)["chat_url"] == CHAT_URL_MESSAGE


async def test_create_event_dates_message(api_client: AsyncClient, user: User) -> None:
    response = await api_client.post(
        "/events", json=event_payload(ends_on="2026-11-11"), headers=auth_headers()
    )

    assert error_fields(response)["ends_on"] == "Дата окончания раньше даты начала"


async def test_create_event_retries_invite_code_on_collision(
    api_client: AsyncClient,
    db_session: AsyncSession,
    user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await make_event(db_session, admin_id=user.id, invite_code="AAAAAA")
    codes: Iterator[str] = iter(["AAAAAA", "AAAAAA", "BBBBBB"])
    monkeypatch.setattr(events_service, "generate_invite_code", lambda: next(codes))

    response = await api_client.post("/events", json=event_payload(), headers=auth_headers())

    assert response.status_code == 201
    assert_contract(response, "POST", "/events")
    stored = (
        await db_session.execute(select(Event).where(Event.id == uuid.UUID(response.json()["id"])))
    ).scalar_one()
    assert stored.invite_code == "BBBBBB"


async def test_create_event_gives_up_after_ten_collisions(
    api_client: AsyncClient,
    db_session: AsyncSession,
    user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await make_event(db_session, admin_id=user.id, invite_code="AAAAAA")
    monkeypatch.setattr(events_service, "generate_invite_code", lambda: "AAAAAA")

    response = await api_client.post("/events", json=event_payload(), headers=auth_headers())

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"


def test_generate_invite_code_format() -> None:
    for _ in range(200):
        assert INVITE_CODE_RE.match(events_service.generate_invite_code())
