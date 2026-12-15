"""Инварианты подбора и истории после мутаций заявок."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application, Transfer
from tests.helpers.audit_replay import assert_history_matches_transfers


async def assert_invariants(session: AsyncSession, event_id: uuid.UUID) -> None:
    """Инварианты БД: assigned только с трансфером; в трансфере >= 2 заявок, <= 3 пассажиров,
    <= 2 мест багажа; заявка входит не более чем в один трансфер; история аудита восстанавливает
    те же составы трансферов."""
    session.expire_all()
    applications = (
        await session.scalars(select(Application).where(Application.event_id == event_id))
    ).all()
    members: dict[uuid.UUID, list[Application]] = {}
    seen: set[uuid.UUID] = set()
    for application in applications:
        assert (application.status == "assigned") == (application.transfer_id is not None)
        assert application.id not in seen
        seen.add(application.id)
        if application.transfer_id is not None:
            members.setdefault(application.transfer_id, []).append(application)
    transfer_ids = set(
        (await session.scalars(select(Transfer.id).where(Transfer.event_id == event_id))).all()
    )
    assert transfer_ids == set(members), "трансфер без заявок или заявка в чужом трансфере"
    for group in members.values():
        assert len(group) >= 2
        assert sum(2 if a.with_companion else 1 for a in group) <= 3
        assert sum(a.baggage_count for a in group) <= 2
    await assert_history_matches_transfers(session, event_id)
