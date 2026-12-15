"""Общие константы и хелперы тестов."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application,
    Event,
    Transfer,
    TransferStatus,
    User,
)
from tests.api.conftest import USER_TELEGRAM_ID, auth_headers
from tests.factories import (
    get_location,
    make_membership,
    make_trip,
    make_user,
)
from tests.helpers.contract import assert_contract

MISSING_ID = "6f1b7a52-3c9e-4f5a-9d44-1a2b3c4d5e6f"
APP_PATH = "/events/{event_id}/my-application"
BASE_ARRIVAL = datetime(2026, 11, 12, 5, 5, tzinfo=UTC)

# user (42) — основной участник, вспомогательные участники — 100+
ACTIONS = ("go-solo", "resume-search", "cancel")


# ---------------------------------------------------------------- хелперы


async def trip_at(
    session: AsyncSession, event: Event, minutes: int = 0, arrival: str | None = None
) -> uuid.UUID:
    kw: dict[str, Any] = {"scheduled_arrival": BASE_ARRIVAL + timedelta(minutes=minutes)}
    if arrival is not None:
        kw["arrival_location_id"] = (await get_location(session, arrival)).id
    return (await make_trip(session, event_id=event.id, **kw)).id


async def join(session: AsyncSession, event: Event, telegram_id: int, **kw: Any) -> User:
    kw.setdefault("phone", f"+7999{telegram_id:07d}")
    person = await make_user(session, telegram_id=telegram_id, **kw)
    await make_membership(session, event_id=event.id, user_id=person.id)
    return person


def body(trip_id: uuid.UUID, **over: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "trip_id": str(trip_id),
        "with_companion": False,
        "baggage_count": 0,
        "max_wait_minutes": 15,
    }
    payload.update(over)
    return payload


async def assert_integrity(session: AsyncSession, event_id: uuid.UUID) -> None:
    """assigned только с трансфером; в трансфере ≥ 2 заявок, ≤ 3 пассажиров и ≤ 2 багажа."""
    rows = (
        await session.execute(
            select(
                Application.status,
                Application.transfer_id,
                Application.with_companion,
                Application.baggage_count,
            ).where(Application.event_id == event_id)
        )
    ).all()
    by_transfer: dict[uuid.UUID, list[tuple[int, int]]] = {}
    for status, transfer_id, companion, baggage in rows:
        assert (status == "assigned") == (transfer_id is not None)
        if transfer_id is not None:
            by_transfer.setdefault(transfer_id, []).append((2 if companion else 1, baggage))
    transfer_ids = set(
        (await session.scalars(select(Transfer.id).where(Transfer.event_id == event_id))).all()
    )
    assert transfer_ids == set(by_transfer), "трансфер без заявок или заявка в чужом трансфере"
    for members in by_transfer.values():
        assert len(members) >= 2
        assert sum(p for p, _ in members) <= 3
        assert sum(b for _, b in members) <= 2


async def put_app(
    client: AsyncClient,
    session: AsyncSession,
    event: Event,
    payload: dict[str, Any],
    telegram_id: int = USER_TELEGRAM_ID,
) -> Response:
    response = await client.put(
        f"/events/{event.id}/my-application", json=payload, headers=auth_headers(telegram_id)
    )
    assert_contract(response, "PUT", APP_PATH)
    await assert_integrity(session, event.id)
    return response


async def get_app(
    client: AsyncClient, event: Event, telegram_id: int = USER_TELEGRAM_ID
) -> Response:
    response = await client.get(
        f"/events/{event.id}/my-application", headers=auth_headers(telegram_id)
    )
    assert_contract(response, "GET", APP_PATH)
    return response


async def act(
    client: AsyncClient,
    session: AsyncSession,
    event: Event,
    action: str,
    telegram_id: int = USER_TELEGRAM_ID,
) -> Response:
    response = await client.post(
        f"/events/{event.id}/my-application/{action}", headers=auth_headers(telegram_id)
    )
    assert_contract(response, "POST", f"{APP_PATH}/{action}")
    await assert_integrity(session, event.id)
    return response


async def marks(
    client: AsyncClient,
    session: AsyncSession,
    event: Event,
    payload: dict[str, Any],
    telegram_id: int = USER_TELEGRAM_ID,
) -> Response:
    response = await client.put(
        f"/events/{event.id}/my-application/marks", json=payload, headers=auth_headers(telegram_id)
    )
    assert_contract(response, "PUT", f"{APP_PATH}/marks")
    await assert_integrity(session, event.id)
    return response


async def apply(
    client: AsyncClient,
    session: AsyncSession,
    event: Event,
    telegram_id: int,
    minutes: int = 0,
    **over: Any,
) -> Response:
    """Заявка участника на новый рейс прилёта через `minutes` после базового."""
    trip_id = await trip_at(session, event, minutes, over.pop("arrival", None))
    return await put_app(client, session, event, body(trip_id, **over), telegram_id)


async def transfer_count(session: AsyncSession, event: Event) -> int:
    result = await session.scalar(
        select(func.count()).select_from(Transfer).where(Transfer.event_id == event.id)
    )
    assert result is not None
    return result


async def transfer_status(session: AsyncSession, transfer_id: uuid.UUID) -> TransferStatus:
    result = await session.scalar(
        select(Transfer.status)
        .where(Transfer.id == transfer_id)
        .execution_options(populate_existing=True)
    )
    assert result is not None
    return result


def error_code(response: Response) -> str:
    code: str = response.json()["error"]["code"]
    return code


async def members_of(session: AsyncSession, transfer_id: str) -> int:
    result = await session.scalar(
        select(func.count())
        .select_from(Application)
        .where(Application.transfer_id == uuid.UUID(transfer_id))
    )
    assert result is not None
    return result


async def _me(session: AsyncSession) -> User:
    return (
        await session.execute(select(User).where(User.telegram_id == USER_TELEGRAM_ID))
    ).scalar_one()
