"""Разбор ответа поиска Яндекс.Расписаний."""

from datetime import UTC, datetime
from typing import Any

import pytest

from app.models import TransportMode
from app.providers import TripInfo
from app.providers.yandex import (
    parse_search_response,
)
from tests.providers.yandex.helpers import (
    changed,
    changed_thread,
    expected_plane,
    expected_train,
    interval_segment,
    plane_segment,
    search_payload,
    train_segment,
    without,
    without_thread,
)


def test_parse_flight_normalizes_number_and_converts_to_utc() -> None:
    trips = parse_search_response(search_payload(), TransportMode.FLIGHT)

    assert trips == [expected_plane()]


def test_parse_train_normalizes_cyrillic_and_converts_to_utc() -> None:
    trips = parse_search_response(search_payload(), TransportMode.TRAIN)

    assert trips == [expected_train()]


def test_parse_ignores_interval_segments() -> None:
    payload = {"interval_segments": [interval_segment()], "segments": []}

    assert parse_search_response(payload, TransportMode.FLIGHT) == []


def test_parse_skips_other_transport_type() -> None:
    payload = {"segments": [plane_segment(), train_segment()]}

    assert parse_search_response(payload, TransportMode.FLIGHT) == [expected_plane()]
    assert parse_search_response(payload, TransportMode.TRAIN) == [expected_train()]


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(without(plane_segment(), "thread"), id="no-thread"),
        pytest.param(changed(plane_segment(), thread="oops"), id="thread-not-mapping"),
        pytest.param(changed_thread(plane_segment(), transport_type="train"), id="wrong-type"),
        pytest.param(without_thread(plane_segment(), "uid"), id="no-uid"),
        pytest.param(changed_thread(plane_segment(), uid=""), id="empty-uid"),
        pytest.param(changed_thread(plane_segment(), uid=None), id="null-uid"),
        pytest.param(changed_thread(plane_segment(), number=""), id="empty-number"),
        pytest.param(changed_thread(plane_segment(), number=None), id="null-number"),
        pytest.param(without(plane_segment(), "from"), id="no-from"),
        pytest.param(
            changed(plane_segment(), **{"from": {"title": "SVO"}}), id="from-without-code"
        ),
        pytest.param(changed(plane_segment(), **{"from": {"code": ""}}), id="empty-from-code"),
        pytest.param(without(plane_segment(), "to"), id="no-to"),
        pytest.param(changed(plane_segment(), **{"to": {"code": ""}}), id="empty-to-code"),
        pytest.param(without(plane_segment(), "departure"), id="no-departure"),
        pytest.param(changed(plane_segment(), departure=""), id="empty-departure"),
        pytest.param(changed(plane_segment(), departure="soon"), id="bad-departure"),
        pytest.param(without(plane_segment(), "arrival"), id="no-arrival"),
        pytest.param(changed(plane_segment(), arrival=""), id="empty-arrival"),
        pytest.param(changed(plane_segment(), arrival="later"), id="bad-arrival"),
    ],
)
def test_parse_skips_segment_without_required_field(broken: dict[str, Any]) -> None:
    assert parse_search_response({"segments": [broken]}, TransportMode.FLIGHT) == []


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param([], id="list"),
        pytest.param("oops", id="string"),
        pytest.param({}, id="no-segments"),
        pytest.param({"segments": None}, id="null-segments"),
        pytest.param({"segments": {}}, id="segments-not-list"),
        pytest.param({"segments": ["oops"]}, id="segment-not-mapping"),
    ],
)
def test_parse_tolerates_missing_or_broken_segments(payload: Any) -> None:
    assert parse_search_response(payload, TransportMode.FLIGHT) == []


def test_parse_naive_time_is_treated_as_utc() -> None:
    segment = changed(
        plane_segment(),
        departure="2026-11-12T08:00:00",
        arrival="2026-11-12T09:30:00",
    )

    trips = parse_search_response({"segments": [segment]}, TransportMode.FLIGHT)

    assert trips[0].scheduled_departure == datetime(2026, 11, 12, 8, 0, tzinfo=UTC)
    assert trips[0].scheduled_arrival == datetime(2026, 11, 12, 9, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("mode", "number", "expected"),
    [
        pytest.param(TransportMode.FLIGHT, None, [expected_plane()], id="flight-all"),
        pytest.param(TransportMode.FLIGHT, "su 1827", [expected_plane()], id="flight-number"),
        pytest.param(TransportMode.FLIGHT, "SU1827", [expected_plane()], id="flight-exact"),
        pytest.param(TransportMode.FLIGHT, "SU9999", [], id="flight-absent"),
        pytest.param(TransportMode.TRAIN, None, [expected_train()], id="train-all"),
        pytest.param(TransportMode.TRAIN, "038a", [expected_train()], id="train-number"),
        pytest.param(TransportMode.TRAIN, "038А", [expected_train()], id="train-exact"),
        pytest.param(TransportMode.TRAIN, "SU1827", [], id="train-absent"),
    ],
)
def test_parse_filters_by_number(
    mode: TransportMode, number: str | None, expected: list[TripInfo]
) -> None:
    assert parse_search_response(search_payload(), mode, number) == expected
