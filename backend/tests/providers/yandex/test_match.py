"""Сопоставление рейса поставщика с сохранённым рейсом."""

from datetime import timedelta

from app.providers.yandex import (
    match_trip,
)
from tests.providers.yandex.helpers import (
    DEPARTURE,
    make_ref,
    make_trip,
)


def test_match_by_uid_ignores_changed_time() -> None:
    trip = make_trip(scheduled_departure=DEPARTURE + timedelta(hours=3))
    ref = make_ref(scheduled_departure=DEPARTURE)

    assert match_trip([trip], ref) is trip


def test_match_by_number_and_exact_time_when_uid_changed() -> None:
    first = make_trip(provider_ref="old", scheduled_departure=DEPARTURE)
    second = make_trip(provider_ref="new", scheduled_departure=DEPARTURE + timedelta(hours=2))
    ref = make_ref(provider_ref="gone", scheduled_departure=second.scheduled_departure)

    assert match_trip([first, second], ref) is second


def test_match_by_unique_number_without_uid_and_time() -> None:
    only = make_trip(provider_ref="new")
    ref = make_ref(provider_ref="gone", number="su 1827")

    assert match_trip([only], ref) is only


def test_match_by_unique_number_when_time_changed() -> None:
    shifted = make_trip(provider_ref="new", scheduled_departure=DEPARTURE + timedelta(minutes=10))
    ref = make_ref(provider_ref="gone", scheduled_departure=DEPARTURE)

    assert match_trip([shifted], ref) is shifted


def test_match_ambiguous_number_without_time_returns_none() -> None:
    trips = [
        make_trip(provider_ref="a", scheduled_departure=DEPARTURE),
        make_trip(provider_ref="b", scheduled_departure=DEPARTURE + timedelta(hours=2)),
    ]

    assert match_trip(trips, make_ref(provider_ref="gone")) is None


def test_match_returns_none_without_candidates() -> None:
    assert match_trip([], make_ref()) is None
    other = make_trip(provider_ref="other", number="SU9999")
    assert match_trip([other], make_ref()) is None
