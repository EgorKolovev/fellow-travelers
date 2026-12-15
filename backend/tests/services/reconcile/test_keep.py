"""reconcile_event: сдвиг общего рейса и задержка в пределах ожидания."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.matching import (
    match_application,
)
from tests.factories import (
    make_event,
    make_trip,
)
from tests.helpers.audit_replay import assert_history_matches_transfers
from tests.services.reconcile.helpers import (
    BASE,
    NOTHING,
    _app,
    _delay,
    _reconcile,
    _snapshot,
    _trip_of,
)

# ---------------------------------------------------------------- состав цел


async def test_shift_of_shared_trip_keeps_composition(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    shared = await make_trip(db_session, event_id=event.id, scheduled_arrival=BASE)
    members = [await _app(db_session, event.id, trip=shared) for _ in range(3)]
    transfer = await match_application(db_session, members[-1])
    assert transfer is not None
    await _delay(db_session, shared, 120)  # все сдвинулись вместе: разброс прилётов тот же
    before = await _snapshot(db_session, event.id)

    result = await _reconcile(db_session, event.id, shared)

    assert result == NOTHING
    assert await _snapshot(db_session, event.id) == before
    await assert_history_matches_transfers(db_session, event.id)


async def test_delay_within_wait_changes_nothing(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    await _app(db_session, event.id, max_wait_minutes=15)
    second = await _app(db_session, event.id, max_wait_minutes=15)
    assert await match_application(db_session, second) is not None
    trip = await _trip_of(db_session, second)
    await _delay(db_session, trip, 10)  # 10 минут при ожидании 15
    before = await _snapshot(db_session, event.id)

    assert await _reconcile(db_session, event.id, trip) == NOTHING

    assert await _snapshot(db_session, event.id) == before
