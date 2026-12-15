"""Общие свойства записей: request_id и отсутствие персональных данных."""

import json

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Event, User
from tests.api.applications.helpers import (
    act,
    apply,
    body,
    marks,
    trip_at,
)
from tests.api.audit_records.helpers import ALLOWED_DETAILS, rows
from tests.api.conftest import auth_headers
from tests.helpers.audit_replay import assert_history_matches_transfers

# ---------------------------------------------------------------- общее


async def test_records_take_request_id_from_request_header(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    # request_id в контекст кладёт middleware запроса, сценарий берёт его оттуда
    trip_id = await trip_at(db_session, event)
    headers = {**auth_headers(), "X-Request-ID": "req-abc-123"}

    response = await api_client.put(
        f"/events/{event.id}/my-application", json=body(trip_id), headers=headers
    )

    assert response.headers["X-Request-ID"] == "req-abc-123"
    (row,) = await rows(db_session, event)
    assert (row.request_id, row.job_id) == ("req-abc-123", None)


async def test_records_have_no_personal_data(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User, p2: User, p3: User
) -> None:
    """Полный набор действий; в записях только id, статусы и поля из таблицы контракта."""
    await apply(api_client, db_session, event, 42)
    await apply(api_client, db_session, event, 101, minutes=5)
    await marks(api_client, db_session, event, {"at_meeting_point": True}, 42)
    await apply(api_client, db_session, event, 102, minutes=6)
    await act(api_client, db_session, event, "go-solo", 42)
    await act(api_client, db_session, event, "resume-search", 42)
    await act(api_client, db_session, event, "cancel", 101)
    await act(api_client, db_session, event, "cancel", 42)
    await marks(api_client, db_session, event, {"departed": True}, 102)

    history = await rows(db_session, event)
    assert len(history) > 10
    assert {row.action for row in history} >= {
        "application_submitted",
        "status_changed",
        "marks_changed",
        "transfer_created",
        "transfer_joined",
        "transfer_left",
        "transfer_dissolved",
    }
    for row in history:
        assert set(row.details) <= ALLOWED_DETAILS, row.details
        text = json.dumps(
            {column.name: str(getattr(row, column.name)) for column in AuditLog.__table__.columns},
            ensure_ascii=False,
        ).lower()
        for person in (user, p2, p3):
            assert person.phone is not None
            for secret in (person.phone, person.first_name, person.username or ""):
                assert secret == "" or secret.lower() not in text, (secret, text)
    await assert_history_matches_transfers(db_session, event.id)
