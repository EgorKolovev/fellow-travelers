"""Общие константы и хелперы тестов."""

import re
from typing import Any

INVITE_CODE_RE = re.compile(r"^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{6}$")
MISSING_ID = "6f1b7a52-3c9e-4f5a-9d44-1a2b3c4d5e6f"


def event_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "title": "  Конференция  ",
        "starts_on": "2026-11-12",
        "ends_on": "2026-11-14",
        "meeting_point": {"address": "Терминал D", "lat": 55.97, "lon": 37.41},
        "destination": {"address": "Отель"},
        "meeting_instruction": "У стойки информации",
    }
    payload.update(overrides)
    return payload


def error_fields(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


VALID_CHAT_URLS = [
    "https://t.me/my_group_chat",
    "https://t.me/+AbC-12_x",
    "https://t.me/joinchat/AbC123",
]
INVALID_CHAT_URLS = [
    "http://t.me/chat_name",
    "https://evil.example/x",
    "https://t.me.evil.com/chat_name",
    "https://t.me/proxy?server=1",
    "https://t.me/proxy",
    "https://t.me/Share",
    "https://t.me/chat_name?start=1",
    "https://t.me/abc",
    "https://t.me/",
    "javascript:alert(1)",
]
CHAT_URL_MESSAGE = "Укажите ссылку на чат в Telegram (https://t.me/…)"
