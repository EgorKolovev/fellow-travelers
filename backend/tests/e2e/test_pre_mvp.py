"""Сквозная проверка pre-MVP (docs/Capabilities_Poputchiki.md, «Проверка pre-MVP», шаги 1–6).

Всё идёт через HTTP API; телефон участники передают через сервис бота `save_phone`,
как бот после получения контакта. Каждый ответ проверяется по контракту.
"""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.e2e.helpers import (
    ADMIN,
    ALICE,
    BORIS,
    DESTINATION,
    DIMA,
    ERIK,
    GLEB,
    IGOR,
    INSTRUCTION,
    PICKUP,
    STRANGER,
    VERA,
    act,
    add_trip,
    admin_participants,
    admin_transfers,
    apply,
    by_name,
    call,
    create_event,
    join,
    mark,
    member_names,
    my_application,
    my_trip,
    share_phone,
)
from tests.helpers.audit_replay import audit_rows
from tests.helpers.invariants import assert_invariants

# ---------------------------------------------------------------- сценарий


async def test_pre_mvp_full_scenario(api_client: AsyncClient, db_session: AsyncSession) -> None:
    c, s = api_client, db_session

    # Шаг 1. Админ создаёт группу: адреса, текстовая инструкция; берёт приглашение.
    event_id, code = await create_event(c, "Конференция", pickup_point=PICKUP)

    # Шаг 1. Рейсы вручную: два в SVO с разницей 10 минут, один в DME, один в SVO на 3 часа позже.
    trip_a = await add_trip(c, event_id, "SVO", "2026-11-12T10:00:00", "SU 100")
    trip_b = await add_trip(c, event_id, "SVO", "2026-11-12T10:10:00", "SU 101")
    trip_v = await add_trip(c, event_id, "DME", "2026-11-12T10:00:00", "S7 200")
    trip_g = await add_trip(c, event_id, "SVO", "2026-11-12T13:00:00", "SU 300")
    trips = await call(c, "GET", "/events/{event_id}/trips", ADMIN, expect=200, event_id=event_id)
    assert len(trips.json()) == 4

    # Шаг 2. Участники передают телефон боту, открывают приглашение, вступают, видят группу.
    # Дима телефон пока не передаёт: превью доступно, вступить нельзя.
    for who in (ALICE, BORIS, VERA, GLEB):
        await join(c, s, who, code)
    await call(c, "GET", "/invites/{code}", DIMA, expect=200, code=code.lower())
    denied = await call(c, "POST", "/invites/{code}/join", DIMA, expect=403, code=code.lower())
    assert denied.json()["error"]["code"] == "PHONE_REQUIRED"
    preview = await call(c, "GET", "/invites/{code}", DIMA, expect=200, code=code)
    assert preview.json()["already_member"] is False
    assert (await call(c, "GET", "/me", DIMA, expect=200)).json()["has_phone"] is False

    # Шаг 2. После передачи телефона боту Дима вступает.
    await share_phone(s, DIMA)
    me = (await call(c, "GET", "/me", DIMA, expect=200)).json()
    assert (me["has_phone"], me["phone"]) == (True, DIMA.phone)
    joined = await call(c, "POST", "/invites/{code}/join", DIMA, expect=201, code=code.lower())
    assert joined.json()["id"] == event_id
    for who in (ALICE, BORIS, VERA, GLEB, DIMA):
        events = (await call(c, "GET", "/me/events", who, expect=200)).json()
        assert [(e["id"], e["is_admin"], e["is_participant"]) for e in events] == [
            (event_id, False, True)
        ]
        assert events[0]["my_application_status"] is None
    await call(c, "GET", "/events/{event_id}/my-application", DIMA, expect=404, event_id=event_id)

    # Шаг 3. А (SVO 10:00, ждёт 15) и Б (SVO 10:10, ждёт 0) собираются в одну пару.
    first = await apply(c, s, event_id, ALICE, trip_a, wait=15)
    assert first.json()["status"] == "searching"
    second = await apply(c, s, event_id, BORIS, trip_b, wait=0)
    assert second.json()["status"] == "assigned"
    pair_id = second.json()["transfer_id"]
    assert pair_id is not None

    # Шаг 3. В (DME) остаётся в поиске: другой аэропорт.
    vera = await apply(c, s, event_id, VERA, trip_v, wait=15)
    assert vera.json()["status"] == "searching"

    # Шаг 3. Г (SVO, +3 ч) остаётся в поиске.
    gleb = await apply(c, s, event_id, GLEB, trip_g, wait=15, baggage=1)
    assert gleb.json()["status"] == "searching"

    # Шаг 3. Д со спутником и 2 местами багажа на рейс Г: по ожиданию с Г совместим, пассажиров
    # 1 + 2 = 3 (влезают), но багаж 1 + 2 = 3 > 2 — вместе не собираются.
    dima = await apply(c, s, event_id, DIMA, trip_g, wait=15, companion=True, baggage=2)
    assert dima.json()["status"] == "searching"
    assert dima.json()["passengers"] == 2
    assert dima.json()["transfer_id"] is None
    assert (await my_trip(c, event_id, GLEB))["transfer"] is None

    # Шаг 2. «Повторный вход»: списки и заявка сохранились.
    events = (await call(c, "GET", "/me/events", ALICE, expect=200)).json()
    assert events[0]["my_application_status"] == "assigned"
    again = await my_application(c, event_id, ALICE)
    assert (again["status"], again["transfer_id"]) == ("assigned", pair_id)
    assert again["trip"]["id"] == trip_a
    assert again["max_wait_minutes"] == 15

    # Шаг 4. А и Б видят друг друга (имена, телефоны), инструкцию и taxi-точки.
    for viewer, other in ((ALICE, BORIS), (BORIS, ALICE)):
        trip = await my_trip(c, event_id, viewer)
        assert trip["event"]["meeting_instruction"] == INSTRUCTION
        assert trip["taxi"]["from"] == PICKUP
        assert trip["taxi"]["to"] == DESTINATION
        transfer = trip["transfer"]
        assert transfer["id"] == pair_id
        assert transfer["status"] == "active"
        assert transfer["passengers_total"] == 2
        assert member_names(transfer) == ["Алиса", "Борис"]
        (mine,) = [m for m in transfer["members"] if m["is_me"]]
        (theirs,) = [m for m in transfer["members"] if not m["is_me"]]
        assert mine["contact"]["first_name"] == viewer.name
        assert theirs["contact"]["first_name"] == other.name
        assert theirs["contact"]["phone"] == other.phone

    # Шаг 4. В не видит контактов А и Б.
    vera_trip = await call(
        c, "GET", "/events/{event_id}/my-trip", VERA, expect=200, event_id=event_id
    )
    assert vera_trip.json()["transfer"] is None
    for hidden in (ALICE, BORIS):
        assert hidden.phone not in vera_trip.text
        assert hidden.name not in vera_trip.text

    # Шаг 4. Админ видит всех; спутник считается за двоих; видит пару.
    participants = await admin_participants(c, event_id)
    assert participants["counters"] == {
        "expected": 6,
        "searching": 4,
        "assigned": 2,
        "solo": 0,
        "at_meeting_point": 0,
        "departed": 0,
    }
    people = by_name(participants)
    assert set(people) == {"Алиса", "Борис", "Вера", "Глеб", "Дима"}
    assert people["Дима"]["application"]["passengers"] == 2
    assert people["Алиса"]["application"]["transfer_id"] == pair_id
    assert people["Вера"]["contact"]["phone"] == VERA.phone
    transfers = await admin_transfers(c, event_id)
    assert [t["id"] for t in transfers] == [pair_id]
    assert member_names(transfers[0]) == ["Алиса", "Борис"]

    # Шаг 5. А: «Я на месте», затем «Уехал».
    on_place = await mark(c, s, event_id, ALICE, at_meeting_point=True)
    assert on_place.json()["at_meeting_point"] is True
    left = await mark(c, s, event_id, ALICE, departed=True)
    assert left.json()["departed_at"] is not None

    # Шаг 5. Б видит отметки А после обновления экрана.
    (alice_for_boris,) = [
        m for m in (await my_trip(c, event_id, BORIS))["transfer"]["members"] if not m["is_me"]
    ]
    assert alice_for_boris["at_meeting_point"] is True
    assert alice_for_boris["departed_at"] == left.json()["departed_at"]

    # Шаг 5. Админ тоже.
    participants = await admin_participants(c, event_id)
    assert participants["counters"]["at_meeting_point"] == 1
    assert participants["counters"]["departed"] == 1
    assert by_name(participants)["Алиса"]["application"]["departed_at"] is not None
    (alice_for_admin,) = [
        m
        for m in (await admin_transfers(c, event_id))[0]["members"]
        if m["contact"]["first_name"] == "Алиса"
    ]
    assert alice_for_admin["at_meeting_point"] is True
    assert alice_for_admin["departed_at"] is not None

    # Шаг 5. Уехавший исключён из подбора: Вера (DME, в поиске) уезжает, и новая совместимая
    # заявка Эрика на тот же рейс с ней не собирается.
    await mark(c, s, event_id, VERA, departed=True)
    await join(c, s, ERIK, code)
    erik = await apply(c, s, event_id, ERIK, trip_v, wait=15)
    assert (erik.json()["status"], erik.json()["transfer_id"]) == ("searching", None)
    vera_app = await my_application(c, event_id, VERA)
    assert (vera_app["status"], vera_app["transfer_id"]) == ("searching", None)

    # Шаг 6. Б выходит из трансфера («Еду самостоятельно»): пара расформировывается.
    # Алиса уже уехала, поэтому остаётся solo и в поиск не возвращается.
    solo = await act(c, s, event_id, BORIS, "go-solo")
    assert (solo.json()["status"], solo.json()["transfer_id"]) == ("solo", None)
    alice_app = await my_application(c, event_id, ALICE)
    assert (alice_app["status"], alice_app["transfer_id"]) == ("solo", None)
    assert alice_app["departed_at"] is not None
    assert (await my_trip(c, event_id, ALICE))["transfer"] is None
    assert (await my_trip(c, event_id, BORIS))["transfer"] is None
    assert await admin_transfers(c, event_id) == []
    people = by_name(await admin_participants(c, event_id))
    assert people["Борис"]["application"]["status"] == "solo"
    assert people["Алиса"]["application"]["status"] == "solo"
    # После выхода Б заполнение ничего не нашло: Глеб и Дима несовместимы по багажу, Эрик на рейсе
    # в DME один (Вера там уже уехала). Все трое по-прежнему ищут и не собраны.
    assert people["Глеб"]["application"]["status"] == "searching"
    assert people["Дима"]["application"]["status"] == "searching"
    assert people["Эрик"]["application"]["status"] == "searching"

    # Шаг 7. Посторонний не видит группу.
    await share_phone(s, STRANGER)
    await call(c, "GET", "/events/{event_id}", STRANGER, expect=404, event_id=event_id)
    await call(c, "GET", "/events/{event_id}/my-trip", STRANGER, expect=404, event_id=event_id)
    for admin_path in ("participants", "transfers"):
        await call(
            c,
            "GET",
            f"/events/{{event_id}}/admin/{admin_path}",
            STRANGER,
            expect=404,
            event_id=event_id,
        )
    assert (await call(c, "GET", "/me/events", STRANGER, expect=200)).json() == []

    await assert_invariants(s, uuid.UUID(event_id))

    # История группы: что произошло, в каком порядке и по какой причине.
    history = await audit_rows(s, uuid.UUID(event_id))
    assert [(row.action, row.reason, row.actor_kind) for row in history] == [
        ("application_submitted", None, "participant"),  # А
        ("application_submitted", None, "participant"),  # Б
        ("transfer_created", "auto_match", "system"),  # пара А + Б
        ("application_submitted", None, "participant"),  # В
        ("application_submitted", None, "participant"),  # Г
        ("application_submitted", None, "participant"),  # Д
        ("marks_changed", None, "participant"),  # А: на месте
        ("marks_changed", None, "participant"),  # А: уехал
        ("marks_changed", None, "participant"),  # В: уехал
        ("application_submitted", None, "participant"),  # Эрик
        ("transfer_left", "go_solo", "participant"),  # Б вышел
        ("transfer_left", "member_left", "participant"),  # А уехал, остаётся solo
        ("transfer_dissolved", "member_left", "participant"),
    ]
    assert history[-3].subject_user_id != history[-2].subject_user_id
    assert history[-3].actor_user_id == history[-2].actor_user_id == history[-1].actor_user_id
    assert history[-2].details == {"from_status": "assigned", "to_status": "solo"}


async def test_pre_mvp_triple_is_assembled_and_refilled_through_api(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Шаг 6 для трансфера из трёх: третий дополняет пару, после выхода одного двое остаются
    вместе, а освободившееся место занимает новая заявка (при выходе — из тех, кто уже ждёт)."""
    c, s = api_client, db_session
    event_id, code = await create_event(c, "Тройка")
    trio = (ALICE, BORIS, VERA)
    trips = [
        await add_trip(c, event_id, "SVO", f"2026-11-12T10:0{i}:00", f"SU {i}") for i in range(3)
    ]
    for who in (*trio, IGOR, ERIK):
        await join(c, s, who, code)

    # А и Б собираются в пару, В дополняет её до тройки: трансфер тот же, а не новый.
    first = await apply(c, s, event_id, ALICE, trips[0])
    assert first.json()["status"] == "searching"
    pair = await apply(c, s, event_id, BORIS, trips[1])
    assert pair.json()["status"] == "assigned"
    transfer_id = pair.json()["transfer_id"]
    third = await apply(c, s, event_id, VERA, trips[2])
    assert (third.json()["status"], third.json()["transfer_id"]) == ("assigned", transfer_id)
    for who in trio:
        view = (await my_trip(c, event_id, who))["transfer"]
        assert view["id"] == transfer_id
        assert view["passengers_total"] == 3
        assert member_names(view) == ["Алиса", "Борис", "Вера"]

    # Борис выходит.
    solo = await act(c, s, event_id, BORIS, "go-solo")
    assert solo.json()["status"] == "solo"

    # Оставшиеся двое по-прежнему вместе и видят изменившийся состав.
    for who in (ALICE, VERA):
        view = await my_trip(c, event_id, who)
        assert view["application"]["status"] == "assigned"
        assert view["transfer"]["id"] == transfer_id
        assert member_names(view["transfer"]) == ["Алиса", "Вера"]
        assert view["transfer"]["passengers_total"] == 2
    assert (await my_trip(c, event_id, BORIS))["transfer"] is None
    transfers = await admin_transfers(c, event_id)
    assert [t["id"] for t in transfers] == [transfer_id]
    assert member_names(transfers[0]) == ["Алиса", "Вера"]

    # Место свободно: новая совместимая заявка Игоря дополняет пару, трансфер снова полный.
    late = await apply(c, s, event_id, IGOR, trips[0])
    assert (late.json()["status"], late.json()["transfer_id"]) == ("assigned", transfer_id)
    transfers = await admin_transfers(c, event_id)
    assert member_names(transfers[0]) == ["Алиса", "Вера", "Игорь"]

    # Эрик приходит в полную машину и ждёт; когда Алиса выходит, место достаётся ему.
    waiting = await apply(c, s, event_id, ERIK, trips[1])
    assert (waiting.json()["status"], waiting.json()["transfer_id"]) == ("searching", None)
    left = await act(c, s, event_id, ALICE, "cancel")
    assert (left.json()["status"], left.json()["transfer_id"]) == ("cancelled", None)
    erik = await my_application(c, event_id, ERIK)
    assert (erik["status"], erik["transfer_id"]) == ("assigned", transfer_id)
    transfers = await admin_transfers(c, event_id)
    assert [t["id"] for t in transfers] == [transfer_id]
    assert member_names(transfers[0]) == ["Вера", "Игорь", "Эрик"]
    await assert_invariants(s, uuid.UUID(event_id))

    # В истории: сборка, дополнения, выходы и причины посадок; составы восстанавливаются.
    history = await audit_rows(s, uuid.UUID(event_id))
    assert [(row.action, row.reason, row.actor_kind) for row in history] == [
        ("application_submitted", None, "participant"),  # А
        ("application_submitted", None, "participant"),  # Б
        ("transfer_created", "auto_match", "system"),  # пара А + Б
        ("application_submitted", None, "participant"),  # В
        ("transfer_joined", "auto_match", "system"),  # В дополняет пару
        ("transfer_left", "go_solo", "participant"),  # Б вышел, двое остались
        ("application_submitted", None, "participant"),  # Игорь
        ("transfer_joined", "auto_match", "system"),  # Игорь дополняет пару
        ("application_submitted", None, "participant"),  # Эрик
        ("transfer_left", "cancel", "participant"),  # А отменила
        ("transfer_joined", "auto_fill", "system"),  # Эрик занимает её место
    ]
