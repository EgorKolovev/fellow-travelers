"""История отметок и отъезда."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.applications.helpers import (
    act,
    apply,
    marks,
    trip_at,
)
from tests.api.audit_records.helpers import brief, rows
from tests.factories import (
    make_application,
    make_transfer,
)
from tests.helpers.audit_replay import assert_history_matches_transfers

# ---------------------------------------------------------------- отметки


async def test_meeting_point_mark_writes_marks_changed_only_on_change(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User
) -> None:
    await apply(api_client, db_session, event, 42)

    await marks(api_client, db_session, event, {"at_meeting_point": False})  # уже False
    await marks(api_client, db_session, event, {"departed": False})  # ничего не меняет
    await marks(api_client, db_session, event, {"at_meeting_point": True})
    await marks(api_client, db_session, event, {"at_meeting_point": True})  # повтор
    await marks(api_client, db_session, event, {"at_meeting_point": False})

    _, on, off = await rows(db_session, event)
    assert brief(on) == ("marks_changed", None, "participant", user.id, user.id)
    assert on.details == {"at_meeting_point": True, "departed": False}
    assert off.details == {"at_meeting_point": False, "departed": False}


async def test_departed_mark_writes_marks_changed_once(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)
    await marks(api_client, db_session, event, {"at_meeting_point": True})

    first = await marks(api_client, db_session, event, {"departed": True})
    again = await marks(api_client, db_session, event, {"departed": True})  # идемпотентный повтор

    assert (first.status_code, again.status_code) == (200, 200)
    _, meeting, departed = await rows(db_session, event)
    assert meeting.details == {"at_meeting_point": True, "departed": False}
    assert departed.action == "marks_changed"
    assert departed.details == {"at_meeting_point": True, "departed": True}


async def test_both_marks_in_one_request_write_one_record(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)

    await marks(api_client, db_session, event, {"at_meeting_point": True, "departed": True})

    (_, row) = await rows(db_session, event)
    assert row.details == {"at_meeting_point": True, "departed": True}


async def test_last_departure_writes_transfer_departed_from_that_participant(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, p2: User
) -> None:
    await apply(api_client, db_session, event, 42)
    second = await apply(api_client, db_session, event, 101)
    transfer_id = uuid.UUID(second.json()["transfer_id"])

    await marks(api_client, db_session, event, {"departed": True}, 42)
    assert "transfer_departed" not in [row.action for row in await rows(db_session, event)]
    await marks(api_client, db_session, event, {"departed": True}, 101)
    await marks(api_client, db_session, event, {"departed": True}, 101)  # повтор

    marks_row, departed = (await rows(db_session, event))[-2:]
    assert brief(marks_row)[:2] == ("marks_changed", None)
    assert brief(departed) == ("transfer_departed", "all_departed", "participant", p2.id, None)
    assert departed.transfer_id == transfer_id
    assert departed.details == {}
    assert len(await rows(db_session, event)) == 6
    await assert_history_matches_transfers(db_session, event.id)


async def test_leaving_triple_with_all_remaining_departed_writes_transfer_departed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User, p2: User, p3: User
) -> None:
    transfer = await make_transfer(db_session, event_id=event.id)
    for person in (user, p2, p3):
        await make_application(
            db_session,
            event_id=event.id,
            user_id=person.id,
            trip_id=await trip_at(db_session, event),
            transfer_id=transfer.id,
            baggage_count=0,
        )
    await marks(api_client, db_session, event, {"departed": True}, 42)
    await marks(api_client, db_session, event, {"departed": True}, 101)
    before = len(await rows(db_session, event))

    await act(api_client, db_session, event, "cancel", 102)

    left, departed = (await rows(db_session, event))[before:]
    assert brief(left) == ("transfer_left", "cancel", "participant", p3.id, p3.id)
    assert brief(departed) == ("transfer_departed", "all_departed", "participant", p3.id, None)
    assert departed.transfer_id == transfer.id


async def test_failed_marks_write_nothing(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, 42)
    await marks(api_client, db_session, event, {"departed": True})
    before = len(await rows(db_session, event))

    conflict = await marks(api_client, db_session, event, {"at_meeting_point": True})

    assert conflict.status_code == 409
    assert len(await rows(db_session, event)) == before
