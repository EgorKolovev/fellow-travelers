"""История go-solo, resume-search и cancel."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.applications.helpers import (
    act,
    apply,
)
from tests.api.audit_records.helpers import brief, rows
from tests.helpers.audit_replay import assert_history_matches_transfers

# ---------------------------------------------------------------- go-solo, resume-search, cancel


async def test_go_solo_from_searching_writes_status_changed_once(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User
) -> None:
    await apply(api_client, db_session, event, 42)

    await act(api_client, db_session, event, "go-solo")
    await act(api_client, db_session, event, "go-solo")  # идемпотентный повтор

    _, row = await rows(db_session, event)
    assert brief(row) == ("status_changed", "go_solo", "participant", user.id, user.id)
    assert row.details == {"from_status": "searching", "to_status": "solo"}
    assert row.application_id is not None
    assert (row.transfer_id, row.trip_id) == (None, None)


async def test_resume_search_from_solo_writes_status_changed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User
) -> None:
    await apply(api_client, db_session, event, 42, seek_companions=False)

    await act(api_client, db_session, event, "resume-search")
    await act(api_client, db_session, event, "resume-search")  # уже ищем — повтор ничего не пишет

    _, row = await rows(db_session, event)
    assert brief(row) == ("status_changed", "resume_search", "participant", user.id, user.id)
    assert row.details == {"from_status": "solo", "to_status": "searching"}


async def test_resume_search_that_matches_writes_status_then_transfer_created(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 101)
    await apply(api_client, db_session, event, 42, seek_companions=False)

    await act(api_client, db_session, event, "resume-search")

    actions = [(row.action, row.reason, row.actor_kind) for row in await rows(db_session, event)]
    assert actions[-2:] == [
        ("status_changed", "resume_search", "participant"),
        ("transfer_created", "auto_match", "system"),
    ]
    await assert_history_matches_transfers(db_session, event.id)


async def test_cancel_writes_status_changed_once_and_resume_from_cancelled(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User
) -> None:
    await apply(api_client, db_session, event, 42)

    await act(api_client, db_session, event, "cancel")
    await act(api_client, db_session, event, "cancel")  # идемпотентный повтор
    await act(api_client, db_session, event, "resume-search")

    _, cancelled, resumed = await rows(db_session, event)
    assert brief(cancelled) == ("status_changed", "cancel", "participant", user.id, user.id)
    assert cancelled.details == {"from_status": "searching", "to_status": "cancelled"}
    assert brief(resumed) == ("status_changed", "resume_search", "participant", user.id, user.id)
    assert resumed.details == {"from_status": "cancelled", "to_status": "searching"}


async def test_go_solo_from_cancelled_is_recorded_with_real_from_status(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)
    await act(api_client, db_session, event, "cancel")

    await act(api_client, db_session, event, "go-solo")

    last = (await rows(db_session, event))[-1]
    assert last.details == {"from_status": "cancelled", "to_status": "solo"}
