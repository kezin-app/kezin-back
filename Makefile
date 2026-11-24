PYTHON ?= ./.venv/bin/python
PYTHON_BOOTSTRAP ?=
LOCAL_IMAGE ?= kezin-back:local

DEV_ENV_FILE = config/run/config.development.env
PROD_ENV_FILE = config/run/config.production.env
TEST_COMPOSE_ENV = ENVIRONMENT=test APP_ENV_FILE=/dev/null POSTGRES_SCHEME=postgresql POSTGRES_USER=postgres POSTGRES_PASSWORD=postgres POSTGRES_DB=mobile_app_test POSTGRES_DOCKER_HOST=postgres POSTGRES_PORT=5432 REDIS_SCHEME=redis REDIS_DOCKER_HOST=redis REDIS_PORT=6379 REDIS_DB=0
TEST_COMPOSE_PROJECT ?= kezin-back-test
ifdef CI
TEST_POSTGRES_PORT ?= 5432
TEST_REDIS_PORT ?= 6379
UVICORN_SMOKE_PORT ?= 8000
else
TEST_POSTGRES_PORT ?= 55433
TEST_REDIS_PORT ?= 56380
UVICORN_SMOKE_PORT ?= 58010
endif
TEST_PORTS_ENV = TEST_POSTGRES_PORT=$(TEST_POSTGRES_PORT) TEST_REDIS_PORT=$(TEST_REDIS_PORT)
TEST_COMPOSE = $(TEST_COMPOSE_ENV) POSTGRES_HOST_PORT=127.0.0.1:$(TEST_POSTGRES_PORT) REDIS_HOST_PORT=$(TEST_REDIS_PORT) docker compose --project-name $(TEST_COMPOSE_PROJECT)

.DEFAULT_GOAL := help
.PHONY: help install check-docker dev prod run stop format format-check lint type-check test-unit test-integration smoke-uvicorn runtime-check container-smoke compose-check test test-up test-down test-all validate

help:
	@echo "Available commands:"
	@echo "  make install # create venv and install dependencies"
	@echo "  make dev    # run development stack"
	@echo "  make prod   # run production stack"
	@echo "  make run    # run Uvicorn locally with reload"
	@echo "  make stop   # stop local stack"
	@echo "  make format # format Python sources"
	@echo "  make validate # run format, lint, mypy, and unit-test checks"
	@echo "  make runtime-check # run integration tests and Uvicorn smoke (locally after make test-up)"
	@echo "  make container-smoke # run the locally built image and check /health"
	@echo "  make compose-check # render Compose and reject dangerous runtime privileges"
	@echo "  make test-up # start the test PostgreSQL and Redis"
	@echo "  make test-down # remove the test PostgreSQL and Redis with their volumes"
	@echo "  make test-all # run all tests with PostgreSQL and Redis"

install:
	@set -eu; \
	required="$$(cat .python-version 2>/dev/null || true)"; \
	if [ -z "$$required" ]; then \
		echo ".python-version is missing or empty."; \
		exit 1; \
	fi; \
	version_of() { "$$1" -c 'import platform; print(platform.python_version())' 2>/dev/null || true; }; \
	if [ ! -d .venv ]; then \
		bootstrap="$(PYTHON_BOOTSTRAP)"; \
		if [ -z "$$bootstrap" ]; then \
			bootstrap="$$(command -v "python$${required%.*}" 2>/dev/null || true)"; \
			if [ "$$(version_of "$$bootstrap")" != "$$required" ]; then \
				bootstrap="$$(uv python find --system "$$required" 2>/dev/null || true)"; \
			fi; \
		fi; \
		if [ -z "$$bootstrap" ]; then \
			echo "Python $$required was not found. Put python$${required%.*} ($$required) on PATH or run 'uv python install $$required', then run the command again."; \
			exit 1; \
		fi; \
		"$$bootstrap" -m venv .venv; \
	fi; \
	actual="$$(version_of "$(PYTHON)")"; \
	if [ "$$actual" != "$$required" ]; then \
		echo "$(PYTHON) is Python $${actual:-unknown}, but .python-version requires $$required. Delete .venv and run 'make install' again."; \
		exit 1; \
	fi
	$(PYTHON) -m pip install -r requirements.txt
	$(PYTHON) -m pip check

check-docker:
	@docker info >/dev/null 2>&1 || { echo "Docker daemon is not running. Start Docker Desktop, then run the command again."; exit 1; }

dev: check-docker
	docker build -t $(LOCAL_IMAGE) .
	set -a; . $(DEV_ENV_FILE); set +a; APP_ENV_FILE=$(DEV_ENV_FILE) CONTAINER_IMAGE=$(LOCAL_IMAGE) NGINX_HTTP_PORT=8080 NGINX_HTTPS_PORT=8443 docker compose up -d

prod: check-docker
	docker build -t $(LOCAL_IMAGE) .
	set -a; . $(PROD_ENV_FILE); set +a; APP_ENV_FILE=$(PROD_ENV_FILE) CONTAINER_IMAGE=$(LOCAL_IMAGE) docker compose up -d

run:
	set -a; . $(DEV_ENV_FILE); set +a; $(PYTHON) -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload

stop: check-docker
	set -a; . $(DEV_ENV_FILE); set +a; APP_ENV_FILE=$(DEV_ENV_FILE) CONTAINER_IMAGE=$(LOCAL_IMAGE) NGINX_HTTP_PORT=8080 NGINX_HTTPS_PORT=8443 docker compose down --remove-orphans

format:
	$(PYTHON) -m ruff check --fix .
	$(PYTHON) -m ruff format .

format-check:
	$(PYTHON) -m ruff format --check .

lint:
	$(PYTHON) -m ruff check .

type-check:
	ENVIRONMENT=test $(PYTHON) -m mypy

test-unit:
	ENVIRONMENT=test $(PYTHON) -m pytest -m "not integration"

test-integration:
	RUN_INTEGRATION_TESTS=1 ENVIRONMENT=test $(TEST_PORTS_ENV) $(PYTHON) -m pytest -m integration

smoke-uvicorn:
	@set -eu; \
		smoke_port="$(UVICORN_SMOKE_PORT)"; \
		if $(PYTHON) -c 'import socket, sys; sys.exit(socket.socket().connect_ex(("127.0.0.1", int(sys.argv[1]))))' "$$smoke_port" 2>/dev/null; then \
			echo "Port $$smoke_port is already in use. Set UVICORN_SMOKE_PORT to a free port."; \
			exit 1; \
		fi; \
		$(TEST_PORTS_ENV) UVICORN_SMOKE_PORT="$$smoke_port" $(PYTHON) -m tests.mock_environment & \
		uvicorn_pid=$$!; \
		trap 'kill "$$uvicorn_pid" 2>/dev/null || true' EXIT; \
		for attempt in $$(seq 1 30); do \
			if ! kill -0 "$$uvicorn_pid" 2>/dev/null; then \
				echo "Uvicorn exited before answering on port $$smoke_port."; \
				exit 1; \
			fi; \
			if curl --fail --silent --show-error "http://127.0.0.1:$${smoke_port}/health"; then \
				exit 0; \
			fi; \
			sleep 1; \
		done; \
		exit 1

runtime-check: test-integration smoke-uvicorn

container-smoke: check-docker
	bash tool/ci/container_smoke.sh "$(LOCAL_IMAGE)"

compose-check:
	$(TEST_COMPOSE_ENV) APP_ENV_FILE=config/run/config.example.env CONTAINER_IMAGE=template-backend:policy docker compose --profile '*' config --format json | $(PYTHON) tool/ci/compose_policy.py

test: test-unit

test-up: check-docker
	$(TEST_COMPOSE) up -d --wait postgres redis
	$(TEST_COMPOSE) exec -T postgres sh -c 'psql -U "$$POSTGRES_USER" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '\''$$POSTGRES_DB'\''" | grep -q 1 || createdb -U "$$POSTGRES_USER" "$$POSTGRES_DB"'

test-down: check-docker
	$(TEST_COMPOSE) down --volumes --remove-orphans

test-all: check-docker
	@status=0; \
	if $(MAKE) --no-print-directory test-up; then \
		RUN_INTEGRATION_TESTS=1 $(TEST_PORTS_ENV) $(PYTHON) -m pytest || status=$$?; \
	else \
		status=$$?; \
	fi; \
	$(MAKE) --no-print-directory test-down || [ "$$status" -ne 0 ] || status=1; \
	exit $$status

validate: format-check lint type-check test-unit
