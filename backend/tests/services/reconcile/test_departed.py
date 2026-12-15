"""reconcile_event не трогает уехавших и уехавшие трансферы."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ApplicationStatus,
    Transfer,
    TransferStatus,
)
from app.services.audit import SYSTEM
from app.services.matching import (
    ReconcileResult,
    mark_transfer_departed,
)
from tests.factories import (
    make_event,
)
from tests.helpers.audit_replay import assert_history_matches_transfers
from tests.services.reconcile.helpers import (
    BASE,
    NOTHING,
    _delay,
    _reconcile,
    _snapshot,
    _trip_of,
    _triple,
)

# ---------------------------------------------------------------- уехавшие


async def test_departed_member_is_not_excluded_and_not_counted(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    first, second, third, transfer_id = await _triple(db_session, event.id)
    third.departed_at = BASE
    trip = await _trip_of(db_session, third)
    await _delay(db_session, trip, 60)  # уехавшая заявка теперь несовместима с остальными
    before = await _snapshot(db_session, event.id)

    result = await _reconcile(db_session, event.id, trip)

    assert result == NOTHING
    assert await _snapshot(db_session, event.id) == before
    for member in (first, second, third):
        assert (member.status, member.transfer_id) == (ApplicationStatus.ASSIGNED, transfer_id)


async def test_departed_member_stays_when_another_leaves(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    first, second, third, transfer_id = await _triple(db_session, event.id)
    first.departed_at = BASE
    trip = await _trip_of(db_session, third)
    await _delay(db_session, trip, 30)

    result = await _reconcile(db_session, event.id, trip)

    # из ждущих второй и третья несовместимы: уходит изменившаяся третья, уехавшая остаётся
    assert result == ReconcileResult(excluded=1, dissolved=0, placed=0)
    assert (third.status, third.transfer_id) == (ApplicationStatus.SEARCHING, None)
    assert first.transfer_id == second.transfer_id == transfer_id
    status = await db_session.scalar(
        select(Transfer.status)
        .where(Transfer.id == transfer_id)
        .execution_options(populate_existing=True)
    )
    assert status == TransferStatus.ACTIVE
    await assert_history_matches_transfers(db_session, event.id)


async def test_departed_transfer_is_not_touched(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    members = await _triple(db_session, event.id)
    transfer_id = members[3]
    trips = []
    for member in members[:3]:
        member.departed_at = BASE
        trips.append(await _trip_of(db_session, member))
    await db_session.flush()
    await mark_transfer_departed(db_session, event.id, transfer_id, SYSTEM)
    for index, trip in enumerate(trips):
        await _delay(db_session, trip, 60 * index)
    before = await _snapshot(db_session, event.id)

    result = await _reconcile(db_session, event.id, *trips)

    assert result == NOTHING
    assert await _snapshot(db_session, event.id) == before
    status = await db_session.scalar(
        select(Transfer.status)
        .where(Transfer.id == transfer_id)
        .execution_options(populate_existing=True)
    )
    assert status == TransferStatus.DEPARTED
    assert {member.status for member in members[:3]} == {ApplicationStatus.ASSIGNED}
