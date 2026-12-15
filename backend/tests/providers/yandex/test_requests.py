"""HTTP-клиент Яндекса: параметры, refresh и ошибки поиска."""

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import aiohttp
import pytest

from app.models import TransportMode
from app.providers import ProviderTripRef, ProviderUnavailableError, TripQuery
from app.providers.yandex import (
    YandexRaspProvider,
    search_params,
)
from tests.providers.yandex.helpers import (
    API_KEY,
    BASE_URL,
    DEPARTURE,
    ON_DATE,
    FakeResponse,
    expected_plane,
    flight_query,
    install_aiohttp,
    search_payload,
)


def test_search_params_flight_uses_iata_and_plane() -> None:
    query = TripQuery(
        mode=TransportMode.FLIGHT,
        departure_code="SVO",
        arrival_code="LED",
        on_date=ON_DATE,
        number="SU 1827",
    )

    assert search_params(query) == {
        "format": "json",
        "lang": "ru_RU",
        "from": "SVO",
        "to": "LED",
        "date": "2026-11-12",
        "transport_types": "plane",
        "limit": "100",
        "show_systems": "yandex",
        "system": "iata",
    }


def test_search_params_train_uses_yandex_and_train() -> None:
    query = TripQuery(
        mode=TransportMode.TRAIN,
        departure_code="s2000001",
        arrival_code="s9602494",
        on_date=ON_DATE,
    )

    assert search_params(query) == {
        "format": "json",
        "lang": "ru_RU",
        "from": "s2000001",
        "to": "s9602494",
        "date": "2026-11-12",
        "transport_types": "train",
        "limit": "100",
        "show_systems": "yandex",
        "system": "yandex",
    }


async def test_refresh_searches_route_and_matches_by_uid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = YandexRaspProvider(BASE_URL, API_KEY)
    calls: list[dict[str, str]] = []

    async def fake_get(params: Mapping[str, str]) -> Any:
        calls.append(dict(params))
        return search_payload()

    monkeypatch.setattr(provider, "_get", fake_get)
    ref = ProviderTripRef(
        provider_ref="SU-1827A_c26_agent",
        mode=TransportMode.FLIGHT,
        number="SU1827",
        departure_code="SVO",
        arrival_code="LED",
        on_date=ON_DATE,
        scheduled_departure=DEPARTURE - timedelta(hours=1),
    )

    assert await provider.refresh(ref) == expected_plane()
    assert calls == [
        search_params(
            TripQuery(
                mode=TransportMode.FLIGHT,
                departure_code="SVO",
                arrival_code="LED",
                on_date=ON_DATE,
                number="SU1827",
            )
        )
    ]


async def test_refresh_returns_none_when_number_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = YandexRaspProvider(BASE_URL, API_KEY)

    async def fake_get(params: Mapping[str, str]) -> Any:
        return search_payload()

    monkeypatch.setattr(provider, "_get", fake_get)
    ref = ProviderTripRef(
        provider_ref="SU-9999A_c26_agent",
        mode=TransportMode.FLIGHT,
        number="SU9999",
        departure_code="SVO",
        arrival_code="LED",
        on_date=ON_DATE,
    )

    assert await provider.refresh(ref) is None


async def test_search_sends_key_in_authorization_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = install_aiohttp(monkeypatch, response=FakeResponse(payload=search_payload()))
    provider = YandexRaspProvider(BASE_URL, API_KEY)
    query = flight_query()

    assert await provider.search(query) == [expected_plane()]
    assert session.kwargs["headers"] == {"Authorization": API_KEY}
    assert session.requests == [(f"{BASE_URL}/search/", search_params(query))]


@pytest.mark.parametrize(
    ("response", "request_error"),
    [
        pytest.param(FakeResponse(status=500), None, id="http-500"),
        pytest.param(None, aiohttp.ClientError("boom"), id="client-error"),
        pytest.param(None, TimeoutError("slow"), id="timeout"),
        pytest.param(FakeResponse(json_error=ValueError("bad json")), None, id="invalid-json"),
    ],
)
async def test_search_maps_transport_failures_to_provider_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    response: FakeResponse | None,
    request_error: Exception | None,
) -> None:
    install_aiohttp(monkeypatch, response=response, request_error=request_error)
    provider = YandexRaspProvider(BASE_URL, API_KEY)

    with pytest.raises(ProviderUnavailableError):
        await provider.search(flight_query())


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"error": {"text": "provider-secret"}}, id="error-key"),
        pytest.param(["unexpected"], id="not-mapping"),
    ],
)
async def test_search_rejects_invalid_payload_without_leaking_text(
    monkeypatch: pytest.MonkeyPatch, payload: Any
) -> None:
    install_aiohttp(monkeypatch, response=FakeResponse(payload=payload))
    provider = YandexRaspProvider(BASE_URL, API_KEY)

    with pytest.raises(ProviderUnavailableError) as exc_info:
        await provider.search(flight_query())

    assert "provider-secret" not in str(exc_info.value)
