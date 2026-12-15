"""История PUT /my-application: какие поля и статусы меняются."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.applications.helpers import (
    act,
    apply,
    body,
    put_app,
    trip_at,
)
from tests.api.audit_records.helpers import brief, rows
from tests.helpers.audit_replay import assert_history_matches_transfers

# ---------------------------------------------------------------- PUT


async def test_first_put_writes_application_submitted(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User
) -> None:
    trip_id = await trip_at(db_session, event)

    response = await put_app(api_client, db_session, event, body(trip_id))

    assert response.status_code == 201
    (row,) = await rows(db_session, event)
    assert brief(row) == ("application_submitted", None, "participant", user.id, user.id)
    assert row.application_id == uuid.UUID(response.json()["id"])
    assert row.details == {"status": "searching"}
    assert (row.transfer_id, row.trip_id) == (None, None)


async def test_first_put_without_search_writes_solo_status(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip_id = await trip_at(db_session, event)

    await put_app(api_client, db_session, event, body(trip_id, seek_companions=False))

    (row,) = await rows(db_session, event)
    assert row.action == "application_submitted"
    assert row.details == {"status": "solo"}


async def test_repeated_put_writes_only_really_changed_fields(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User
) -> None:
    trip_id = await trip_at(db_session, event)
    other_trip = await trip_at(db_session, event, 30)
    await put_app(api_client, db_session, event, body(trip_id))

    # то же самое ещё раз: ничего не изменилось — ничего не пишем
    await put_app(api_client, db_session, event, body(trip_id))
    assert len(await rows(db_session, event)) == 1

    await put_app(api_client, db_session, event, body(trip_id, baggage_count=1))
    await put_app(
        api_client,
        db_session,
        event,
        body(other_trip, with_companion=True, baggage_count=1, max_wait_minutes=30),
    )

    _, first, second = await rows(db_session, event)
    assert brief(first) == ("application_updated", None, "participant", user.id, user.id)
    assert first.details == {"changed_fields": ["baggage_count"], "status": "searching"}
    assert brief(second) == brief(first)
    assert second.details == {
        "changed_fields": ["with_companion", "max_wait_minutes", "trip_id"],
        "status": "searching",
    }


async def test_put_on_cancelled_writes_status_in_changed_fields(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip_id = await trip_at(db_session, event)
    await put_app(api_client, db_session, event, body(trip_id))
    await act(api_client, db_session, event, "cancel")

    await put_app(api_client, db_session, event, body(trip_id))

    actions = [row.action for row in await rows(db_session, event)]
    assert actions == ["application_submitted", "status_changed", "application_updated"]
    updated = (await rows(db_session, event))[-1]
    assert updated.details == {"changed_fields": ["status"], "status": "searching"}


async def test_put_seek_false_on_searching_writes_status_solo(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip_id = await trip_at(db_session, event)
    await put_app(api_client, db_session, event, body(trip_id))

    await put_app(api_client, db_session, event, body(trip_id, seek_companions=False))

    updated = (await rows(db_session, event))[-1]
    assert updated.action == "application_updated"
    assert updated.details == {"changed_fields": ["status"], "status": "solo"}


async def test_put_that_matches_writes_submitted_before_transfer_created(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, user: User, p2: User
) -> None:
    first = await apply(api_client, db_session, event, 101)
    second = await apply(api_client, db_session, event, 42, minutes=5)

    submitted_first, submitted_second, created = await rows(db_session, event)
    assert brief(submitted_first)[:4] == ("application_submitted", None, "participant", p2.id)
    assert submitted_first.details == {"status": "searching"}
    # статус в заявке — до подбора; посадку описывает transfer_created
    assert brief(submitted_second)[:4] == ("application_submitted", None, "participant", user.id)
    assert submitted_second.details == {"status": "searching"}
    assert brief(created) == ("transfer_created", "auto_match", "system", None, None)
    assert created.transfer_id == uuid.UUID(second.json()["transfer_id"])
    assert created.details == {"application_ids": [first.json()["id"], second.json()["id"]]}
    await assert_history_matches_transfers(db_session, event.id)
