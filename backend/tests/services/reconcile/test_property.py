"""Свойство: повторный reconcile_event ничего не меняет на случайных группах."""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import timedelta

from hypothesis import HealthCheck, given, settings
from hypothesis import event as event_stats
from hypothesis import strategies as st
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.matching import MatchCandidate, is_compatible
from app.models import (
    Application,
    Transfer,
    TransferStatus,
    Trip,
)
from app.services.audit import SYSTEM
from app.services.matching import (
    all_departed,
    mark_transfer_departed,
    match_application,
    reconcile_event,
)
from tests.factories import (
    get_location,
    make_event,
    make_trip,
)
from tests.helpers.audit_replay import assert_history_matches_transfers
from tests.services.reconcile.helpers import (
    BASE,
    NOTHING,
    _app,
    _snapshot,
)

# ---------------------------------------------------------------- свойство


@dataclass(frozen=True)
class _Spec:
    """Заявка случайной группы: исходный рейс и, возможно, правка рейса."""

    minutes: int
    airport: str
    companion: bool
    baggage: int
    wait: int
    departed: bool
    new_minutes: int | None
    new_airport: str | None


_SPECS = st.builds(
    _Spec,
    minutes=st.integers(0, 40),
    airport=st.sampled_from(["SVO", "DME"]),
    companion=st.booleans(),
    baggage=st.integers(0, 2),
    wait=st.sampled_from([0, 10, 20, 40]),
    departed=st.sampled_from([False, False, False, True]),
    new_minutes=st.one_of(st.none(), st.integers(-30, 80)),
    new_airport=st.one_of(st.none(), st.sampled_from(["SVO", "DME"])),
)


async def _check_second_reconcile_is_noop(session: AsyncSession, specs: list[_Spec]) -> None:
    event = await make_event(session)
    members: list[tuple[Application, Trip, _Spec]] = []
    for spec in specs:
        trip = await make_trip(
            session,
            event_id=event.id,
            scheduled_arrival=BASE + timedelta(minutes=spec.minutes),
            arrival_location_id=(await get_location(session, spec.airport)).id,
        )
        application = await _app(
            session,
            event.id,
            trip=trip,
            with_companion=spec.companion,
            baggage_count=spec.baggage,
            max_wait_minutes=spec.wait,
        )
        await match_application(session, application)  # как PUT: заявки подаются по очереди
        members.append((application, trip, spec))
    for application, _, spec in members:
        if spec.departed:
            application.departed_at = BASE
    await session.flush()
    for transfer_id in {app.transfer_id for app, _, _ in members if app.transfer_id is not None}:
        if await all_departed(session, transfer_id):
            await mark_transfer_departed(session, event.id, transfer_id, SYSTEM)

    changed: set[uuid.UUID] = set()
    for _, trip, spec in members:
        if spec.new_minutes is not None:
            trip.estimated_arrival = BASE + timedelta(minutes=spec.new_minutes)
            changed.add(trip.id)
        if spec.new_airport is not None:
            trip.arrival_location_id = (await get_location(session, spec.new_airport)).id
            changed.add(trip.id)
    await session.flush()

    first = await reconcile_event(session, event.id, changed_trip_ids=frozenset(changed))
    event_stats(
        f"excluded={first.excluded > 0}, dissolved={first.dissolved > 0}, placed={first.placed > 0}"
    )

    await assert_history_matches_transfers(session, event.id)
    await _assert_waiting_members_are_compatible(session, event.id)
    before = await _snapshot(session, event.id)
    assert await reconcile_event(session, event.id, changed_trip_ids=frozenset(changed)) == NOTHING
    assert await _snapshot(session, event.id) == before


async def _assert_waiting_members_are_compatible(
    session: AsyncSession, event_id: uuid.UUID
) -> None:
    """В каждом активном трансфере неуехавшие по-прежнему помещаются в одну машину."""
    rows = (
        await session.execute(
            select(Application, Trip)
            .join(Trip, Trip.id == Application.trip_id)
            .join(Transfer, Transfer.id == Application.transfer_id)
            .where(
                Application.event_id == event_id,
                Transfer.status == TransferStatus.ACTIVE,
                Application.departed_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )
    ).all()
    cars: dict[uuid.UUID | None, list[MatchCandidate]] = {}
    for application, trip in rows:
        cars.setdefault(application.transfer_id, []).append(
            MatchCandidate(
                id=application.id,
                arrival_location_id=trip.arrival_location_id,
                arrival_at=trip.effective_arrival,
                passengers=2 if application.with_companion else 1,
                baggage=application.baggage_count,
                max_wait=timedelta(minutes=application.max_wait_minutes),
            )
        )
    for car in cars.values():
        assert is_compatible(car)


async def _run_isolated(url: str, specs: list[_Spec]) -> None:
    """Один пример свойства в своём цикле событий, соединении и откатываемой транзакции."""
    engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            session = AsyncSession(
                bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
            )
            try:
                await _check_second_reconcile_is_noop(session, specs)
            finally:
                await session.close()
                await transaction.rollback()
    finally:
        await engine.dispose()


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
@given(specs=st.lists(_SPECS, min_size=2, max_size=6))
def test_second_reconcile_changes_nothing_on_random_groups(
    migrated_database: str, specs: list[_Spec]
) -> None:
    asyncio.run(_run_isolated(migrated_database, specs))
