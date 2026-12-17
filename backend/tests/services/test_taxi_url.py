"""Ссылка Яндекс Go: строится только при координатах мероприятия и настроенном ключе (M-05)."""

from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit

import pytest

from app.config import get_settings
from app.schemas.common import Point
from app.services.taxi import yandex_go_url

TRACKING_ID = "1234567890"
URL_PREFIX = "https://3.redirect.appmetrica.yandex.com/route?"

DESTINATION = Point(address="Отель", lat=55.75, lon=37.62)


@pytest.fixture(autouse=True)
def _fresh_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Чистый кэш настроек: окружение одного кейса не протекает в соседние тесты."""
    monkeypatch.delenv("YANDEX_GO_TRACKING_ID", raising=False)
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


def with_tracking_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YANDEX_GO_TRACKING_ID", TRACKING_ID)
    get_settings.cache_clear()


def test_url_with_coordinates_and_tracking_id(monkeypatch: pytest.MonkeyPatch) -> None:
    with_tracking_id(monkeypatch)
    url = yandex_go_url(DESTINATION)
    assert url is not None
    assert url.startswith(URL_PREFIX)
    assert parse_qs(urlsplit(url).query) == {
        "end-lat": ["55.75"],
        "end-lon": ["37.62"],
        "ref": ["fellowtravelers"],
        "appmetrica_tracking_id": [TRACKING_ID],
    }


def test_address_only(monkeypatch: pytest.MonkeyPatch) -> None:
    with_tracking_id(monkeypatch)
    assert yandex_go_url(Point(address="Отель")) is None


def test_zero_coordinates(monkeypatch: pytest.MonkeyPatch) -> None:
    with_tracking_id(monkeypatch)
    url = yandex_go_url(Point(address="Точка", lat=0, lon=0))
    assert url is not None
    assert "end-lat=0.0&end-lon=0.0" in url


def test_no_url_without_tracking_id() -> None:
    assert yandex_go_url(DESTINATION) is None


def test_tracking_id_surrounding_whitespace_is_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    # валидатор настроек снимает пробелы: ссылка собирается с «чистым» ключом
    monkeypatch.setenv("YANDEX_GO_TRACKING_ID", f"  {TRACKING_ID}  ")
    get_settings.cache_clear()

    url = yandex_go_url(DESTINATION)

    assert url is not None
    assert url.endswith(f"appmetrica_tracking_id={TRACKING_ID}")
