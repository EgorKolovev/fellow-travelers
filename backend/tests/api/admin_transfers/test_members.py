"""PUT /admin/transfers/{id}/members: изменение ручного состава."""

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ActorKind,
    ApplicationStatus,
    AuditAction,
    AuditReason,
    Event,
    Transfer,
    TransferOrigin,
    User,
)
from app.services.matching import match_application
from tests.api.admin.helpers import BASE
from tests.api.admin_transfers.helpers import (
    MEMBERS_PATH,
    TRANSFER_DEPARTED_PATH,
    TRANSFERS_PATH,
    applicant,
    call,
    gathered,
    member_ids,
)
from tests.api.conftest import auth_headers
from tests.helpers.audit_replay import audit_rows
from tests.helpers.contract import assert_contract
from tests.helpers.invariants import assert_invariants

# ---------------------------------------------------------------- PUT .../members


async def test_set_members_adds_third(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    transfer_id, (first, second) = await gathered(
        api_client, db_session, event_pk, "Ann", "Ben", spacing=5
    )
    third = await applicant(db_session, event_pk, "Cara", 10, baggage_count=0)

    response = await call(
        api_client,
        "PUT",
        MEMBERS_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=transfer_id,
        json={"application_ids": [str(first.id), str(second.id), str(third.id)]},
    )

    await assert_invariants(db_session, event_pk)
    assert member_ids(response) == {str(first.id), str(second.id), str(third.id)}
    await db_session.refresh(third)
    assert (third.status, third.transfer_id) == (
        ApplicationStatus.ASSIGNED,
        uuid.UUID(transfer_id),
    )


async def test_set_members_pins_manual_composition(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    """Ручная правка автотрансфера фиксирует состав; автоподбор его не дополняет."""
    event_pk, event_id = event.id, str(event.id)
    first = await applicant(db_session, event_pk, "Ann", 0, baggage_count=0, max_wait_minutes=60)
    second = await applicant(db_session, event_pk, "Ben", 10, baggage_count=0, max_wait_minutes=60)
    third = await applicant(db_session, event_pk, "Cara", 20, baggage_count=0, max_wait_minutes=60)
    fourth = await applicant(db_session, event_pk, "Dan", 30, baggage_count=0, max_wait_minutes=60)
    await match_application(db_session, first)
    await match_application(db_session, second)
    await db_session.flush()
    transfer = await db_session.scalar(select(Transfer).where(Transfer.event_id == event_pk))
    assert transfer is not None
    initial_origin = transfer.origin
    assert initial_origin == TransferOrigin.AUTO

    await call(
        api_client,
        "PUT",
        MEMBERS_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=str(transfer.id),
        json={"application_ids": [str(first.id), str(third.id)]},
    )
    await db_session.refresh(transfer)
    assert transfer.origin == TransferOrigin.ADMIN

    user = await db_session.get(User, fourth.user_id)
    assert user is not None
    response = await api_client.put(
        f"/events/{event.id}/my-application",
        headers=auth_headers(user.telegram_id),
        json={
            "trip_id": str(fourth.trip_id),
            "with_companion": False,
            "baggage_count": 0,
            "max_wait_minutes": 60,
            "seek_companions": True,
        },
    )
    assert response.status_code == 200
    assert_contract(response, "PUT", "/events/{event_id}/my-application")
    await db_session.refresh(fourth)
    assert fourth.transfer_id != transfer.id
    await assert_invariants(db_session, event_pk)


async def test_set_members_returns_removed_to_searching(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    transfer_id, (first, second) = await gathered(
        api_client, db_session, event_pk, "Ann", "Ben", spacing=5
    )
    third = await applicant(db_session, event_pk, "Cara", 10, baggage_count=0)
    trio = {"application_ids": [str(first.id), str(second.id), str(third.id)]}
    pair = {"application_ids": [str(first.id), str(second.id)]}
    await call(
        api_client,
        "PUT",
        MEMBERS_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=transfer_id,
        json=trio,
    )
    await assert_invariants(db_session, event_pk)

    response = await call(
        api_client,
        "PUT",
        MEMBERS_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=transfer_id,
        json=pair,
    )

    await assert_invariants(db_session, event_pk)
    assert member_ids(response) == {str(first.id), str(second.id)}
    await db_session.refresh(third)
    assert (third.status, third.transfer_id) == (ApplicationStatus.SEARCHING, None)


async def test_empty_members_dissolves_transfer(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    transfer_id, (first, second) = await gathered(api_client, db_session, event_pk, "Ann", "Ben")

    response = await call(
        api_client,
        "PUT",
        MEMBERS_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=transfer_id,
        json={"application_ids": []},
    )

    await assert_invariants(db_session, event_pk)
    assert response.json()["members"] == []
    listed = await call(api_client, "GET", TRANSFERS_PATH, expect=200, event_id=event_id)
    assert listed.json() == []
    for application in (first, second):
        await db_session.refresh(application)
        assert (application.status, application.transfer_id) == (ApplicationStatus.SEARCHING, None)
    dissolved = [
        row
        for row in await audit_rows(db_session, event_pk)
        if row.action == AuditAction.TRANSFER_DISSOLVED
    ]
    assert len(dissolved) == 1
    assert dissolved[0].reason == AuditReason.ADMIN_EDIT
    assert dissolved[0].actor_kind == ActorKind.ADMIN
    assert set(dissolved[0].details["application_ids"]) == {str(first.id), str(second.id)}


async def test_departed_member_stays_after_set_members(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    transfer_id, (first, second) = await gathered(api_client, db_session, event_pk, "Ann", "Ben")
    first.departed_at = BASE
    await db_session.flush()
    third = await applicant(db_session, event_pk, "Cara", 20, baggage_count=0)

    response = await call(
        api_client,
        "PUT",
        MEMBERS_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=transfer_id,
        json={"application_ids": [str(second.id), str(third.id)]},
    )

    await assert_invariants(db_session, event_pk)
    # уехавший не указан в списке, но остаётся в составе
    assert member_ids(response) == {str(first.id), str(second.id), str(third.id)}
    await db_session.refresh(first)
    assert (first.status, first.transfer_id) == (
        ApplicationStatus.ASSIGNED,
        uuid.UUID(transfer_id),
    )


async def test_set_members_on_departed_transfer_is_locked(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    transfer_id, (first, second) = await gathered(api_client, db_session, event_pk, "Ann", "Ben")
    await call(
        api_client,
        "POST",
        TRANSFER_DEPARTED_PATH,
        expect=200,
        event_id=event_id,
        transfer_id=transfer_id,
    )

    response = await call(
        api_client,
        "PUT",
        MEMBERS_PATH,
        expect=409,
        event_id=event_id,
        transfer_id=transfer_id,
        json={"application_ids": [str(first.id), str(second.id)]},
    )

    assert response.json()["error"]["code"] == "APPLICATION_LOCKED"
    await assert_invariants(db_session, event_pk)
