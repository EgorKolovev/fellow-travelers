"""Общие хелперы e2e-сценариев: люди, вызовы API и подготовка групп."""

import uuid
from dataclasses import dataclass
from typing import Any

from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.users import TelegramProfile, save_phone
from tests.api.conftest import auth_headers
from tests.helpers.contract import assert_contract
from tests.helpers.invariants import assert_invariants

INSTRUCTION = "Встречаемся у стойки информации в терминале D, затем идём к парковке P1"
MEETING = {"address": "Терминал D, выход 3", "lat": 55.97, "lon": 37.41}
PICKUP = {"address": "Парковка P1", "lat": 55.971, "lon": 37.412}
DESTINATION = {"address": "Отель «Космос»", "lat": 55.82, "lon": 37.64}


@dataclass(frozen=True)
class Person:
    telegram_id: int
    name: str
    phone: str

    @property
    def headers(self) -> dict[str, str]:
        return auth_headers(self.telegram_id, first_name=self.name, username=f"u{self.telegram_id}")

    @property
    def profile(self) -> TelegramProfile:
        return TelegramProfile(
            telegram_id=self.telegram_id, first_name=self.name, username=f"u{self.telegram_id}"
        )


ADMIN = Person(900, "Админ", "+79000000900")
ALICE = Person(901, "Алиса", "+79000000901")  # А
BORIS = Person(902, "Борис", "+79000000902")  # Б
VERA = Person(903, "Вера", "+79000000903")  # В
GLEB = Person(904, "Глеб", "+79000000904")  # Г
DIMA = Person(905, "Дима", "+79000000905")  # Д
ERIK = Person(906, "Эрик", "+79000000906")  # новичок после отъезда
IGOR = Person(907, "Игорь", "+79000000907")
STRANGER = Person(990, "Чужой", "+79000000990")


# ---------------------------------------------------------------- хелперы


async def call(
    client: AsyncClient,
    method: str,
    template: str,
    who: Person,
    *,
    expect: int,
    params: dict[str, Any] | None = None,
    json: Any = None,
    **path: Any,
) -> Response:
    """Вызов API от имени `who`: проверка статуса и контракта; `path` подставляется в шаблон."""
    response = await client.request(
        method, template.format(**path), params=params, json=json, headers=who.headers
    )
    assert response.status_code == expect, response.text
    assert_contract(response, method, template)
    return response


async def share_phone(session: AsyncSession, who: Person) -> None:
    """Бот получил контакт и сохранил телефон."""
    user = await save_phone(session, who.profile, who.phone)
    assert user.phone == who.phone


async def airport_id(client: AsyncClient, code: str) -> str:
    response = await call(client, "GET", "/locations", ADMIN, expect=200, params={"q": code})
    (found,) = [item for item in response.json() if item["code"] == code]
    return str(found["id"])


async def station_id(client: AsyncClient, code: str) -> str:
    response = await call(
        client,
        "GET",
        "/locations",
        ADMIN,
        expect=200,
        params={"q": code, "kind": "station"},
    )
    (found,) = [item for item in response.json() if item["code"] == code]
    return str(found["id"])


async def create_event(client: AsyncClient, title: str, **extra: Any) -> tuple[str, str]:
    """Админ создаёт группу и берёт приглашение; возвращает (event_id, код)."""
    payload = {
        "title": title,
        "starts_on": "2026-11-12",
        "ends_on": "2026-11-14",
        "meeting_point": MEETING,
        "destination": DESTINATION,
        "meeting_instruction": INSTRUCTION,
        **extra,
    }
    created = await call(client, "POST", "/events", ADMIN, expect=201, json=payload)
    assert created.json()["is_admin"] is True
    event_id = str(created.json()["id"])
    invite = await call(
        client, "GET", "/events/{event_id}/invite", ADMIN, expect=200, event_id=event_id
    )
    code = str(invite.json()["code"])
    assert invite.json()["link"].endswith(f"?start=join_{code}")
    return event_id, code


async def add_trip(
    client: AsyncClient, event_id: str, arrival_code: str, arrival_local: str, number: str
) -> str:
    """Админ добавляет рейс вручную; время без смещения — по таймзоне аэропорта."""
    payload = {
        "mode": "flight",
        "number": number,
        "departure_location_id": await airport_id(client, "LED"),
        "arrival_location_id": await airport_id(client, arrival_code),
        "scheduled_departure": "2026-11-12T07:00:00",
        "scheduled_arrival": arrival_local,
    }
    response = await call(
        client,
        "POST",
        "/events/{event_id}/trips",
        ADMIN,
        expect=201,
        json=payload,
        event_id=event_id,
    )
    return str(response.json()["id"])


async def add_train(
    client: AsyncClient,
    event_id: str,
    number: str,
    *,
    departure_code: str = "MOW-LEN",
    arrival_code: str = "SPB-MOS",
    departure_at: str = "2026-11-12T07:00:00",
    arrival_at: str = "2026-11-12T10:00:00",
) -> dict[str, Any]:
    """Админ добавляет ручной поезд; время без смещения — по таймзоне вокзала."""
    payload = {
        "mode": "train",
        "number": number,
        "departure_location_id": await station_id(client, departure_code),
        "arrival_location_id": await station_id(client, arrival_code),
        "scheduled_departure": departure_at,
        "scheduled_arrival": arrival_at,
    }
    response = await call(
        client,
        "POST",
        "/events/{event_id}/trips",
        ADMIN,
        expect=201,
        json=payload,
        event_id=event_id,
    )
    data: dict[str, Any] = response.json()
    return data


async def join(client: AsyncClient, session: AsyncSession, who: Person, code: str) -> None:
    """Телефон боту, превью приглашения (код в нижнем регистре), вступление."""
    await share_phone(session, who)
    preview = await call(client, "GET", "/invites/{code}", who, expect=200, code=code.lower())
    assert preview.json()["join_open"] is True
    assert preview.json()["already_member"] is False
    joined = await call(client, "POST", "/invites/{code}/join", who, expect=201, code=code.lower())
    assert joined.json()["is_participant"] is True
    assert joined.json()["id"] == preview.json()["event_id"]


async def apply(
    client: AsyncClient,
    session: AsyncSession,
    event_id: str,
    who: Person,
    trip_id: str,
    *,
    wait: int = 15,
    companion: bool = False,
    baggage: int = 0,
    expect: int = 201,
) -> Response:
    payload = {
        "trip_id": trip_id,
        "with_companion": companion,
        "baggage_count": baggage,
        "max_wait_minutes": wait,
    }
    response = await call(
        client,
        "PUT",
        "/events/{event_id}/my-application",
        who,
        expect=expect,
        json=payload,
        event_id=event_id,
    )
    await assert_invariants(session, uuid.UUID(event_id))
    return response


async def my_application(client: AsyncClient, event_id: str, who: Person) -> dict[str, Any]:
    response = await call(
        client, "GET", "/events/{event_id}/my-application", who, expect=200, event_id=event_id
    )
    data: dict[str, Any] = response.json()
    return data


async def act(
    client: AsyncClient, session: AsyncSession, event_id: str, who: Person, action: str
) -> Response:
    response = await call(
        client,
        "POST",
        f"/events/{{event_id}}/my-application/{action}",
        who,
        expect=200,
        event_id=event_id,
    )
    await assert_invariants(session, uuid.UUID(event_id))
    return response


async def mark(
    client: AsyncClient, session: AsyncSession, event_id: str, who: Person, **marks: bool
) -> Response:
    response = await call(
        client,
        "PUT",
        "/events/{event_id}/my-application/marks",
        who,
        expect=200,
        json=marks,
        event_id=event_id,
    )
    await assert_invariants(session, uuid.UUID(event_id))
    return response


async def my_trip(client: AsyncClient, event_id: str, who: Person) -> dict[str, Any]:
    response = await call(
        client, "GET", "/events/{event_id}/my-trip", who, expect=200, event_id=event_id
    )
    data: dict[str, Any] = response.json()
    return data


async def admin_participants(client: AsyncClient, event_id: str) -> dict[str, Any]:
    response = await call(
        client, "GET", "/events/{event_id}/admin/participants", ADMIN, expect=200, event_id=event_id
    )
    data: dict[str, Any] = response.json()
    return data


async def admin_transfers(client: AsyncClient, event_id: str) -> list[dict[str, Any]]:
    response = await call(
        client, "GET", "/events/{event_id}/admin/transfers", ADMIN, expect=200, event_id=event_id
    )
    data: list[dict[str, Any]] = response.json()
    return data


def member_names(transfer: dict[str, Any]) -> list[str]:
    return sorted(m["contact"]["first_name"] for m in transfer["members"])


def by_name(participants: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["contact"]["first_name"]: p for p in participants["participants"]}
