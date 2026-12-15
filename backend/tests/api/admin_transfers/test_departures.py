"""Отметки отъезда заявки и трансфера админом."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ApplicationStatus,
    Event,
)
from tests.api.admin_transfers.helpers import (
    APPLICATION_DEPARTED_PATH,
    PARTICIPANTS_PATH,
    TRANSFER_DEPARTED_PATH,
    TRANSFERS_PATH,
    applicant,
    call,
    gathered,
    member_ids,
)
from tests.helpers.invariants import assert_invariants

# ---------------------------------------------------------------- отметки отъезда


async def test_mark_application_departed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    transfer_id, (first, second) = await gathered(api_client, db_session, event_pk, "Ann", "Ben")

    response = await call(
        api_client,
        "POST",
        APPLICATION_DEPARTED_PATH,
        expect=200,
        event_id=event_id,
        application_id=str(first.id),
    )

    await assert_invariants(db_session, event_pk)
    assert response.json()["departed_at"] is not None
    participants = await call(api_client, "GET", PARTICIPANTS_PATH, expect=200, event_id=event_id)
    marked = [
        p["application"]
        for p in participants.json()["participants"]
        if p["application"] is not None and p["application"]["id"] == str(first.id)
    ]
    assert marked[0]["departed_at"] == response.json()["departed_at"]

    # повтор идемпотентен
    again = await call(
        api_client,
        "POST",
        APPLICATION_DEPARTED_PATH,
        expect=200,
        event_id=event_id,
        application_id=str(first.id),
    )
    assert again.json()["departed_at"] == response.json()["departed_at"]

    # последняя заявка уехала — трансфер уехал целиком
    await call(
        api_client,
        "POST",
        APPLICATION_DEPARTED_PATH,
        expect=200,
        event_id=event_id,
        application_id=str(second.id),
    )
    await assert_invariants(db_session, event_pk)
    transfers = await call(api_client, "GET", TRANSFERS_PATH, expect=200, event_id=event_id)
    assert [t["id"] for t in transfers.json()] == [transfer_id]
    assert [t["status"] for t in transfers.json()] == ["departed"]


async def test_mark_cancelled_application_is_locked(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    cancelled = await applicant(db_session, event.id, "Fay", 0, status=ApplicationStatus.CANCELLED)

    response = await call(
        api_client,
        "POST",
        APPLICATION_DEPARTED_PATH,
        expect=409,
        event_id=str(event.id),
        application_id=str(cancelled.id),
    )

    assert response.json()["error"]["code"] == "APPLICATION_LOCKED"
    assert response.json()["error"]["message"] == "Участие отменено"


async def test_mark_transfer_departed(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    transfer_id, _ = await gathered(api_client, db_session, event_pk, "Ann", "Ben")

    response = await call(
        api_client,
        "POST",
        TRANSFER_DEPARTED_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=transfer_id,
    )

    await assert_invariants(db_session, event_pk)
    assert response.json()["status"] == "departed"
    assert all(m["departed_at"] is not None for m in response.json()["members"])

    # повтор идемпотентен
    again = await call(
        api_client,
        "POST",
        TRANSFER_DEPARTED_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=transfer_id,
    )
    assert again.json()["status"] == "departed"
    assert member_ids(again) == member_ids(response)
    await assert_invariants(db_session, event_pk)
