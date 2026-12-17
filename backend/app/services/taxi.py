"""Яндекс Go определяет точку подачи на устройстве пассажира."""

from urllib.parse import urlencode

from app.config import get_settings
from app.schemas.common import Point

_ROUTE_URL = "https://3.redirect.appmetrica.yandex.com/route"


def yandex_go_url(destination: Point) -> str | None:
    """https://yandex.ru/support/taxi-distr/ru/api/deeplinks"""
    tracking_id = get_settings().yandex_go_tracking_id
    if not tracking_id or destination.lat is None or destination.lon is None:
        return None
    query = urlencode(
        {
            "end-lat": destination.lat,
            "end-lon": destination.lon,
            "ref": "fellowtravelers",
            "appmetrica_tracking_id": tracking_id,
        }
    )
    return f"{_ROUTE_URL}?{query}"
