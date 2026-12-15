"""reconcile_event: исключение несовместимых и расформирование пары."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ApplicationStatus,
    Transfer,
)
from app.services.matching import (
    ReconcileResult,
    match_application,
)
from tests.factories import (
    get_location,
    make_event,
)
from tests.helpers.audit_replay import assert_history_matches_transfers, audit_rows
from tests.services.reconcile.helpers import (
    _app,
    _assert_rerun_changes_nothing,
    _brief,
    _delay,
    _reconcile,
    _trip_of,
    _triple,
)

# ---------------------------------------------------------------- исключение


async def test_third_on_other_trip_becomes_incompatible_and_leaves(
    db_session: AsyncSession,
) -> None:
    event = await make_event(db_session)
    first, second, third, transfer_id = await _triple(db_session, event.id)
    trip = await _trip_of(db_session, third)
    await _delay(db_session, trip, 30)  # ожидание 15 минут

    result = await _reconcile(db_session, event.id, trip)

    assert result == ReconcileResult(excluded=1, dissolved=0, placed=0)
    assert (third.status, third.transfer_id) == (ApplicationStatus.SEARCHING, None)
    for stayed in (first, second):
        assert (stayed.status, stayed.transfer_id) == (ApplicationStatus.ASSIGNED, transfer_id)
    left = (await audit_rows(db_session, event.id))[-1]
    assert _brief(left) == ("transfer_left", "incompatible_after_change", "system")
    assert left.trip_id == trip.id  # по записи видно, какая правка рейса вызвала исключение
    assert left.actor_user_id is None
    assert (left.application_id, left.subject_user_id) == (third.id, third.user_id)
    assert left.transfer_id == transfer_id
    assert left.details == {"from_status": "assigned", "to_status": "searching"}
    await assert_history_matches_transfers(db_session, event.id)
    await _assert_rerun_changes_nothing(db_session, event.id, trip)


async def test_arrival_airport_change_excludes_application(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    first, second, third, transfer_id = await _triple(db_session, event.id)
    trip = await _trip_of(db_session, third)
    trip.arrival_location_id = (await get_location(db_session, "DME")).id
    await db_session.flush()

    result = await _reconcile(db_session, event.id, trip)

    assert result == ReconcileResult(excluded=1, dissolved=0, placed=0)
    assert (third.status, third.transfer_id) == (ApplicationStatus.SEARCHING, None)
    assert first.transfer_id == second.transfer_id == transfer_id
    await assert_history_matches_transfers(db_session, event.id)
    await _assert_rerun_changes_nothing(db_session, event.id, trip)


async def test_pair_becomes_incompatible_and_transfer_is_dissolved(
    db_session: AsyncSession,
) -> None:
    event = await make_event(db_session)
    first = await _app(db_session, event.id)
    second = await _app(db_session, event.id)
    transfer = await match_application(db_session, second)
    assert transfer is not None
    trip = await _trip_of(db_session, second)
    await _delay(db_session, trip, 30)

    result = await _reconcile(db_session, event.id, trip)

    assert result == ReconcileResult(excluded=1, dissolved=1, placed=0)
    for member in (first, second):
        assert (member.status, member.transfer_id) == (ApplicationStatus.SEARCHING, None)
    assert await db_session.get(Transfer, transfer.id, populate_existing=True) is None
    rows = (await audit_rows(db_session, event.id))[-3:]
    assert [_brief(row) for row in rows] == [
        ("transfer_left", "incompatible_after_change", "system"),
        ("transfer_left", "member_left", "system"),
        ("transfer_dissolved", "member_left", "system"),
    ]
    # изменившийся уходит первым, остаток расформированного трансфера — следом
    assert [row.application_id for row in rows[:2]] == [second.id, first.id]
    # все записи одного выхода называют изменённый рейс
    assert [row.trip_id for row in rows] == [trip.id] * 3
    await assert_history_matches_transfers(db_session, event.id)
    await _assert_rerun_changes_nothing(db_session, event.id, trip)
