"""Содержимое записей истории и скрытие чужих групп."""

from datetime import datetime
from typing import Any

from httpx import AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ActorKind, AuditAction, AuditReason, Event, User
from tests.api.applications.helpers import apply, join
from tests.api.history.helpers import (
    ENTRY_KEYS,
    GROUP_ACTIONS_NEWEST_FIRST,
    Group,
    add_record,
    get_history,
    items_of,
    only,
    person,
)
from tests.factories import make_event, make_user
from tests.helpers.audit_replay import audit_rows

# ---------------------------------------------------------------- содержимое


async def test_empty_history(api_client: AsyncClient, event: Event) -> None:
    response = await get_history(api_client, event.id)

    assert response.status_code == 200
    assert response.json() == {"items": [], "next_before_seq": None}


async def test_admin_sees_entries_newest_first(
    api_client: AsyncClient, event: Event, group: Group
) -> None:
    response = await get_history(api_client, event.id)

    items = items_of(response)
    assert [item["action"] for item in items] == GROUP_ACTIONS_NEWEST_FIRST
    seqs = [item["seq"] for item in items]
    assert seqs == sorted(seqs, reverse=True)
    assert len(set(seqs)) == len(seqs)
    assert response.json()["next_before_seq"] is None
    for item in items:
        assert set(item) == ENTRY_KEYS
        # момент времени со смещением, а не наивный
        assert datetime.fromisoformat(item["occurred_at"]).utcoffset() is not None


async def test_transfer_left_shows_actor_and_subject(
    api_client: AsyncClient, event: Event, group: Group
) -> None:
    items = items_of(await get_history(api_client, event.id))

    # новые записи первыми: сначала вывод оставшегося, потом выход самого участника
    remaining_exit, own_exit = (i for i in items if i["action"] == "transfer_left")
    # выходит сам участник: автор и субъект — один человек
    assert own_exit["reason"] == "go_solo"
    assert own_exit["actor_kind"] == "participant"
    assert own_exit["actor"] == person(group.member)
    assert own_exit["actor"]["first_name"] == "Anna"
    assert own_exit["actor"]["last_name"] == "Smirnova"
    assert own_exit["subject"] == person(group.member)
    assert own_exit["details"] == {"from_status": "assigned", "to_status": "solo"}
    assert own_exit["transfer_id"] is not None
    assert own_exit["application_id"] is not None
    # оставшегося выводит тот же участник: автор — он, субъект — оставшийся
    assert remaining_exit["reason"] == "member_left"
    assert remaining_exit["actor"] == person(group.member)
    assert remaining_exit["subject"] == person(group.mate)
    assert remaining_exit["subject"]["last_name"] is None
    assert remaining_exit["transfer_id"] == own_exit["transfer_id"]
    assert remaining_exit["application_id"] != own_exit["application_id"]


async def test_system_entry_has_no_actor(
    api_client: AsyncClient, event: Event, group: Group
) -> None:
    items = items_of(await get_history(api_client, event.id))

    created = only(items, "transfer_created")
    assert created["actor_kind"] == "system"
    assert created["actor"] is None
    assert created["subject"] is None
    assert created["reason"] == "auto_match"
    assert len(created["details"]["application_ids"]) == 2


async def test_trip_updated_has_no_subject(
    api_client: AsyncClient, event: Event, group: Group, admin: User
) -> None:
    items = items_of(await get_history(api_client, event.id))

    updated = only(items, "trip_updated")
    assert updated["subject"] is None
    assert updated["actor_kind"] == "admin"
    assert updated["actor"] == person(admin)
    assert updated["reason"] == "admin_edit"
    assert updated["trip_id"] == str(group.trip_id)
    assert (updated["application_id"], updated["transfer_id"]) == (None, None)
    assert updated["details"]["changed_fields"] == ["estimated_arrival"]


async def test_dissolved_transfer_has_actor_but_no_subject(
    api_client: AsyncClient, event: Event, group: Group
) -> None:
    items = items_of(await get_history(api_client, event.id))

    dissolved = only(items, "transfer_dissolved")
    assert dissolved["actor"] == person(group.member)
    assert dissolved["subject"] is None
    assert dissolved["reason"] == "member_left"


async def test_deleted_profiles_give_null_persons(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    gone = await make_user(db_session, first_name="Gone")
    add_record(
        db_session,
        event,
        action=AuditAction.STATUS_CHANGED,
        reason=AuditReason.GO_SOLO,
        actor_kind=ActorKind.PARTICIPANT,
        actor_user_id=gone.id,
        subject_user_id=gone.id,
    )
    await db_session.flush()
    # FK ON DELETE SET NULL: запись остаётся, пользователь в ней пропадает
    await db_session.execute(delete(User).where(User.id == gone.id))

    (entry,) = items_of(await get_history(api_client, event.id))

    assert entry["actor_kind"] == "participant"
    assert entry["actor"] is None
    assert entry["subject"] is None


async def test_no_phone_or_username_in_response(
    api_client: AsyncClient, event: Event, group: Group, admin: User
) -> None:
    response = await get_history(api_client, event.id)

    def walk(node: Any) -> set[str]:
        if isinstance(node, dict):
            return set(node) | {key for value in node.values() for key in walk(value)}
        if isinstance(node, list):
            return {key for value in node for key in walk(value)}
        return set()

    assert not walk(response.json()) & {"phone", "username", "photo_url"}
    for entry in response.json()["items"]:
        for who in (entry["actor"], entry["subject"]):
            assert who is None or set(who) == {"user_id", "first_name", "last_name"}
    for someone in (group.member, group.mate, admin):
        for secret in (someone.phone, someone.username):
            assert secret
            assert secret not in response.text


async def test_other_group_entries_hidden(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, group: Group
) -> None:
    before = (await get_history(api_client, event.id)).json()
    other = await make_event(db_session)
    await join(db_session, other, 103)

    await apply(api_client, db_session, other, 103)

    assert len(await audit_rows(db_session, other.id)) == 1
    assert (await get_history(api_client, event.id)).json() == before
