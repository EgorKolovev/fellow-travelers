"""Общие константы и хелперы тестов."""

import copy
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any

import aiohttp
import pytest

from app.models import TransportMode, TripStatus
from app.providers import ProviderTripRef, TripInfo, TripQuery

ON_DATE = date(2026, 11, 12)
BASE_URL = "https://rasp.test/v3.0"
API_KEY = "test-api-key"
DEPARTURE = datetime(2026, 11, 12, 5, 0, tzinfo=UTC)


def station(code: str) -> dict[str, Any]:
    """Станция в формате ответа Яндекса."""
    return {"code": code, "type": "station", "title": code}


def thread(uid: str, number: str, transport_type: str) -> dict[str, Any]:
    """Нитка рейса в формате ответа Яндекса."""
    return {"uid": uid, "number": number, "transport_type": transport_type, "title": ""}


def plane_segment() -> dict[str, Any]:
    """Самолёт SVO -> LED: вылет 08:00+03:00 (05:00 UTC), номер с пробелом."""
    return {
        "from": station("SVO"),
        "to": station("LED"),
        "thread": thread("SU-1827A_c26_agent", "SU 1827", "plane"),
        "departure": "2026-11-12T08:00:00+03:00",
        "arrival": "2026-11-12T09:30:00+03:00",
    }


def train_segment() -> dict[str, Any]:
    """Поезд s2000001 -> s9602494: вылет 18:40+07:00 (11:40 UTC), кириллическая буква."""
    return {
        "from": station("s2000001"),
        "to": station("s9602494"),
        "thread": thread("038AA_tis", "038А", "train"),
        "departure": "2026-11-12T18:40:00+07:00",
        "arrival": "2026-11-14T06:15:00+03:00",
    }


def interval_segment() -> dict[str, Any]:
    """Интервальный рейс: все поля на месте, но в выдачу попадать не должен."""
    return {
        "from": station("SVO"),
        "to": station("LED"),
        "thread": thread("INTERVAL_1", "SU 9999", "plane"),
        "departure": "2026-11-12T10:00:00+03:00",
        "arrival": "2026-11-12T11:00:00+03:00",
    }


def search_payload() -> dict[str, Any]:
    """Ответ поиска: самолёт, поезд и интервальный рейс."""
    return {
        "pagination": {"total": 2, "limit": 100, "offset": 0},
        "interval_segments": [interval_segment()],
        "segments": [plane_segment(), train_segment()],
    }


def changed(segment: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """Копия сегмента с заменёнными полями."""
    result = copy.deepcopy(segment)
    result.update(changes)
    return result


def changed_thread(segment: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """Копия сегмента с заменёнными полями нитки."""
    result = copy.deepcopy(segment)
    result["thread"].update(changes)
    return result


def without(segment: dict[str, Any], key: str) -> dict[str, Any]:
    """Копия сегмента без одного поля."""
    result = copy.deepcopy(segment)
    del result[key]
    return result


def without_thread(segment: dict[str, Any], key: str) -> dict[str, Any]:
    """Копия сегмента без одного поля нитки."""
    result = copy.deepcopy(segment)
    del result["thread"][key]
    return result


def expected_plane() -> TripInfo:
    """Самолёт из `plane_segment` после разбора."""
    return TripInfo(
        provider_ref="SU-1827A_c26_agent",
        mode=TransportMode.FLIGHT,
        number="SU1827",
        departure_code="SVO",
        arrival_code="LED",
        scheduled_departure=datetime(2026, 11, 12, 5, 0, tzinfo=UTC),
        scheduled_arrival=datetime(2026, 11, 12, 6, 30, tzinfo=UTC),
        estimated_arrival=None,
        status=TripStatus.SCHEDULED,
    )


def expected_train() -> TripInfo:
    """Поезд из `train_segment` после разбора."""
    return TripInfo(
        provider_ref="038AA_tis",
        mode=TransportMode.TRAIN,
        number="038А",
        departure_code="s2000001",
        arrival_code="s9602494",
        scheduled_departure=datetime(2026, 11, 12, 11, 40, tzinfo=UTC),
        scheduled_arrival=datetime(2026, 11, 14, 3, 15, tzinfo=UTC),
        estimated_arrival=None,
        status=TripStatus.SCHEDULED,
    )


def flight_query() -> TripQuery:
    """Запрос самолёта SVO -> LED на тестовую дату."""
    return TripQuery(
        mode=TransportMode.FLIGHT,
        departure_code="SVO",
        arrival_code="LED",
        on_date=ON_DATE,
    )


class FakeResponse:
    """Ответ aiohttp: статус, payload или ошибка разбора JSON."""

    def __init__(
        self,
        *,
        status: int = 200,
        payload: Any = None,
        json_error: Exception | None = None,
    ) -> None:
        self.status = status
        self._payload = payload
        self._json_error = json_error

    async def json(self) -> Any:
        if self._json_error is not None:
            raise self._json_error
        return self._payload

    async def __aenter__(self) -> "FakeResponse":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class FakeSession:
    """Сессия aiohttp: хранит аргументы конструктора и запросы, сеть не трогает."""

    def __init__(self, response: FakeResponse | None, request_error: Exception | None) -> None:
        self.response = response
        self.request_error = request_error
        self.kwargs: dict[str, Any] = {}
        self.requests: list[tuple[str, Mapping[str, str]]] = []

    async def __aenter__(self) -> "FakeSession":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def get(self, url: str, *, params: Mapping[str, str]) -> FakeResponse:
        if self.request_error is not None:
            raise self.request_error
        assert self.response is not None
        self.requests.append((url, params))
        return self.response


def install_aiohttp(
    monkeypatch: pytest.MonkeyPatch,
    *,
    response: FakeResponse | None = None,
    request_error: Exception | None = None,
) -> FakeSession:
    """Подменяет `aiohttp.ClientSession` на `FakeSession` без реальной сети."""
    session = FakeSession(response, request_error)

    def fake_client_session(**kwargs: Any) -> FakeSession:
        session.kwargs = kwargs
        return session

    monkeypatch.setattr(aiohttp, "ClientSession", fake_client_session)
    return session


def make_trip(
    *,
    provider_ref: str = "uid-1",
    number: str = "SU1827",
    mode: TransportMode = TransportMode.FLIGHT,
    scheduled_departure: datetime = DEPARTURE,
) -> TripInfo:
    """Рейс поставщика для проверки сопоставления."""
    return TripInfo(
        provider_ref=provider_ref,
        mode=mode,
        number=number,
        departure_code="SVO",
        arrival_code="LED",
        scheduled_departure=scheduled_departure,
        scheduled_arrival=scheduled_departure + timedelta(hours=1, minutes=30),
        estimated_arrival=None,
        status=TripStatus.SCHEDULED,
    )


def make_ref(
    *,
    provider_ref: str = "uid-1",
    number: str = "SU1827",
    mode: TransportMode = TransportMode.FLIGHT,
    scheduled_departure: datetime | None = None,
) -> ProviderTripRef:
    """Ссылка на сохранённый рейс для проверки сопоставления."""
    return ProviderTripRef(
        provider_ref=provider_ref,
        mode=mode,
        number=number,
        departure_code="SVO",
        arrival_code="LED",
        on_date=ON_DATE,
        scheduled_departure=scheduled_departure,
    )
