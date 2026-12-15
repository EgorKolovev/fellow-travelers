"""Уведомления при ручных составах и отметках отъезда."""

from httpx import AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    JobStatus,
    Notification,
    NotifyKind,
)
from tests.api.admin_transfers.helpers import (
    APPLICATION_DEPARTED_PATH,
    MEMBERS_PATH,
    TRANSFER_DEPARTED_PATH,
    TRANSFERS_PATH,
    applicant,
    call,
    gathered,
    pending_notifications,
)
from tests.helpers.invariants import assert_invariants

# ---------------------------------------------------------------- уведомления


async def test_composition_changes_enqueue_once(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    assert await pending_notifications(db_session, event_pk) == []
    first = await applicant(db_session, event_pk, "Ann", 0)
    second = await applicant(db_session, event_pk, "Ben", 5)
    created = await call(
        api_client,
        "POST",
        TRANSFERS_PATH,
        expect=201,
        event_id=event_id,
        json={"application_ids": [str(first.id), str(second.id)]},
    )
    transfer_id = created.json()["id"]
    await assert_invariants(db_session, event_pk)

    rows = await pending_notifications(db_session, event_pk)
    assert len(rows) == 1
    assert rows[0].kind == NotifyKind.TRANSFERS_CHANGED
    assert rows[0].status == JobStatus.PENDING

    # изменение состава: ждущее уведомление уже покрывает его, дубля нет
    third = await applicant(db_session, event_pk, "Cara", 10, baggage_count=0)
    await call(
        api_client,
        "PUT",
        MEMBERS_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=transfer_id,
        json={"application_ids": [str(first.id), str(second.id), str(third.id)]},
    )
    await assert_invariants(db_session, event_pk)
    assert len(await pending_notifications(db_session, event_pk)) == 1

    # отметки отъезда новых уведомлений не ставят
    await call(
        api_client,
        "POST",
        APPLICATION_DEPARTED_PATH,
        expect=200,
        event_id=event_id,
        application_id=str(first.id),
    )
    await assert_invariants(db_session, event_pk)
    assert len(await pending_notifications(db_session, event_pk)) == 1
    await call(
        api_client,
        "POST",
        TRANSFER_DEPARTED_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=transfer_id,
    )
    await assert_invariants(db_session, event_pk)
    assert len(await pending_notifications(db_session, event_pk)) == 1


async def test_application_departure_alone_enqueues_nothing(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk = event.id
    # состав не менялся и уведомлений нет; отъезд одной заявки состав не меняет
    _, (first, _) = await gathered(api_client, db_session, event_pk, "Ann", "Ben")
    # сборка через API сама ставит transfers_changed — убираем её и смотрим только на отъезд
    await db_session.execute(delete(Notification).where(Notification.event_id == event_pk))
    await db_session.flush()

    await call(
        api_client,
        "POST",
        APPLICATION_DEPARTED_PATH,
        expect=200,
        event_id=str(event_pk),
        application_id=str(first.id),
    )

    await assert_invariants(db_session, event_pk)
    assert await pending_notifications(db_session, event_pk) == []
