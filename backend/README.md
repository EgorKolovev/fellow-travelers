# Fellow Travelers — backend

FastAPI + SQLAlchemy (async) + PostgreSQL. Контракт API: `../docs/contracts/`.

## Установка

```bash
python -m venv .venv
.venv/Scripts/python -m pip install --require-hashes --no-deps -r requirements-dev.lock   # Linux/macOS: .venv/bin/python
.venv/Scripts/python -m pip install --no-deps -e .
cp .env.example .env                              # и заполнить значения
```

Точные версии с хешами лежат в `requirements.lock` (образ) и `requirements-dev.lock` (разработка и CI). В
`pyproject.toml` остаются диапазоны. После их правки выполните `make lock` из корня репозитория и закоммитьте результат.
Lock-файлы генерируются uv 0.10.3 — та же версия запинена в CI; `make lock-check` перегенерирует их и сравнивает
байт-в-байт, поэтому локальная версия uv должна совпадать с версией в CI.

## База данных

```bash
docker compose up -d db          # PostgreSQL для разработки и тестов; на хосте — порт 5434
```

Порт 5434 выбран, чтобы не конфликтовать с локальным PostgreSQL на 5432. Тесты с БД сами создают
базу `fellow_travelers_test` и накатывают миграции; адрес можно переопределить через `TEST_DATABASE_URL`.
Без запущенного `db` такие тесты падают; тесты без БД (`tests/matching`, `tests/test_auth_telegram.py`) от него не зависят.

## Проверки

```bash
.venv/Scripts/ruff check .
.venv/Scripts/ruff format --check .
.venv/Scripts/mypy
.venv/Scripts/pytest -q
```

## Запуск

```bash
docker compose up --build        # API на http://localhost:8000, проверка: GET /healthz
```

Без Docker: `.venv/Scripts/uvicorn app.main:app --reload` (нужен доступный PostgreSQL из `DATABASE_URL`).

## Настройки поставщика рейсов

Необязательные переменные (в `.env` или окружении compose, см. `.env.example`):

- `YANDEX_RASP_API_KEY` — ключ API Яндекс.Расписаний (самолёты и поезда). Без него поиск
  (`GET /events/{id}/trips/search`) отвечает 503, а воркер не опрашивает рейсы поставщика;
  ручные рейсы работают.
- `YANDEX_RASP_BASE_URL` — адрес API, по умолчанию `https://api.rasp.yandex-net.ru/v3.0`.
- `YANDEX_RASP_POLL_BUDGET` — суточный бюджет запросов воркера к API, по умолчанию 400
  (бесплатный лимит Яндекса около 480 в сутки, запас оставлен на поиск пользователей).
- `YANDEX_GO_TRACKING_ID` задаёт [режим перехода Яндекс Go](https://yandex.ru/support/taxi-distr/ru/api/deeplinks).
  Значение `25395763362139037` открывает веб-версию при отсутствии приложения.
  Для `make dev` установите переменную в `backend/.env`. Без неё или без метки
  `taxi.yandex_go_url` равен `null`. Клиент открывает метку или поиск по адресу в Яндекс Картах.
  В ссылку Go передаются только координаты назначения. Место подачи выбирает пассажир в Go.

Клиент Яндекса использует aiohttp; зависимость приходит вместе с aiogram (его транспорт), отдельно
в `pyproject.toml` она не добавлялась.

## Разработка в браузере без Telegram

Короткий путь — `make dev-setup` и `make dev` из корня репозитория (см. [README](../README.md#разработка)).
Ниже — те же шаги вручную. Бэкенд принимает только initData, подписанный `BOT_TOKEN`; для разработки её подписывает сам скрипт.

```bash
# backend/.env: BOT_TOKEN=любая-строка, DEBUG=true (без DEBUG скрипт откажется; обход — --force)
# для удобства: INIT_DATA_MAX_AGE_SECONDS=604800 (initData живёт неделю)
.venv/Scripts/alembic upgrade head
.venv/Scripts/python -m app.seeds.locations          # аэропорты и вокзалы
.venv/Scripts/python -m app.dev.users                # 3 пользователя с телефоном (--count до 5)
.venv/Scripts/uvicorn app.main:app --reload
```

Скрипт идемпотентен и пишет `VITE_MOCK_TELEGRAM` и `VITE_DEV_USERS` в `../frontend/.env.development.local`
(путь меняется через `--frontend-env`; остальные строки файла сохраняются). Дальше — `npm run dev` во frontend.
Когда initData истечёт — перезапустите скрипт.

## Telegram-бот

Бот (aiogram 3, long polling) показывает стартовое сообщение, получает телефон и даёт кнопки открытия
мини-приложения. Запуск: `.venv/Scripts/python -m app.bot` (нужны `BOT_TOKEN`, `BOT_USERNAME`, `DATABASE_URL` в
`.env` и доступная БД) или `docker compose up --build bot`.

Состояние (запомненный код `join_<CODE>` до получения телефона) хранится в памяти бота и теряется при перезапуске.

Настройка в @BotFather: `/newapp` (или Bot Settings → Configure Mini App) — создать **Main Mini App**, указать
URL мини-приложения. Ссылки `https://t.me/<bot>?startapp=<param>` работают только при настроенном Main Mini App.

## Воркер фоновых заданий

Процесс `python -m app.worker` (сервис `worker` в compose, `make worker` без Docker) раз в 2 секунды забирает из
таблицы `background_jobs` готовое задание и выполняет его. Сейчас заданий один вид: `reconcile_trip`. Его ставит
`PATCH /trips/{id}` в той же транзакции, если изменилось расчётное прибытие или аэропорт прилёта. Воркер
проверяет трансферы группы: заявки, которым новое время не подходит, возвращаются в поиск, освободившиеся места
занимают ждущие заявки. Без воркера правка рейса сохраняется, но трансферы не пересчитываются.

При ошибке задание повторяется через `min(5·2^n, 900)` секунд, где `n` — число прошлых неудач. В `last_error`
лежит только имя класса исключения. После 8 неудач задание получает статус `failed` и больше не берётся, в лог
уходит запись уровня ERROR. Увидеть такие задания и вернуть одно в работу:

```sql
SELECT id, event_id, kind, attempts, last_error FROM background_jobs WHERE status = 'failed';
UPDATE background_jobs SET status = 'pending', attempts = 0, run_after = now() WHERE id = '...';
```

Метрики Prometheus воркер отдаёт на порту `WORKER_METRICS_PORT` (по умолчанию 9100), `GET /metrics`; порт
не публикуется наружу, читать его можно из сети compose. Кроме метрик подбора (`ft_match_*`,
`ft_transfer_*`) там есть `ft_worker_jobs_total`, `ft_worker_job_duration_seconds`, `ft_worker_queue_depth`
(по статусам `pending` и `failed`), `ft_worker_oldest_job_age_seconds` и `ft_worker_last_poll_timestamp_seconds`.
Счётчики растут только после commit: откатившийся пересчёт их не меняет. Healthcheck сервиса
(`python -m app.worker_healthcheck`) успешен, если последний опрос очереди был не больше 60 секунд назад.

Остановка по SIGTERM или Ctrl+C: текущее задание доводится до конца, затем процесс выходит. Несколько
экземпляров воркера безопасны: задания делятся через `FOR UPDATE SKIP LOCKED`, а изменения одной группы
сериализует advisory-блокировка.

## Миграции

```bash
.venv/Scripts/alembic revision --autogenerate -m "описание"
.venv/Scripts/alembic upgrade head
# в compose: docker compose run --rm api alembic upgrade head
.venv/Scripts/python -m app.seeds.locations   # аэропорты и вокзалы из data/*.csv (идемпотентно)
```

## Деплой и откат в проде

Продакшен использует Docker Swarm: две реплики API обновляются по очереди с проверкой
`/readyz`. Миграции и справочник выполняет отдельный разовый контейнер **перед** обновлением,
при запуске API миграции не выполняются. Worker и Telegram-бот обновляются по одному
экземпляру с `stop-first` и временем на завершение текущей работы.

Откат: Actions → Deploy → Run workflow → `action=rollback`. Контроллер восстанавливает
предыдущие образы и секретные файлы всего приложения, проверяет готовность и доступность.
При неудаче релиза этот откат выполняется автоматически. PostgreSQL и Caddy обновляются
отдельно и обычным релизом не перезапускаются.

При rolling update миграции должны сохранять совместимость обеих версий кода.
Единый адрес выкладывается одним MR с короткой остановкой приложения.
При откате на старую версию контроллер возвращает схему с `0009` на `0008`,
заполняя место сбора из `destination`. Остальные откаты не меняют схему.
Подробности эксплуатации, первого перехода и восстановления — [docs/deploy.md](../docs/deploy.md).
