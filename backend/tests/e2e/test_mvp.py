"""Сквозной сценарий MVP (план от 2026-12-04, задача T10): один большой тест от поиска рейсов
у поставщика до удаления группы по правилу хранения.

Стиль `test_pre_mvp.py`: хелперы (`call`, `join`, `apply`, `mark`, `act`, ...) импортируются
оттуда, каждый ответ проверяется по контракту, после мутаций — инварианты БД. Поставщик
рейсов подменяется фейком через `services.trips_provider.get_provider`, бот — фейк с тем же
`send_message`; воркер вызывается напрямую: `poll_due_trips`, `process_next`,
`process_next_notification` и `delete_expired_events` — на `shared_session_factory`.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    ActorKind,
    Application,
    AuditAction,
    AuditReason,
    JobStatus,
    Notification,
    NotifyKind,
    Trip,
)
from app.services import trips_provider
from app.services.jobs import JobOutcome, process_next
from app.services.notifications import process_next_notification
from app.services.retention import delete_expired_events
from app.services.trips_provider import poll_due_trips, reset_poll_budget
from tests.e2e.helpers import (
    ADMIN,
    ALICE,
    BORIS,
    DESTINATION,
    DIMA,
    GLEB,
    VERA,
    act,
    admin_transfers,
    apply,
    call,
    create_event,
    join,
    mark,
    member_names,
    my_application,
    my_trip,
)
from tests.e2e.mvp_helpers import (
    ARRIVE_F2,
    DELAYED_F2,
    F1,
    F2,
    FLATE,
    NEW_INSTRUCTION,
    POLL_NOW,
    POLL_UPDATED_AT,
    TRACKING_ID,
    FakeProvider,
    RecordingBot,
    board,
    flight,
    save_provider,
    search_provider,
)
from tests.helpers.audit_replay import audit_rows
from tests.helpers.invariants import assert_invariants
from tests.helpers.jobs import job_count, shared_session_factory

# ---------------------------------------------------------------- сценарий


async def test_mvp_full_scenario(
    api_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MVP от начала до конца: поиск рейсов у поставщика, сохранение выбранных в группу,
    подбор и правки заявок, отметки, уведомления через фейкового бота, опрос задержанного
    рейса с пересчётом, ручные составы, ссылка такси и удаление группы по правилу хранения."""
    c, s = api_client, db_session

    # Подготовка: ключ Яндекс Go в окружении (настройки кешируются — чистим до запросов)
    # и фейковый поставщик расписаний вместо Яндекс.Расписаний.
    monkeypatch.setenv("YANDEX_GO_TRACKING_ID", TRACKING_ID)
    get_settings.cache_clear()
    provider = FakeProvider([F1, F2])
    monkeypatch.setattr(trips_provider, "get_provider", lambda: provider)

    # Шаг 1. Группа с координатами и приглашением; А, Б, В, Г вступают (телефон — боту).
    event_id, code = await create_event(c, "MVP")
    event_pk = uuid.UUID(event_id)
    for who in (ALICE, BORIS, VERA, GLEB):
        await join(c, s, who, code)

    # Шаг 2. Поиск «SU 1234» у поставщика: расписание — только превью, в группе пусто.
    preview = await search_provider(c, event_id)
    assert [trip["number"] for trip in preview] == ["SU1234", "SU1234"]
    assert preview[0]["departure_location"]["code"] == "LED"
    assert preview[0]["arrival_location"]["code"] == "SVO"
    assert preview[0]["source"] == "provider"
    assert preview[0]["status"] == "scheduled"
    assert preview[0]["estimated_arrival"] is None
    empty = await call(c, "GET", "/events/{event_id}/trips", ADMIN, expect=200, event_id=event_id)
    assert empty.json() == []

    # Шаг 2. Сохранение выбранных рейсов: оба в группе, source=provider, без задержки.
    saved1 = await save_provider(c, event_id, preview[0])
    saved2 = await save_provider(c, event_id, preview[1])
    f1_id, f2_id = saved1["id"], saved2["id"]
    assert f1_id != f2_id
    for saved in (saved1, saved2):
        assert saved["number"] == "SU1234"
        assert saved["departure_location"]["code"] == "LED"
        assert saved["arrival_location"]["code"] == "SVO"
        assert saved["source"] == "provider"
        assert saved["status"] == "scheduled"
        assert saved["estimated_arrival"] is None
    trips = await call(c, "GET", "/events/{event_id}/trips", ADMIN, expect=200, event_id=event_id)
    assert [trip["id"] for trip in trips.json()] == [f1_id, f2_id]

    # Шаг 2. Повторный поиск и сохранение: те же два рейса этого номера, без дублей.
    again = await search_provider(c, event_id)
    assert [trip["provider_ref"] for trip in again] == ["f1", "f2"]
    again_saved = [await save_provider(c, event_id, trip) for trip in again]
    assert [trip["id"] for trip in again_saved] == [f1_id, f2_id]
    trips = await call(c, "GET", "/events/{event_id}/trips", ADMIN, expect=200, event_id=event_id)
    assert [trip["id"] for trip in trips.json()] == [f1_id, f2_id]

    # Шаг 3. А (f1, ждёт 15, багаж 1) и Б (f2, ждёт 0, багаж 1) собираются в пару;
    # В со спутником и 2 багажом не влезает (пассажиров 4 > 3, багаж 1 + 2 = 3 > 2).
    alice = await apply(c, s, event_id, ALICE, f1_id, wait=15, baggage=1)
    assert alice.json()["status"] == "searching"
    boris = await apply(c, s, event_id, BORIS, f2_id, wait=0, baggage=1)
    assert boris.json()["status"] == "assigned"
    pair_id = boris.json()["transfer_id"]
    assert pair_id is not None
    vera = await apply(c, s, event_id, VERA, f1_id, wait=15, companion=True, baggage=2)
    assert (vera.json()["status"], vera.json()["transfer_id"]) == ("searching", None)

    # Шаг 4. Табло: счётчики и «ожидаемые люди» по рейсам; админ видит пару.
    # Люди, а не заявки: searching = Вера со спутником (2), assigned = пара А + Б.
    data = await board(c, event_id)
    assert data["counters"] == {
        "expected": 4,
        "searching": 2,
        "assigned": 2,
        "solo": 0,
        "at_meeting_point": 0,
        "departed": 0,
    }
    by_trip = {row["trip"]["id"]: row for row in data["trips"]}
    assert set(by_trip) == {f1_id, f2_id}
    assert by_trip[f1_id]["people"] == 3  # Алиса + Вера со спутником
    assert set(by_trip[f1_id]["application_ids"]) == {alice.json()["id"], vera.json()["id"]}
    assert by_trip[f2_id]["people"] == 1
    transfers = await admin_transfers(c, event_id)
    assert [t["id"] for t in transfers] == [pair_id]
    assert member_names(transfers[0]) == ["Алиса", "Борис"]

    # Шаг 5. Поставщик отдаёт и поздний рейс; поиск показывает третье превью, сохраняем его
    # без дублей соседних.
    provider.flights.append(FLATE)
    with_late = await search_provider(c, event_id)
    assert len(with_late) == 3
    (late_preview,) = [trip for trip in with_late if trip["provider_ref"] == FLATE.provider_ref]
    flate_id = (await save_provider(c, event_id, late_preview))["id"]
    trips = await call(c, "GET", "/events/{event_id}/trips", ADMIN, expect=200, event_id=event_id)
    assert {trip["id"] for trip in trips.json()} == {f1_id, f2_id, flate_id}

    # Шаг 6. Совместимая правка назначенной: Б переходит на f1 (оба 10:00) и остаётся в паре.
    boris_f1 = await apply(c, s, event_id, BORIS, f1_id, wait=15, baggage=1, expect=200)
    assert (boris_f1.json()["status"], boris_f1.json()["transfer_id"]) == ("assigned", pair_id)
    alice_view = await my_trip(c, event_id, ALICE)
    (boris_member,) = [m for m in alice_view["transfer"]["members"] if not m["is_me"]]
    assert boris_member["application_id"] == boris.json()["id"]
    # у попутчика теперь рейс f1 (13:00 по местному), а не f2 (13:10)
    assert boris_member["effective_arrival"] == "2026-11-12T13:00:00+03:00"

    # Обычная правка заявки в поиске: В переходит на поздний рейс и остаётся в поиске
    # (с тройкой не влезает ни по пассажирам, ни по багажу, а соседей у неё нет).
    vera_late = await apply(
        c, s, event_id, VERA, flate_id, wait=15, companion=True, baggage=2, expect=200
    )
    assert (vera_late.json()["status"], vera_late.json()["transfer_id"]) == ("searching", None)

    # Г (f2, 10:10, ждёт 15) дополняет пару А + Б до тройки.
    gleb = await apply(c, s, event_id, GLEB, f2_id, wait=15)
    assert (gleb.json()["status"], gleb.json()["transfer_id"]) == ("assigned", pair_id)
    transfers = await admin_transfers(c, event_id)
    assert member_names(transfers[0]) == ["Алиса", "Борис", "Глеб"]

    # Несовместимая правка назначенной: Б на поздний рейс — выходит в поиск, А и Г остаются.
    boris_late = await apply(c, s, event_id, BORIS, flate_id, wait=15, baggage=1, expect=200)
    assert (boris_late.json()["status"], boris_late.json()["transfer_id"]) == ("searching", None)
    for who in (ALICE, GLEB):
        app = await my_application(c, event_id, who)
        assert (app["status"], app["transfer_id"]) == ("assigned", pair_id)
    transfers = await admin_transfers(c, event_id)
    assert member_names(transfers[0]) == ["Алиса", "Глеб"]

    # «Уехал» и исправление отметки: Г возвращается в тот же трансфер (совместим с А).
    gone = await mark(c, s, event_id, GLEB, departed=True)
    assert gone.json()["departed_at"] is not None
    back = await mark(c, s, event_id, GLEB, departed=False)
    assert back.json()["departed_at"] is None
    assert (back.json()["status"], back.json()["transfer_id"]) == ("assigned", pair_id)

    # Б возвращается с позднего рейса на f1: совместимая правка заявки в поиске сажает его
    # в тот же трансфер — к опросу рейса группа едет тройкой А + Б + Г.
    boris_back = await apply(c, s, event_id, BORIS, f1_id, wait=15, baggage=1, expect=200)
    assert (boris_back.json()["status"], boris_back.json()["transfer_id"]) == (
        "assigned",
        pair_id,
    )
    transfers = await admin_transfers(c, event_id)
    assert member_names(transfers[0]) == ["Алиса", "Борис", "Глеб"]

    # Шаг 7. Смена точек группы — уведомление; воркер-дренаж доставляет всем участникам и
    # админу, админ-копия — с кнопкой управления; очередь пуста.
    patched = await call(
        c,
        "PATCH",
        "/events/{event_id}",
        ADMIN,
        expect=200,
        json={"meeting_instruction": NEW_INSTRUCTION},
        event_id=event_id,
    )
    assert patched.json()["meeting_instruction"] == NEW_INSTRUCTION
    factory = shared_session_factory(s)
    bot = RecordingBot()
    drained = 0
    while await process_next_notification(factory, bot):
        drained += 1
    assert drained == 2  # transfers_changed (сборки и выходы шагов 3–6) и event_points_changed
    count = await s.scalar(select(func.count()).select_from(Notification))
    assert count == 0
    assert {chat_id for chat_id, _, _ in bot.sent} == {
        person.telegram_id for person in (ADMIN, ALICE, BORIS, VERA, GLEB)
    }
    assert len(bot.sent) == 10  # по 5 адресатов на каждое из двух уведомлений
    (last_chat_id, _, last_url) = bot.sent[-1]
    assert last_chat_id == ADMIN.telegram_id  # админ вне состава — копия с кнопкой управления
    assert last_url.endswith(f"startapp=admin_{event_id}")
    assert bot.sent[0][2].endswith(f"startapp=event_{event_id}")  # участникам — мини-ап группы

    # Шаг 8. Задержка рейса f2 у поставщика и пересчёт: опрос, история, задание, уведомление.
    # `updated_at` сдвигается назад, чтобы все три provider-рейса стали дью при `POLL_NOW`.
    reset_poll_budget()
    await s.execute(
        update(Trip).where(Trip.event_id == event_pk).values(updated_at=POLL_UPDATED_AT)
    )
    await s.commit()
    provider.fresh["f2"] = flight("f2", estimated_at=DELAYED_F2)
    assert await poll_due_trips(factory, provider, now=POLL_NOW) == 3
    f2_row = (
        await s.execute(
            select(Trip)
            .where(Trip.id == uuid.UUID(f2_id))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert (f2_row.estimated_arrival, f2_row.effective_arrival) == (DELAYED_F2, DELAYED_F2)
    history = await audit_rows(s, event_pk)
    (updated,) = [row for row in history if row.action == AuditAction.TRIP_UPDATED]
    assert (updated.reason, updated.trip_id, updated.actor_kind) == (
        AuditReason.PROVIDER_UPDATE,
        uuid.UUID(f2_id),
        ActorKind.SYSTEM,
    )
    assert updated.details["changed_fields"] == ["estimated_arrival"]
    assert updated.details["effective_arrival_before"] == ARRIVE_F2.isoformat()
    assert updated.details["effective_arrival_after"] == DELAYED_F2.isoformat()
    assert await job_count(s) == 1
    (enqueued,) = (
        await s.scalars(
            select(Notification)
            .where(Notification.event_id == event_pk, Notification.kind == NotifyKind.TRIP_CHANGED)
            .execution_options(populate_existing=True)
        )
    ).all()
    assert (enqueued.trip_id, enqueued.status) == (uuid.UUID(f2_id), JobStatus.PENDING)

    assert await process_next(factory) == JobOutcome.DONE
    assert await process_next(factory) is None  # очередь пуста
    gleb_after = await my_application(c, event_id, GLEB)
    # Г (рейс f2, задержан до 10:40) больше не влезает в ожидание попутчиков — выходит.
    assert (gleb_after["status"], gleb_after["transfer_id"]) == ("searching", None)
    for who in (ALICE, BORIS):
        app = await my_application(c, event_id, who)
        assert (app["status"], app["transfer_id"]) == ("assigned", pair_id)
    await assert_invariants(s, event_pk)

    # Шаг 9. Админ отмечает отъезд трансфера: у всех заявок departed_at; повтор идемпотентен.
    departed = await call(
        c,
        "POST",
        "/events/{event_id}/admin/transfers/{transfer_id}/departed",
        ADMIN,
        expect=200,
        event_id=event_id,
        transfer_id=pair_id,
    )
    assert departed.json()["status"] == "departed"
    transfers = await admin_transfers(c, event_id)
    assert [(t["id"], t["status"]) for t in transfers] == [(pair_id, "departed")]
    for name in ("Алиса", "Борис"):
        (member,) = [m for m in transfers[0]["members"] if m["contact"]["first_name"] == name]
        assert member["departed_at"] is not None
    repeat = await call(
        c,
        "POST",
        "/events/{event_id}/admin/transfers/{transfer_id}/departed",
        ADMIN,
        expect=200,
        event_id=event_id,
        transfer_id=pair_id,
    )
    assert repeat.json()["status"] == "departed"

    # Шаг 10. Табло: departed вырос; ручной состав из двух solo, затем расформирование.
    data = await board(c, event_id)
    assert data["counters"] == {
        "expected": 5,
        "searching": 3,
        "assigned": 2,
        "solo": 0,
        "at_meeting_point": 0,
        "departed": 2,
    }
    solo_gleb = await act(c, s, event_id, GLEB, "go-solo")
    assert solo_gleb.json()["status"] == "solo"
    await join(c, s, DIMA, code)
    dima = await apply(c, s, event_id, DIMA, f2_id, wait=15)
    assert (dima.json()["status"], dima.json()["transfer_id"]) == ("searching", None)
    solo_dima = await act(c, s, event_id, DIMA, "go-solo")
    assert solo_dima.json()["status"] == "solo"

    created = await call(
        c,
        "POST",
        "/events/{event_id}/admin/transfers",
        ADMIN,
        expect=201,
        json={"application_ids": [gleb.json()["id"], dima.json()["id"]]},
        event_id=event_id,
    )
    manual = created.json()
    assert manual["status"] == "active"
    assert member_names(manual) == ["Глеб", "Дима"]
    dissolved = await call(
        c,
        "PUT",
        "/events/{event_id}/admin/transfers/{transfer_id}/members",
        ADMIN,
        expect=200,
        json={"application_ids": []},
        event_id=event_id,
        transfer_id=manual["id"],
    )
    assert dissolved.json()["members"] == []
    for who in (GLEB, DIMA):
        app = await my_application(c, event_id, who)
        assert (app["status"], app["transfer_id"]) == ("searching", None)
    transfers = await admin_transfers(c, event_id)
    assert [(t["id"], t["status"]) for t in transfers] == [(pair_id, "departed")]
    data = await board(c, event_id)
    assert data["counters"] == {
        "expected": 6,
        "searching": 4,
        "assigned": 2,
        "solo": 0,
        "at_meeting_point": 0,
        "departed": 2,
    }

    # Шаг 11. Ссылка такси у Алисы с настроенным tracking id.
    trip = await my_trip(c, event_id, ALICE)
    assert trip["event"]["destination"] == DESTINATION
    taxi_url = trip["taxi"]["yandex_go_url"]
    assert taxi_url is not None
    assert "start-" not in taxi_url
    assert "end-lat=55.82&end-lon=37.64" in taxi_url
    assert f"appmetrica_tracking_id={TRACKING_ID}" in taxi_url

    # Шаг 13 (до удаления). Инварианты БД и истории после всего сценария.
    await assert_invariants(s, event_pk)

    # Шаг 12. Правило хранения: через 8 дней после отъезда группа удаляется целиком;
    # вторая группа того же админа (без отъездов, даты живые) остаётся.
    second_id, _ = await create_event(
        c, "Живая", starts_on=str(date.today()), ends_on=str(date.today() + timedelta(days=2))
    )
    stale = datetime.now(UTC) - timedelta(days=8)
    await s.execute(
        update(Application).where(Application.event_id == event_pk).values(departed_at=stale)
    )
    await s.commit()
    # сервис без commit: удаление живёт в транзакции db_session и видно следующим запросам
    assert await delete_expired_events(s) == 1

    gone_invite = await call(c, "GET", "/invites/{code}", ADMIN, expect=404, code=code.lower())
    assert gone_invite.json()["error"]["code"] == "INVITE_NOT_FOUND"
    await call(c, "GET", "/events/{event_id}", ADMIN, expect=404, event_id=event_id)
    await call(c, "GET", "/me", ADMIN, expect=200)
    alive = await call(c, "GET", "/events/{event_id}", ADMIN, expect=200, event_id=second_id)
    assert alive.json()["id"] == second_id
