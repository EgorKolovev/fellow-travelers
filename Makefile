# Разработка fellow-travelers (Linux/macOS). Подробности — README.md, раздел «Разработка».
#
#   make dev-setup   — один раз: venv, зависимости, backend/.env, БД, миграции, аэропорты
#   make dev         — каждый день: БД, миграции, аэропорты, тестовые пользователи, бэкенд, воркер и фронт
#   make check       — все проверки бэкенда и фронта
#   make lint / fmt-check / typecheck / test-backend — проверки бэкенда по отдельности (так их вызывает CI)

SHELL := /bin/bash

BACKEND  := backend
FRONTEND := frontend
VENV     := $(BACKEND)/.venv
VENV_OK  := $(VENV)/.installed
PY       := $(CURDIR)/$(VENV)/bin/python
BIN      := $(CURDIR)/$(VENV)/bin
COMPOSE  := docker compose
E2E_COMPOSE := E2E_UID=$(shell id -u) E2E_GID=$(shell id -g) $(COMPOSE) -p fellow-travelers-e2e -f docker-compose.e2e.yml
ANSIBLE_DIR := deploy/ansible
ANSIBLE_BIN := $(CURDIR)/$(ANSIBLE_DIR)/.venv/bin
ANSIBLE_ARGS ?=

# Сколько тестовых пользователей создавать (1..5).
DEV_USERS ?= 3

LOCK_FLAGS := --universal --generate-hashes --python-version 3.12

.DEFAULT_GOAL := help
.PHONY: help dev-setup dev db db-stop migrate seed dev-users backend worker frontend check test test-backend test-backend-e2e lint fmt-check typecheck lock lock-check
.PHONY: ansible-setup ansible-check ansible-bootstrap
.PHONY: e2e-up e2e-down test-e2e

help: ## Список команд
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

dev-setup: $(VENV_OK) $(BACKEND)/.env $(FRONTEND)/node_modules db migrate seed dev-users ## Один раз: всё для разработки
	@echo "Готово. Запуск: make dev"

# Метка, а не каталог: новый lock-файл переустанавливает зависимости.
$(VENV_OK): $(BACKEND)/requirements-dev.lock
	test -d $(VENV) || python3.12 -m venv $(VENV)
	unset CURL_CA_BUNDLE; $(PY) -m pip install -q --require-hashes --no-deps -r $(BACKEND)/requirements-dev.lock
	unset CURL_CA_BUNDLE; $(PY) -m pip install -q --no-deps -e $(BACKEND)
	@touch $@

lock: ## Обновить backend/requirements*.lock из pyproject.toml (нужен uv)
	cd $(BACKEND) && uv pip compile pyproject.toml $(LOCK_FLAGS) -q -o requirements.lock
	cd $(BACKEND) && uv pip compile pyproject.toml --extra dev $(LOCK_FLAGS) -c requirements.lock -q -o requirements-dev.lock

# Lock-файлы генерируются uv 0.10.3 — та же версия запинена в CI (.github/workflows/ci.yml):
# lock-check перегенерирует файлы и сравнивает байт-в-байт, поэтому локальный uv должен совпадать с CI.
lock-check: lock ## Lock-файлы соответствуют pyproject.toml (нужно закоммиченное дерево и uv 0.10.3, как в CI)
	git diff --exit-code -- $(BACKEND)/requirements.lock $(BACKEND)/requirements-dev.lock

# .env для разработки без Telegram: токен любой строкой, initData живёт неделю.
$(BACKEND)/.env:
	cp $(BACKEND)/.env.example $@
	sed -i 's/^BOT_TOKEN=.*/BOT_TOKEN=dev-token/; s/^BOT_USERNAME=.*/BOT_USERNAME=dev_bot/; s/^INIT_DATA_MAX_AGE_SECONDS=.*/INIT_DATA_MAX_AGE_SECONDS=604800/' $@
	@echo "Создан $@ (BOT_TOKEN=dev-token)"

$(FRONTEND)/node_modules: $(FRONTEND)/package-lock.json
	cd $(FRONTEND) && npm ci --no-audit --no-fund
	@touch $@

db: ## Поднять Postgres (порт 5434) и дождаться готовности
	$(COMPOSE) up -d --wait db

db-stop: ## Остановить Postgres (данные сохраняются)
	$(COMPOSE) stop db

migrate: ## Накатить миграции
	cd $(BACKEND) && $(BIN)/alembic upgrade head

seed: ## Справочник аэропортов и вокзалов (идемпотентно)
	cd $(BACKEND) && $(PY) -m app.seeds.locations

# DEBUG=true только для скрипта: env перекрывает .env, а uvicorn не печатает весь SQL.
dev-users: ## Тестовые пользователи с телефонами → frontend/.env.development.local
	cd $(BACKEND) && DEBUG=true $(PY) -m app.dev.users --count $(DEV_USERS)

backend: ## Только бэкенд: http://localhost:8000
	cd $(BACKEND) && $(BIN)/uvicorn app.main:app --reload

worker: ## Только воркер фоновых заданий (пересчёт трансферов после правки рейса)
	cd $(BACKEND) && $(PY) -m app.worker

frontend: ## Только фронт: http://localhost:5173 (/api проксируется на :8000)
	cd $(FRONTEND) && npm run dev

dev: db migrate seed dev-users ## Бэкенд, воркер и фронт вместе (Ctrl+C останавливает все)
	@echo "Открой http://localhost:5173 — внизу переключатель тестовых пользователей"
	@trap 'kill 0' INT TERM EXIT; \
	  (cd $(BACKEND) && $(BIN)/uvicorn app.main:app --reload) & \
	  (cd $(BACKEND) && $(PY) -m app.worker) & \
	  (cd $(FRONTEND) && npm run dev) & \
	  wait

e2e-up: ## Пересоздать отдельную E2E-БД, миграции, пользователей, API и воркер
	mkdir -p $(FRONTEND)/.e2e
	$(E2E_COMPOSE) down --volumes --remove-orphans
	$(E2E_COMPOSE) up -d --build --wait --wait-timeout 180

e2e-down: ## Удалить контейнеры и данные только E2E-окружения
	$(E2E_COMPOSE) down --volumes --remove-orphans

test-e2e: $(FRONTEND)/node_modules e2e-up ## Вручную: чистое E2E-окружение и Playwright
	cd $(FRONTEND) && npm run test:e2e

test: $(VENV_OK) $(FRONTEND)/node_modules db ## Тесты бэкенда и фронта
	cd $(BACKEND) && $(BIN)/pytest -q -W error
	cd $(FRONTEND) && npm test

# БД не пререквизит: в CI тесты идут против postgres-service, а не из docker compose.
test-backend: $(VENV_OK) ## pytest бэкенда (для локального запуска сначала: make db)
	cd $(BACKEND) && $(BIN)/pytest -q -W error

test-backend-e2e: $(VENV_OK) ## Сквозные API-тесты бэкенда (pytest, tests/e2e)
	cd $(BACKEND) && $(BIN)/pytest -q -W error tests/e2e

lint: $(VENV_OK) ## ruff check — линтер бэкенда
	cd $(BACKEND) && $(BIN)/ruff check .

fmt-check: $(VENV_OK) ## ruff format --check — форматирование бэкенда
	cd $(BACKEND) && $(BIN)/ruff format --check .

typecheck: $(VENV_OK) ## mypy — типы бэкенда
	cd $(BACKEND) && $(BIN)/mypy

# db до test-backend: тестам бэкенда нужна БД; порядок пререквизитов make соблюдает.
check: lint fmt-check typecheck db test-backend $(FRONTEND)/node_modules ## Все проверки: ruff, mypy, pytest; lint, format, typecheck, test, build, check:api (фронт)
	cd $(FRONTEND) && npm run lint && npm run format:check && npm run typecheck && npm test && npm run build && npm run check:api

ansible-setup: ## Установить Ansible (Python 3.12–3.14)
	python3 -m venv $(ANSIBLE_DIR)/.venv
	$(ANSIBLE_BIN)/python -m pip install --require-hashes -r $(ANSIBLE_DIR)/requirements.lock

ansible-check: ## Синтаксис playbook и локальные проверки подготовки inventory
	cd $(ANSIBLE_DIR) && $(ANSIBLE_BIN)/ansible-playbook -i inventory.example.yml site.yml --syntax-check
	cd $(ANSIBLE_DIR) && $(ANSIBLE_BIN)/python -m unittest discover -s tests -v

ansible-bootstrap: ## Подготовить новую Ubuntu ВМ (inventory.local.yml)
	cd $(ANSIBLE_DIR) && $(ANSIBLE_BIN)/ansible-playbook bootstrap.yml $(ANSIBLE_ARGS)
