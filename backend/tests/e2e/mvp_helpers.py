"""Данные, фейки и хелперы сквозного MVP-сценария."""

from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient

from app.models import (
    TransportMode,
    TripStatus,
)
from app.providers import ProviderTripRef, TripInfo, TripQuery
from tests.e2e.helpers import ADMIN, airport_id, call

FLIGHT_NUMBER = "SU 1234"
ON_DATE = "2026-11-12"
TRACKING_ID = "yandex-e2e-id"
NEW_INSTRUCTION = "Встречаемся у выхода 2, затем к стоянке такси"

# Один номер — три рейса поставщика: пара соседних и поздний. Время — UTC: 07:00 UTC —
# это 10:00 по Москве, 10:10 UTC — поздний вылет пары, 13:00 UTC — прибытие позднего.
DEPART_F1 = datetime(2026, 11, 12, 7, 0, tzinfo=UTC)
ARRIVE_F1 = datetime(2026, 11, 12, 10, 0, tzinfo=UTC)
DEPART_F2 = datetime(2026, 11, 12, 7, 20, tzinfo=UTC)
ARRIVE_F2 = datetime(2026, 11, 12, 10, 10, tzinfo=UTC)
DEPART_LATE = datetime(2026, 11, 12, 7, 40, tzinfo=UTC)
ARRIVE_LATE = datetime(2026, 11, 12, 13, 0, tzinfo=UTC)
DELAYED_F2 = datetime(2026, 11, 12, 10, 40, tzinfo=UTC)
# «Сейчас» для опроса: за 25 часов до вылета — интервал опроса час; тест сдвигает
# `updated_at` рейсов на два часа назад, чтобы все рейсы поставщика стали дью.
POLL_NOW = datetime(2026, 11, 11, 6, 0, tzinfo=UTC)
POLL_UPDATED_AT = POLL_NOW - timedelta(hours=2)

F1 = TripInfo(
    provider_ref="f1",
    mode=TransportMode.FLIGHT,
    number="SU1234",
    departure_code="LED",
    arrival_code="SVO",
    scheduled_departure=DEPART_F1,
    scheduled_arrival=ARRIVE_F1,
    estimated_arrival=None,
    status=TripStatus.SCHEDULED,
)
F2 = TripInfo(
    provider_ref="f2",
    mode=TransportMode.FLIGHT,
    number="SU1234",
    departure_code="LED",
    arrival_code="SVO",
    scheduled_departure=DEPART_F2,
    scheduled_arrival=ARRIVE_F2,
    estimated_arrival=None,
    status=TripStatus.SCHEDULED,
)
FLATE = TripInfo(
    provider_ref="f-late",
    mode=TransportMode.FLIGHT,
    number="SU1234",
    departure_code="LED",
    arrival_code="SVO",
    scheduled_departure=DEPART_LATE,
    scheduled_arrival=ARRIVE_LATE,
    estimated_arrival=None,
    status=TripStatus.SCHEDULED,
)


def flight(provider_ref: str, *, estimated_at: datetime) -> TripInfo:
    """Свежая версия рейса f2: расписание то же, расчётное прибытие задержано."""
    return TripInfo(
        provider_ref=provider_ref,
        mode=TransportMode.FLIGHT,
        number="SU1234",
        departure_code="LED",
        arrival_code="SVO",
        scheduled_departure=DEPART_F2,
        scheduled_arrival=ARRIVE_F2,
        estimated_arrival=estimated_at,
        status=TripStatus.SCHEDULED,
    )


class FakeProvider:
    """Фейковый поставщик: `search` отдаёт заготовленное расписание по маршруту и номеру,
    `refresh` — «свежую» версию по ссылке. `fresh` — мутируемый словарь: тест подменяет
    в нём рейс, чтобы имитировать задержку между сохранением и опросом; по ссылкам без
    подмены отдаётся исходная версия без изменений.
    """

    def __init__(self, flights: list[TripInfo]) -> None:
        self.flights = flights
        self.fresh: dict[str, TripInfo] = {item.provider_ref: item for item in flights}

    async def search(self, query: TripQuery) -> list[TripInfo]:
        return [
            item
            for item in self.flights
            if item.mode is query.mode and (query.number is None or item.number == query.number)
        ]

    async def refresh(self, ref: ProviderTripRef) -> TripInfo | None:
        return self.fresh.get(ref.provider_ref)


class RecordingBot:
    """Фейк бота: запоминает адресата, текст и адрес кнопки каждого сообщения."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, str, str]] = []

    async def send_message(self, chat_id: int, text: str, *, reply_markup: Any = None) -> object:
        url = reply_markup.inline_keyboard[0][0].url
        self.sent.append((chat_id, text, url))
        return object()


async def search_provider(
    client: AsyncClient, event_id: str, *, expect: int = 200
) -> list[dict[str, Any]]:
    """Поиск рейса у поставщика: только превью расписания, в группу ничего не пишется."""
    response = await call(
        client,
        "GET",
        "/events/{event_id}/trips/search",
        ADMIN,
        expect=expect,
        params={
            "mode": "flight",
            "departure_location_id": await airport_id(client, "LED"),
            "arrival_location_id": await airport_id(client, "SVO"),
            "date": ON_DATE,
            "number": FLIGHT_NUMBER,
        },
        event_id=event_id,
    )
    result: list[dict[str, Any]] = response.json()
    return result


async def save_provider(
    client: AsyncClient, event_id: str, preview: dict[str, Any]
) -> dict[str, Any]:
    """Сохраняет выбранный рейс из превью в группу; возвращает сохранённый `Trip`."""
    response = await call(
        client,
        "POST",
        "/events/{event_id}/trips/provider",
        ADMIN,
        expect=201,
        json={
            "mode": preview["mode"],
            "provider_ref": preview["provider_ref"],
            "number": preview["number"],
            "departure_location_id": preview["departure_location"]["id"],
            "arrival_location_id": preview["arrival_location"]["id"],
            "scheduled_departure": preview["scheduled_departure"],
            "scheduled_arrival": preview["scheduled_arrival"],
        },
        event_id=event_id,
    )
    result: dict[str, Any] = response.json()
    return result


async def board(client: AsyncClient, event_id: str) -> dict[str, Any]:
    response = await call(
        client, "GET", "/events/{event_id}/admin/board", ADMIN, expect=200, event_id=event_id
    )
    data: dict[str, Any] = response.json()
    return data
