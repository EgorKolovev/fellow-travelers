"""Блокировка группы и вызов fill_event в сценариях заявки."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    User,
)
from app.observability.metrics import MatchTrigger
from app.services import applications as applications_service
from app.services import matching as matching_service
from tests.api.applications.helpers import (
    _me,
    act,
    apply,
    body,
    trip_at,
)
from tests.api.conftest import auth_headers
from tests.factories import (
    make_application,
)

# ---------------------------------------------------------------- блокировка


@pytest.mark.parametrize(
    ("call"),
    [
        lambda c, e, t: c.put(f"/events/{e}/my-application", json=body(t), headers=auth_headers()),
        lambda c, e, t: c.post(f"/events/{e}/my-application/go-solo", headers=auth_headers()),
        lambda c, e, t: c.post(f"/events/{e}/my-application/resume-search", headers=auth_headers()),
        lambda c, e, t: c.post(f"/events/{e}/my-application/cancel", headers=auth_headers()),
        lambda c, e, t: c.put(
            f"/events/{e}/my-application/marks", json={"departed": False}, headers=auth_headers()
        ),
    ],
    ids=["put", "go-solo", "resume-search", "cancel", "marks"],
)
async def test_scenarios_take_event_lock_before_reading_application(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    monkeypatch: pytest.MonkeyPatch,
    call: Callable[[AsyncClient, uuid.UUID, uuid.UUID], Any],
) -> None:
    trip_id = await trip_at(db_session, event)
    await make_application(
        db_session, event_id=event.id, user_id=(await _me(db_session)).id, trip_id=trip_id
    )
    calls: list[str] = []
    original_lock = matching_service.lock_event
    original_find = applications_service.find_application

    async def spy_lock(session: AsyncSession, event_id: uuid.UUID) -> None:
        calls.append("lock")
        assert event_id == event.id
        await original_lock(session, event_id)

    async def spy_find(*args: Any, **kwargs: Any) -> Any:
        calls.append("find")
        return await original_find(*args, **kwargs)

    monkeypatch.setattr(applications_service, "lock_event", spy_lock)
    monkeypatch.setattr(applications_service, "find_application", spy_find)

    response = await call(api_client, event.id, trip_id)

    assert response.status_code in (200, 201)
    assert calls[0] == "lock"
    assert "find" in calls


@pytest.fixture
def fill_calls(monkeypatch: pytest.MonkeyPatch) -> list[uuid.UUID]:
    """Сколько раз сценарии заявки вызвали `fill_event` (и для какой группы)."""
    calls: list[uuid.UUID] = []
    original = matching_service.fill_event

    async def spy(
        session: AsyncSession, event_id: uuid.UUID, *, trigger: MatchTrigger
    ) -> matching_service.FillResult:
        assert trigger == MatchTrigger.LEAVE  # go-solo и cancel заполняют освободившееся место
        calls.append(event_id)
        return await original(session, event_id, trigger=trigger)

    monkeypatch.setattr(applications_service, "fill_event", spy)
    return calls


@pytest.mark.parametrize("action", ["go-solo", "cancel"])
async def test_leaving_transfer_calls_fill_event_once(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
    fill_calls: list[uuid.UUID],
    action: str,
) -> None:
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101)

    await act(api_client, db_session, event, action)

    assert fill_calls == [event.id]


async def test_put_and_resume_search_do_not_call_fill_event(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    p2: User,
    fill_calls: list[uuid.UUID],
) -> None:
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101)
    await act(api_client, db_session, event, "go-solo", 101)  # выходит из трансфера: один вызов
    fill_calls.clear()

    await apply(api_client, db_session, event, 101, minutes=1, seek_companions=False)
    resumed = await act(api_client, db_session, event, "resume-search", 101)

    assert resumed.json()["status"] == "assigned"  # подбор сработал, но fill_event не вызывался
    assert fill_calls == []
