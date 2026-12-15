"""POST /admin/transfers: ручной трансфер и проверка допуска."""

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ApplicationStatus,
    Event,
    Transfer,
    TransferOrigin,
    TransferStatus,
)
from tests.api.admin.helpers import BASE
from tests.api.admin_transfers.helpers import (
    FEW_IDS_MESSAGE,
    TRANSFERS_PATH,
    applicant,
    call,
    gathered,
    member_ids,
)
from tests.factories import (
    make_application,
)
from tests.helpers.invariants import assert_invariants

# ---------------------------------------------------------------- POST /admin/transfers


async def test_create_pair_from_two_searching(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    first = await applicant(db_session, event_pk, "Ann", 0)
    second = await applicant(db_session, event_pk, "Ben", 10)
    ids = {str(first.id), str(second.id)}

    response = await call(
        api_client,
        "POST",
        TRANSFERS_PATH,
        expect=201,
        event_id=event_id,
        json={"application_ids": [str(first.id), str(second.id)]},
    )

    await assert_invariants(db_session, event_pk)
    assert member_ids(response) == ids
    assert response.json()["passengers_total"] == 2
    transfer = (
        await db_session.scalars(
            select(Transfer)
            .where(Transfer.id == uuid.UUID(response.json()["id"]))
            .execution_options(populate_existing=True)
        )
    ).one()
    assert transfer.origin == TransferOrigin.ADMIN
    assert transfer.status == TransferStatus.ACTIVE
    for application in (first, second):
        await db_session.refresh(application)
        assert application.status == ApplicationStatus.ASSIGNED
        assert application.transfer_id == transfer.id
    listed = await call(api_client, "GET", TRANSFERS_PATH, expect=200, event_id=event_id)
    assert [t["id"] for t in listed.json()] == [response.json()["id"]]


async def test_create_needs_two_unique_applications(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    first = await applicant(db_session, event_pk, "Ann", 0)
    await applicant(db_session, event_pk, "Ben", 10)
    one_id = str(first.id)

    payloads: list[dict[str, Any]] = [
        {"application_ids": []},
        {"application_ids": [one_id]},
        {"application_ids": [one_id, one_id]},
    ]
    for payload in payloads:
        response = await call(
            api_client, "POST", TRANSFERS_PATH, expect=422, event_id=event_id, json=payload
        )
        error = response.json()["error"]
        assert error["code"] == "VALIDATION_ERROR"
        assert error["details"] == {"fields": {"application_ids": FEW_IDS_MESSAGE}}
    listed = await call(api_client, "GET", TRANSFERS_PATH, expect=200, event_id=event_id)
    assert listed.json() == []
    await assert_invariants(db_session, event_pk)


async def test_create_three_passengers_fit(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk = event.id
    solo = await applicant(db_session, event_pk, "Ann", 0, baggage_count=0)
    duo = await applicant(db_session, event_pk, "Ben", 10, with_companion=True)

    response = await call(
        api_client,
        "POST",
        TRANSFERS_PATH,
        expect=201,
        event_id=str(event_pk),
        json={"application_ids": [str(solo.id), str(duo.id)]},
    )

    await assert_invariants(db_session, event_pk)
    assert response.json()["passengers_total"] == 3


async def test_create_four_passengers_is_capacity_exceeded(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk = event.id
    first = await applicant(db_session, event_pk, "Ann", 0, with_companion=True)
    second = await applicant(db_session, event_pk, "Ben", 10, with_companion=True)

    response = await call(
        api_client,
        "POST",
        TRANSFERS_PATH,
        expect=409,
        event_id=str(event_pk),
        json={"application_ids": [str(first.id), str(second.id)]},
    )

    assert response.json()["error"]["code"] == "CAPACITY_EXCEEDED"
    await assert_invariants(db_session, event_pk)


async def test_create_three_bags_is_capacity_exceeded(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk = event.id
    first = await applicant(db_session, event_pk, "Ann", 0)
    second = await applicant(db_session, event_pk, "Ben", 5)
    third = await applicant(db_session, event_pk, "Cara", 10)
    ids = [str(first.id), str(second.id), str(third.id)]

    response = await call(
        api_client,
        "POST",
        TRANSFERS_PATH,
        expect=409,
        event_id=str(event_pk),
        json={"application_ids": ids},
    )

    assert response.json()["error"]["code"] == "CAPACITY_EXCEEDED"
    await assert_invariants(db_session, event_pk)


async def test_create_different_airports_is_incompatible(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk = event.id
    svo = await applicant(db_session, event_pk, "Ann", 0)
    dme = await applicant(db_session, event_pk, "Ben", 0, arrival_code="DME")

    response = await call(
        api_client,
        "POST",
        TRANSFERS_PATH,
        expect=409,
        event_id=str(event_pk),
        json={"application_ids": [str(svo.id), str(dme.id)]},
    )

    assert response.json()["error"]["code"] == "INCOMPATIBLE_TRANSFER"
    await assert_invariants(db_session, event_pk)


async def test_create_incompatible_wait_is_incompatible(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk = event.id
    early = await applicant(db_session, event_pk, "Ann", 0)
    late = await applicant(db_session, event_pk, "Ben", 180)

    response = await call(
        api_client,
        "POST",
        TRANSFERS_PATH,
        expect=409,
        event_id=str(event_pk),
        json={"application_ids": [str(early.id), str(late.id)]},
    )

    assert response.json()["error"]["code"] == "INCOMPATIBLE_TRANSFER"
    await assert_invariants(db_session, event_pk)


async def test_create_rejects_member_of_another_transfer(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk = event.id
    _, (busy, _) = await gathered(api_client, db_session, event_pk, "Cora", "Dora")
    free = await applicant(db_session, event_pk, "Ann", 30)

    response = await call(
        api_client,
        "POST",
        TRANSFERS_PATH,
        expect=409,
        event_id=str(event_pk),
        json={"application_ids": [str(busy.id), str(free.id)]},
    )

    assert response.json()["error"]["code"] == "INCOMPATIBLE_TRANSFER"
    await assert_invariants(db_session, event_pk)


async def test_create_rejects_departed_cancelled_and_foreign(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event_pk, event_id = event.id, str(event.id)
    departed = await applicant(db_session, event_pk, "Dan", 0, departed_at=BASE)
    cancelled = await applicant(db_session, event_pk, "Eve", 10, status=ApplicationStatus.CANCELLED)
    free = await applicant(db_session, event_pk, "Ann", 20)
    foreign = await make_application(db_session)  # заявка чужой группы

    for application, expected_status, expected_code in (
        (departed, 409, "INCOMPATIBLE_TRANSFER"),
        (cancelled, 409, "INCOMPATIBLE_TRANSFER"),
        (foreign, 404, "NOT_FOUND"),
    ):
        response = await call(
            api_client,
            "POST",
            TRANSFERS_PATH,
            expect=expected_status,
            event_id=event_id,
            json={"application_ids": [str(application.id), str(free.id)]},
        )
        assert response.json()["error"]["code"] == expected_code
    await assert_invariants(db_session, event_pk)
