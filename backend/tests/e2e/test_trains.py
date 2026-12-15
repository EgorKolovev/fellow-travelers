"""Сквозные сценарии с поездами: ручные рейсы, вокзалы, подбор и поставщик."""

import uuid
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditAction, AuditReason, TransportMode, TripStatus
from app.providers import TripInfo
from app.services import trips_provider
from app.services.jobs import JobOutcome, process_next
from tests.e2e.helpers import (
    ADMIN,
    ALICE,
    BORIS,
    DIMA,
    add_train,
    admin_transfers,
    apply,
    call,
    create_event,
    join,
    member_names,
    my_application,
    my_trip,
    station_id,
)
from tests.e2e.mvp_helpers import FakeProvider, board, save_provider
from tests.helpers.audit_replay import audit_rows
from tests.helpers.invariants import assert_invariants
from tests.helpers.jobs import job_count, shared_session_factory

PROVIDER_TRAIN = TripInfo(
    provider_ref="train-ref",
    mode=TransportMode.TRAIN,
    number="038А",
    departure_code="s2006004",
    arrival_code="s9602494",
    scheduled_departure=datetime(2026, 11, 12, 5, 0, tzinfo=UTC),
    scheduled_arrival=datetime(2026, 11, 12, 9, 0, tzinfo=UTC),
    estimated_arrival=None,
    status=TripStatus.SCHEDULED,
)


async def test_train_manual_scenario_and_worker_reconcile(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    c, s = api_client, db_session
    event_id, code = await create_event(c, "Поезда")
    event_pk = uuid.UUID(event_id)
    for who in (ALICE, BORIS, DIMA):
        await join(c, s, who, code)

    early = await add_train(
        c,
        event_id,
        "001а",
        departure_at="2026-11-12T07:00:00",
        arrival_at="2026-11-12T10:00:00",
    )
    late = await add_train(
        c,
        event_id,
        "002A",
        departure_at="2026-11-12T07:10:00",
        arrival_at="2026-11-12T10:10:00",
    )

    assert (early["mode"], early["number"], early["source"]) == ("train", "001А", "manual")
    assert early["departure_location"]["code"] == "MOW-LEN"
    assert early["departure_location"]["kind"] == "station"
    assert early["arrival_location"]["code"] == "SPB-MOS"
    assert early["arrival_location"]["kind"] == "station"
    assert early["scheduled_departure"] == "2026-11-12T07:00:00+03:00"
    assert early["scheduled_arrival"] == "2026-11-12T10:00:00+03:00"
    assert (late["mode"], late["number"]) == ("train", "002А")
    trips = await call(c, "GET", "/events/{event_id}/trips", ADMIN, expect=200, event_id=event_id)
    assert [trip["id"] for trip in trips.json()] == [early["id"], late["id"]]

    alice = await apply(c, s, event_id, ALICE, early["id"], wait=15)
    assert alice.json()["status"] == "searching"
    boris = await apply(c, s, event_id, BORIS, early["id"], wait=15)
    assert boris.json()["status"] == "assigned"
    pair_id = boris.json()["transfer_id"]
    assert pair_id is not None
    dima = await apply(c, s, event_id, DIMA, late["id"], wait=0)
    assert (dima.json()["status"], dima.json()["transfer_id"]) == ("assigned", pair_id)

    alice_trip = await my_trip(c, event_id, ALICE)
    assert alice_trip["application"]["trip"]["mode"] == "train"
    assert alice_trip["application"]["trip"]["number"] == "001А"
    transfer = alice_trip["transfer"]
    assert transfer["id"] == pair_id
    assert transfer["passengers_total"] == 3
    assert member_names(transfer) == ["Алиса", "Борис", "Дима"]
    assert all(member["trip_mode"] == "train" for member in transfer["members"])
    assert {member["trip_number"] for member in transfer["members"]} == {"001А", "002А"}

    data = await board(c, event_id)
    assert data["counters"] == {
        "expected": 3,
        "searching": 0,
        "assigned": 3,
        "solo": 0,
        "at_meeting_point": 0,
        "departed": 0,
    }
    by_trip = {row["trip"]["id"]: row for row in data["trips"]}
    assert set(by_trip) == {early["id"], late["id"]}
    assert by_trip[early["id"]]["people"] == 2
    assert by_trip[late["id"]]["people"] == 1
    assert {row["trip"]["mode"] for row in data["trips"]} == {"train"}

    patched = await call(
        c,
        "PATCH",
        "/trips/{trip_id}",
        ADMIN,
        expect=200,
        json={"estimated_arrival": "2026-11-12T10:40:00"},
        trip_id=late["id"],
    )
    assert patched.json()["estimated_arrival"] == "2026-11-12T10:40:00+03:00"
    assert patched.json()["effective_arrival"] == "2026-11-12T10:40:00+03:00"

    factory = shared_session_factory(s)
    assert await job_count(s) == 1
    assert await process_next(factory) == JobOutcome.DONE
    assert await process_next(factory) is None

    dima_after = await my_application(c, event_id, DIMA)
    assert (dima_after["status"], dima_after["transfer_id"]) == ("searching", None)
    for who in (ALICE, BORIS):
        app = await my_application(c, event_id, who)
        assert (app["status"], app["transfer_id"]) == ("assigned", pair_id)
    transfers = await admin_transfers(c, event_id)
    assert [t["id"] for t in transfers] == [pair_id]
    assert member_names(transfers[0]) == ["Алиса", "Борис"]
    assert all(member["trip_mode"] == "train" for member in transfers[0]["members"])
    assert (await my_trip(c, event_id, DIMA))["transfer"] is None
    await assert_invariants(s, event_pk)

    history = await audit_rows(s, event_pk)
    (trip_updated,) = [row for row in history if row.action == AuditAction.TRIP_UPDATED]
    assert (trip_updated.reason, trip_updated.trip_id) == (
        AuditReason.ADMIN_EDIT,
        uuid.UUID(late["id"]),
    )
    assert trip_updated.details["changed_fields"] == ["estimated_arrival"]
    (left,) = [row for row in history if row.action == AuditAction.TRANSFER_LEFT]
    assert left.reason == AuditReason.INCOMPATIBLE_AFTER_CHANGE
    assert left.trip_id == uuid.UUID(late["id"])


async def test_train_provider_search_save_and_matching(
    api_client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c, s = api_client, db_session
    provider = FakeProvider([PROVIDER_TRAIN])
    monkeypatch.setattr(trips_provider, "get_provider", lambda: provider)
    event_id, code = await create_event(c, "Поезд поставщика")
    for who in (ALICE, BORIS):
        await join(c, s, who, code)

    preview_response = await call(
        c,
        "GET",
        "/events/{event_id}/trips/search",
        ADMIN,
        expect=200,
        params={
            "mode": "train",
            "departure_location_id": await station_id(c, "MOW-LEN"),
            "arrival_location_id": await station_id(c, "SPB-MOS"),
            "date": "2026-11-12",
            "number": "038a",
        },
        event_id=event_id,
    )
    preview = preview_response.json()
    assert len(preview) == 1
    item = preview[0]
    assert item["provider_ref"] == "train-ref"
    assert (item["mode"], item["number"], item["source"]) == ("train", "038А", "provider")
    assert item["departure_location"]["code"] == "MOW-LEN"
    assert item["arrival_location"]["code"] == "SPB-MOS"
    assert item["scheduled_departure"] == "2026-11-12T08:00:00+03:00"
    assert item["scheduled_arrival"] == "2026-11-12T12:00:00+03:00"
    assert item["estimated_arrival"] is None
    assert item["status"] == "scheduled"
    empty = await call(c, "GET", "/events/{event_id}/trips", ADMIN, expect=200, event_id=event_id)
    assert empty.json() == []

    saved = await save_provider(c, event_id, item)
    assert (saved["mode"], saved["number"], saved["source"]) == ("train", "038А", "provider")
    assert saved["departure_location"]["kind"] == "station"
    assert saved["arrival_location"]["kind"] == "station"
    assert saved["scheduled_departure"] == item["scheduled_departure"]
    assert saved["scheduled_arrival"] == item["scheduled_arrival"]
    repeated = await save_provider(c, event_id, item)
    assert repeated["id"] == saved["id"]
    trips = await call(c, "GET", "/events/{event_id}/trips", ADMIN, expect=200, event_id=event_id)
    assert [trip["id"] for trip in trips.json()] == [saved["id"]]

    first = await apply(c, s, event_id, ALICE, saved["id"], wait=15)
    assert first.json()["status"] == "searching"
    second = await apply(c, s, event_id, BORIS, saved["id"], wait=15)
    assert second.json()["status"] == "assigned"
    pair_id = second.json()["transfer_id"]
    assert pair_id is not None
    for who in (ALICE, BORIS):
        view = await my_trip(c, event_id, who)
        assert view["application"]["status"] == "assigned"
        assert view["application"]["trip"]["mode"] == "train"
        assert view["application"]["trip"]["source"] == "provider"
        assert view["transfer"]["id"] == pair_id
        assert member_names(view["transfer"]) == ["Алиса", "Борис"]
        assert {member["trip_mode"] for member in view["transfer"]["members"]} == {"train"}
    transfers = await admin_transfers(c, event_id)
    assert [t["id"] for t in transfers] == [pair_id]
    await assert_invariants(s, uuid.UUID(event_id))
