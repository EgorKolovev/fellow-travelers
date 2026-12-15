"""Интервалы опроса poll_after и получение поставщика по ключу."""

from datetime import UTC, datetime

import pytest
from pydantic import SecretStr

from app.config import get_settings
from app.models import (
    TripStatus,
)
from app.providers.yandex import YandexRaspProvider
from app.services import trips_provider
from app.services.trips_provider import poll_after
from tests.services.trip_polling.helpers import (
    ARRIVAL,
    DEPARTURE,
    OLD_UPDATED,
)

# ---------------------------------------------------------------- poll_after


@pytest.mark.parametrize(
    ("status", "updated_at", "now", "expected"),
    [
        # ровно 24 часа до вылета — интервал ещё часовой (1 ч − порог «не пора»)
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 11, 1, 30, tzinfo=UTC),
            datetime(2026, 11, 11, 2, 30, tzinfo=UTC),
            True,
            id="at-24h-hour-interval-due",
        ),
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 11, 1, 30, 1, tzinfo=UTC),
            datetime(2026, 11, 11, 2, 30, tzinfo=UTC),
            False,
            id="at-24h-hour-interval-not-due",
        ),
        # чуть меньше суток — получасовой интервал
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 11, 2, 0, 1, tzinfo=UTC),
            datetime(2026, 11, 11, 2, 30, 1, tzinfo=UTC),
            True,
            id="just-under-24h-half-hour-interval-due",
        ),
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 11, 2, 0, 2, tzinfo=UTC),
            datetime(2026, 11, 11, 2, 30, 1, tzinfo=UTC),
            False,
            id="just-under-24h-half-hour-interval-not-due",
        ),
        # ровно 6 часов — ещё получасовой интервал
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 11, 20, 0, tzinfo=UTC),
            datetime(2026, 11, 11, 20, 30, tzinfo=UTC),
            True,
            id="at-6h-half-hour-interval-due",
        ),
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 11, 20, 0, 1, tzinfo=UTC),
            datetime(2026, 11, 11, 20, 30, tzinfo=UTC),
            False,
            id="at-6h-half-hour-interval-not-due",
        ),
        # чуть меньше 6 часов — пятнадцатиминутный интервал
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 11, 20, 15, 1, tzinfo=UTC),
            datetime(2026, 11, 11, 20, 30, 1, tzinfo=UTC),
            True,
            id="just-under-6h-quarter-hour-interval-due",
        ),
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 11, 20, 15, 2, tzinfo=UTC),
            datetime(2026, 11, 11, 20, 30, 1, tzinfo=UTC),
            False,
            id="just-under-6h-quarter-hour-interval-not-due",
        ),
        # в полёте пятнадцатиминутный ритм включается за полчаса до расчётного прибытия
        pytest.param(
            TripStatus.DEPARTED,
            OLD_UPDATED,
            datetime(2026, 11, 12, 4, 34, 59, tzinfo=UTC),
            False,
            id="departed-before-half-hour-window",
        ),
        pytest.param(
            TripStatus.DEPARTED,
            datetime(2026, 11, 12, 4, 20, tzinfo=UTC),
            datetime(2026, 11, 12, 4, 35, tzinfo=UTC),
            True,
            id="departed-at-half-hour-window-due",
        ),
        pytest.param(
            TripStatus.DEPARTED,
            datetime(2026, 11, 12, 4, 20, 1, tzinfo=UTC),
            datetime(2026, 11, 12, 4, 35, tzinfo=UTC),
            False,
            id="departed-at-half-hour-window-recently-polled",
        ),
        pytest.param(
            TripStatus.LANDED,
            OLD_UPDATED,
            datetime(2026, 11, 12, 4, 35, tzinfo=UTC),
            False,
            id="landed-never",
        ),
        pytest.param(
            TripStatus.CANCELLED,
            OLD_UPDATED,
            datetime(2026, 11, 12, 4, 35, tzinfo=UTC),
            False,
            id="cancelled-never",
        ),
        # через два часа после расчётного прибытия обновления прекращены
        pytest.param(
            TripStatus.SCHEDULED,
            OLD_UPDATED,
            datetime(2026, 11, 12, 7, 5, 1, tzinfo=UTC),
            False,
            id="past-arrival-plus-two-hours",
        ),
        pytest.param(
            TripStatus.DEPARTED,
            OLD_UPDATED,
            datetime(2026, 11, 12, 7, 5, 1, tzinfo=UTC),
            False,
            id="past-arrival-plus-two-hours-departed-too",
        ),
        # граница строгая: ровно +2 часа ещё опрашивается по остаточному интервалу
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 12, 6, 50, tzinfo=UTC),
            datetime(2026, 11, 12, 7, 5, tzinfo=UTC),
            True,
            id="exactly-arrival-plus-two-hours-due",
        ),
        # опрошенный только что рейс не дью ни для одного интервала
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 11, 1, 30, tzinfo=UTC),
            datetime(2026, 11, 11, 1, 30, tzinfo=UTC),
            False,
            id="freshly-updated-far",
        ),
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 11, 14, 30, tzinfo=UTC),
            datetime(2026, 11, 11, 14, 30, tzinfo=UTC),
            False,
            id="freshly-updated-mid",
        ),
        pytest.param(
            TripStatus.SCHEDULED,
            datetime(2026, 11, 12, 1, 30, tzinfo=UTC),
            datetime(2026, 11, 12, 1, 30, tzinfo=UTC),
            False,
            id="freshly-updated-close",
        ),
        pytest.param(
            TripStatus.DEPARTED,
            datetime(2026, 11, 12, 4, 40, tzinfo=UTC),
            datetime(2026, 11, 12, 4, 40, tzinfo=UTC),
            False,
            id="freshly-updated-departed",
        ),
    ],
)
def test_poll_after(
    status: TripStatus, updated_at: datetime, now: datetime, expected: bool
) -> None:
    assert poll_after(status, DEPARTURE, ARRIVAL, updated_at, now) is expected


# ---------------------------------------------------------------- get_provider


def test_get_provider_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings().model_copy(update={"yandex_rasp_api_key": SecretStr("")})
    monkeypatch.setattr(trips_provider, "get_settings", lambda: settings)

    assert trips_provider.get_provider() is None


def test_get_provider_with_key(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings().model_copy(
        update={
            "yandex_rasp_api_key": SecretStr("secret"),
            "yandex_rasp_base_url": "https://rasp.test/v3.0",
        }
    )
    monkeypatch.setattr(trips_provider, "get_settings", lambda: settings)

    assert isinstance(trips_provider.get_provider(), YandexRaspProvider)
