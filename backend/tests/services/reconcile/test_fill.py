"""reconcile_event: заполнение освободившихся мест и порядок обхода."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ActorKind,
    ApplicationStatus,
    AuditAction,
    Transfer,
    TransferOrigin,
)
from app.services.audit import Actor, record
from app.services.matching import (
    ReconcileResult,
    match_application,
)
from tests.factories import (
    get_location,
    make_event,
    make_transfer,
    make_trip,
)
from tests.helpers.audit_replay import assert_history_matches_transfers, audit_rows
from tests.services.reconcile.helpers import (
    BASE,
    _app,
    _assert_rerun_changes_nothing,
    _brief,
    _delay,
    _reconcile,
    _trip_of,
    _triple,
)


async def test_dissolved_pair_members_are_seated_from_search(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    # багаж 1 + 1 заполняет пару, поэтому ждущая заявка с багажом 1 в неё не садится
    first = await _app(db_session, event.id, baggage_count=1)
    second = await _app(db_session, event.id, baggage_count=1)
    pair = await match_application(db_session, second)
    assert pair is not None
    waiting = await _app(db_session, event.id, 5, baggage_count=1)
    assert await match_application(db_session, waiting) is None
    trip = await _trip_of(db_session, second)
    await _delay(db_session, trip, 30)

    result = await _reconcile(db_session, event.id, trip)

    # первая и ждущая собираются в новую пару, вторая (на сдвинутом рейсе) остаётся в поиске
    # две заявки (первая и ждущая) собрались в новую пару: placed считает заявки, не трансферы
    assert result == ReconcileResult(excluded=1, dissolved=1, placed=2)
    assert first.status == waiting.status == ApplicationStatus.ASSIGNED
    assert first.transfer_id == waiting.transfer_id not in (None, pair.id)
    assert (second.status, second.transfer_id) == (ApplicationStatus.SEARCHING, None)
    created = (await audit_rows(db_session, event.id))[-1]
    assert _brief(created) == ("transfer_created", "auto_fill", "system")
    assert created.transfer_id == first.transfer_id
    await assert_history_matches_transfers(db_session, event.id)
    await _assert_rerun_changes_nothing(db_session, event.id, trip)


async def test_freed_place_is_taken_by_application_from_search(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    first = await _app(db_session, event.id)
    second = await _app(db_session, event.id)
    third = await _app(db_session, event.id)
    transfer = await match_application(db_session, third)
    assert transfer is not None
    waiting = await _app(db_session, event.id)
    assert await match_application(db_session, waiting) is None  # машина полная
    trip = await _trip_of(db_session, third)
    await _delay(db_session, trip, 30)

    result = await _reconcile(db_session, event.id, trip)

    assert result == ReconcileResult(excluded=1, dissolved=0, placed=1)
    assert (third.status, third.transfer_id) == (ApplicationStatus.SEARCHING, None)
    assert (waiting.status, waiting.transfer_id) == (ApplicationStatus.ASSIGNED, transfer.id)
    assert first.transfer_id == second.transfer_id == transfer.id
    left, joined = (await audit_rows(db_session, event.id))[-2:]
    assert _brief(left) == ("transfer_left", "incompatible_after_change", "system")
    assert _brief(joined) == ("transfer_joined", "auto_fill", "system")
    assert joined.application_id == waiting.id
    await assert_history_matches_transfers(db_session, event.id)
    await _assert_rerun_changes_nothing(db_session, event.id, trip)


async def test_all_transfers_are_checked_before_filling(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    *_, third, first_transfer = await _triple(db_session, event.id)
    dme = await get_location(db_session, "DME")
    left = await _app(
        db_session,
        event.id,
        trip=await make_trip(
            db_session, event_id=event.id, scheduled_arrival=BASE, arrival_location_id=dme.id
        ),
    )
    right = await _app(
        db_session,
        event.id,
        trip=await make_trip(
            db_session, event_id=event.id, scheduled_arrival=BASE, arrival_location_id=dme.id
        ),
    )
    second_transfer = await match_application(db_session, right)
    assert second_transfer is not None
    third_trip = await _trip_of(db_session, third)
    right_trip = await _trip_of(db_session, right)
    await _delay(db_session, third_trip, 30)
    await _delay(db_session, right_trip, 30)

    result = await _reconcile(db_session, event.id, third_trip, right_trip)

    assert result == ReconcileResult(excluded=2, dissolved=1, placed=0)
    # причин две, и записи не называют ни одну из них
    exclusion_rows = [
        row
        for row in await audit_rows(db_session, event.id)
        if row.reason == "incompatible_after_change"
    ]
    assert len(exclusion_rows) == 2
    assert {row.trip_id for row in exclusion_rows} == {None}
    assert third.status == left.status == right.status == ApplicationStatus.SEARCHING
    transfer_ids = set(
        (await db_session.scalars(select(Transfer.id).where(Transfer.event_id == event.id))).all()
    )
    assert transfer_ids == {first_transfer}
    await assert_history_matches_transfers(db_session, event.id)
    await _assert_rerun_changes_nothing(db_session, event.id, third_trip, right_trip)


async def test_admin_transfer_is_reconciled_too(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    transfer = await make_transfer(db_session, event_id=event.id, origin=TransferOrigin.ADMIN)
    first = await _app(db_session, event.id, transfer_id=transfer.id)
    second = await _app(db_session, event.id, transfer_id=transfer.id)
    record(
        db_session,
        event_id=event.id,
        action=AuditAction.TRANSFER_CREATED,
        actor=Actor(ActorKind.ADMIN, None),
        transfer_id=transfer.id,
        details={"application_ids": [str(first.id), str(second.id)]},
    )
    trip = await _trip_of(db_session, second)
    await _delay(db_session, trip, 30)

    result = await _reconcile(db_session, event.id, trip)

    assert result == ReconcileResult(excluded=1, dissolved=1, placed=0)
    assert first.status == second.status == ApplicationStatus.SEARCHING
    await assert_history_matches_transfers(db_session, event.id)
