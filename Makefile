PYTHON ?= ./.venv/bin/python
PYTHON_BOOTSTRAP ?=
LOCAL_IMAGE ?= $(if $(IS_LINKED_WORKTREE),kezin-back:$(WORKTREE_SLUG),kezin-back:local)

EXAMPLE_ENV_FILE = config/run/config.example.env
DEV_ENV_FILE = config/run/config.development.env
PROD_ENV_FILE = config/run/config.production.env
POLICY_COMPOSE_ENV = ENVIRONMENT=test APP_ENV_FILE=/dev/null POSTGRES_SCHEME=postgresql POSTGRES_USER=postgres POSTGRES_PASSWORD=postgres POSTGRES_DB=mobile_app_test POSTGRES_DOCKER_HOST=postgres POSTGRES_PORT=5432 REDIS_SCHEME=redis REDIS_DOCKER_HOST=redis REDIS_PORT=6379 REDIS_DB=0

MAKEFILE_DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
# In a git worktree the Kezin docs repository is next to the main backend checkout, not next to the worktree.
GIT_COMMON_DIR := $(shell git -C $(MAKEFILE_DIR) rev-parse --git-common-dir 2>/dev/null)
MAIN_CHECKOUT_DIR := $(if $(GIT_COMMON_DIR),$(patsubst %/.git,%,$(abspath $(if $(filter /%,$(GIT_COMMON_DIR)),,$(MAKEFILE_DIR))$(GIT_COMMON_DIR)))/)
# A linked git worktree gets its own compose project, image tag and host ports, so parallel sessions never
# share a dev stack or the kezin_test database. The main checkout keeps the defaults below.
# Ports are the base plus a slot of 1-90 derived from the worktree directory name; override any of them
# (API_HOST_PORT, POSTGRES_HOST_PORT, ...) in the environment or the command line on a slot collision.
IS_LINKED_WORKTREE := $(and $(MAIN_CHECKOUT_DIR),$(filter-out $(abspath $(MAIN_CHECKOUT_DIR)),$(abspath $(MAKEFILE_DIR))),1)
WORKTREE_SLUG := $(shell basename "$(abspath $(MAKEFILE_DIR))" | tr '[:upper:]' '[:lower:]' | sed -e 's/[^a-z0-9-]/-/g' -e 's/--*/-/g' -e 's/^-//' -e 's/-$$//')
WORKTREE_SLOT := $(shell echo "$(WORKTREE_SLUG)" | cksum | awk '{ print $$1 % 90 + 1 }')

STACK_PROJECT ?= $(if $(IS_LINKED_WORKTREE),kezin-back-$(WORKTREE_SLUG),kezin-back)
STACK_COMPOSE_FILE = compose.local.yml
stack_setting = $(or $(shell sed -n 's/^$(1)=//p' $(DEV_ENV_FILE) 2>/dev/null | tail -n 1 | sed -e 's/[[:space:]]*\#.*$$//' -e 's/[[:space:]]*$$//'),$(2))
API_HOST_PORT ?= $(if $(IS_LINKED_WORKTREE),$(shell expr 18100 + $(WORKTREE_SLOT)),$(call stack_setting,API_HOST_PORT,18000))
POSTGRES_HOST_PORT ?= $(if $(IS_LINKED_WORKTREE),$(shell expr 15500 + $(WORKTREE_SLOT)),$(call stack_setting,POSTGRES_HOST_PORT,15432))
REDIS_HOST_PORT ?= $(if $(IS_LINKED_WORKTREE),$(shell expr 16500 + $(WORKTREE_SLOT)),$(call stack_setting,REDIS_HOST_PORT,16379))
S3_HOST_PORT ?= $(if $(IS_LINKED_WORKTREE),$(shell expr 18500 + $(WORKTREE_SLOT)),$(call stack_setting,S3_HOST_PORT,18333))
STACK_COMPOSE = LOCAL_IMAGE=$(LOCAL_IMAGE) API_HOST_PORT=$(API_HOST_PORT) POSTGRES_HOST_PORT=$(POSTGRES_HOST_PORT) REDIS_HOST_PORT=$(REDIS_HOST_PORT) S3_HOST_PORT=$(S3_HOST_PORT) docker compose --project-name $(STACK_PROJECT) --env-file $(DEV_ENV_FILE) --file $(STACK_COMPOSE_FILE)
STACK_BUILD = BUILDX_NO_DEFAULT_ATTESTATIONS=1 docker build -t $(LOCAL_IMAGE) .
STACK_HOST_ENV = set -a; . ./$(DEV_ENV_FILE); set +a; POSTGRES_PORT=$(POSTGRES_HOST_PORT) REDIS_PORT=$(REDIS_HOST_PORT) S3_ENDPOINT_URL=http://127.0.0.1:$(S3_HOST_PORT) S3_PUBLIC_ENDPOINT_URL="$${S3_PUBLIC_ENDPOINT_URL:-http://127.0.0.1:$(S3_HOST_PORT)}"
CONTRACTS_GLOB = _bmad-output/planning-artifacts/architecture/architecture-Kezin-*/contracts
CONTRACTS_DIR ?= $(lastword $(sort $(or $(wildcard $(MAKEFILE_DIR)../$(CONTRACTS_GLOB)),$(and $(MAIN_CHECKOUT_DIR),$(wildcard $(MAIN_CHECKOUT_DIR)../$(CONTRACTS_GLOB))))))
CONTRACT_SCHEMA_ENV = set -a; . ./$(EXAMPLE_ENV_FILE); set +a; ENVIRONMENT=test CONTRACTS_DIR="$(CONTRACTS_DIR)"
# Tests in a linked worktree run on one shared PostgreSQL, Redis and S3 stack (compose project
# kezin-back-shared-test), so parallel sessions do not each start their own containers. Each worktree
# keeps its own test database, Redis database and S3 bucket, so suites never touch each other's data.
# The Redis database index is allocated once per worktree in the repository's git directory and kept
# until make test-drop frees it. SHARED_TEST_STACK=0 restores the worktree's own stack. The main checkout keeps its own stack.
SHARED_TEST_STACK ?= $(if $(IS_LINKED_WORKTREE),1,0)
# PostgreSQL runs from infra/test-postgres, built for the host's architecture: postgis/postgis is
# amd64 only and runs several times slower under emulation on Apple Silicon.
SHARED_TEST_PROJECT = kezin-back-test-native
SHARED_POSTGRES_PORT ?= 15498
SHARED_REDIS_PORT ?= 16498
SHARED_S3_PORT ?= 18498
SHARED_POSTGRES_IMAGE = kezin-test-postgres:19-3.7
SHARED_POSTGRES_PLATFORM := linux/$(shell uname -m | sed -e 's/x86_64/amd64/' -e 's/aarch64/arm64/')
# Full integration suites (no TESTS) take one of FULL_SUITE_SLOTS machine-wide slots, so at most
# that many run at once and parallel sessions do not overload the shared test stack. A full run
# spreads over TEST_WORKERS pytest-xdist workers, each with its own database, Redis database and
# bucket, and uses about four cores. Scoped runs (TESTS=...) run in one process and never wait;
# PYTEST_WORKERS=4 spreads a large scoped run too.
FULL_SUITE_SLOTS ?= 2
TEST_WORKERS ?= 4
TEST_WORKER_IDS = $(shell i=0; while [ $$i -lt $(TEST_WORKERS) ]; do echo gw$$i; i=$$((i + 1)); done)
FULL_SUITE_LOCK_FILE = $(abspath $(MAIN_CHECKOUT_DIR).git)/kezin-full-suite.lock
FULL_SUITE_LOCK = $(if $(TESTS)$(CI),,./tool/local/full_suite_slot.sh "$(FULL_SUITE_LOCK_FILE)" $(FULL_SUITE_SLOTS))
SHARED_TEST_NAME := $(shell echo "$(WORKTREE_SLUG)" | tr '-' '_' | cut -c1-40 | sed -e 's/_$$//')
SHARED_REDIS_DB_FILE = $(abspath $(MAIN_CHECKOUT_DIR).git)/kezin-shared-test-redis-dbs
# Line n of the file is the worktree (or worktree/xdist worker) that owns Redis database n;
# make test-drop frees the worktree's lines for reuse.
SHARED_REDIS_DB_TOOL = ./tool/local/shared_redis_db.sh "$(SHARED_REDIS_DB_FILE)"
SHARED_REDIS_DB = $(shell $(SHARED_REDIS_DB_TOOL) allocate "$(WORKTREE_SLUG)")
SHARED_REDIS_WORKER_DBS = $(shell $(SHARED_REDIS_DB_TOOL) allocate $(addprefix $(WORKTREE_SLUG)/,$(TEST_WORKER_IDS)))
SHARED_COMPOSE = LOCAL_IMAGE=kezin-back:local SHARED_POSTGRES_IMAGE=$(SHARED_POSTGRES_IMAGE) SHARED_POSTGRES_PLATFORM=$(SHARED_POSTGRES_PLATFORM) POSTGRES_HOST_PORT=$(SHARED_POSTGRES_PORT) REDIS_HOST_PORT=$(SHARED_REDIS_PORT) S3_HOST_PORT=$(SHARED_S3_PORT) docker compose --project-name $(SHARED_TEST_PROJECT) --env-file $(DEV_ENV_FILE) --file $(STACK_COMPOSE_FILE) --file compose.shared-test.yml
RUN_HOST ?= 127.0.0.1
RUN_PORT ?= $(if $(IS_LINKED_WORKTREE),$(shell expr 18600 + $(WORKTREE_SLOT)),18001)
SERVICE ?=

ifdef CI
TEST_POSTGRES_PORT ?= 5432
TEST_REDIS_PORT ?= 6379
TEST_POSTGRES_DB ?= mobile_app_test
UVICORN_SMOKE_PORT ?= 8000
# CI runs the suite in one process on its own service containers.
PYTEST_WORKERS ?= 0
# CI has no S3 store: storage integration tests skip and the smoke checks liveness only.
TEST_S3_ENDPOINT_URL ?=
else ifeq ($(SHARED_TEST_STACK),1)
TEST_POSTGRES_PORT ?= $(SHARED_POSTGRES_PORT)
TEST_REDIS_PORT ?= $(SHARED_REDIS_PORT)
TEST_POSTGRES_DB ?= kezin_test_$(SHARED_TEST_NAME)
TEST_REDIS_DB ?= $(SHARED_REDIS_DB)
TEST_REDIS_DBS ?= $(SHARED_REDIS_WORKER_DBS)
TEST_S3_BUCKET ?= kezin-media-test-$(subst _,-,$(SHARED_TEST_NAME))
UVICORN_SMOKE_PORT ?= $(shell expr 58100 + $(WORKTREE_SLOT))
TEST_S3_ENDPOINT_URL ?= http://127.0.0.1:$(SHARED_S3_PORT)
else
TEST_POSTGRES_PORT ?= $(POSTGRES_HOST_PORT)
TEST_REDIS_PORT ?= $(REDIS_HOST_PORT)
TEST_POSTGRES_DB ?= kezin_test
UVICORN_SMOKE_PORT ?= $(if $(IS_LINKED_WORKTREE),$(shell expr 58100 + $(WORKTREE_SLOT)),58010)
TEST_S3_ENDPOINT_URL ?= http://127.0.0.1:$(S3_HOST_PORT)
endif
TEST_REDIS_DB ?= 1
# One Redis database per xdist worker, comma-separated; the own stack's Redis has 16.
TEST_REDIS_DBS ?= $(shell i=0; sep=; while [ $$i -lt $(TEST_WORKERS) ]; do printf '%s' "$$sep$$((i + 2))"; sep=,; i=$$((i + 1)); done)
TEST_S3_BUCKET ?= kezin-media-test
# Full runs spread over the workers; a scoped run (TESTS=...) runs in one process.
PYTEST_WORKERS ?= $(if $(TESTS),0,$(TEST_WORKERS))
# loadfile keeps each test file on one worker, so module fixtures and file order hold.
PYTEST_XDIST = -n $(PYTEST_WORKERS) $(if $(filter-out 0,$(PYTEST_WORKERS)),--dist loadfile)
TEST_WORKER_DATABASES = $(foreach worker,$(TEST_WORKER_IDS),$(TEST_POSTGRES_DB)_$(worker))
TEST_WORKER_BUCKETS = $(foreach worker,$(TEST_WORKER_IDS),$(TEST_S3_BUCKET)-$(worker))
# Run inside the PostgreSQL container: creates each database of $TEST_POSTGRES_DBS that is missing.
CREATE_TEST_DATABASES = for database in $$TEST_POSTGRES_DBS; do psql -U "$$POSTGRES_USER" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '\''$$database'\''" | grep -q 1 || createdb -U "$$POSTGRES_USER" "$$database" || exit 1; done
# Exported rather than written on the command line, so make does not echo them.
export TEST_S3_ACCESS_KEY_ID ?= $(call stack_setting,AWS_ACCESS_KEY_ID,kezin-local)
export TEST_S3_SECRET_ACCESS_KEY ?= $(call stack_setting,AWS_SECRET_ACCESS_KEY,kezin-local-secret)
UVICORN_SMOKE_PATH ?= $(if $(TEST_S3_ENDPOINT_URL),/health/ready,/health)
TEST_ENV = TEST_POSTGRES_PORT=$(TEST_POSTGRES_PORT) TEST_REDIS_PORT=$(TEST_REDIS_PORT) TEST_POSTGRES_DB=$(TEST_POSTGRES_DB) TEST_REDIS_DB=$(TEST_REDIS_DB) $(if $(filter-out 0,$(PYTEST_WORKERS)),TEST_REDIS_DBS=$(TEST_REDIS_DBS)) TEST_S3_ENDPOINT_URL=$(TEST_S3_ENDPOINT_URL) TEST_S3_BUCKET=$(TEST_S3_BUCKET)

.DEFAULT_GOAL := help
.PHONY: help stack-info install check-docker check-env up down reset logs job-run migrate migration dev prod run stop format format-check lint type-check test-unit test-integration smoke-uvicorn runtime-check container-smoke compose-check structure-check rules-check test test-up test-drop test-all validate contract-sync contract-diff contract-check seed-check create-super-admin

help:
	@echo "Available commands:"
	@echo "  make install # create venv and install dependencies"
	@echo "  make up     # build the image and start the local stack (API, worker, PostgreSQL, Redis, S3)"
	@echo "  make stack-info # print this checkout's compose project, image and host ports (a linked worktree has its own)"
	@echo "  make down   # stop the local stack, keep its data"
	@echo "  make reset  # stop the local stack and delete its volumes"
	@echo "  make logs   # follow the logs of every service (SERVICE=api for one)"
	@echo "  make job-run NAME=platform.purge_idempotency_keys # queue one run of a job; the worker runs it (see make logs SERVICE=worker)"
	@echo "  make migrate # apply Alembic migrations in the local stack"
	@echo "  make migration NAME=add_table # autogenerate the next revision against the local stack"
	@echo "  make dev    # alias of make up"
	@echo "  make stop   # alias of make down"
	@echo "  make prod   # run production stack"
	@echo "  make run    # run Uvicorn on 127.0.0.1:18001 with reload against the local stack"
	@echo "  make format # format Python sources"
	@echo "  make validate # run format, lint, mypy, module-structure, code-rule and unit-test checks"
	@echo "  make structure-check # check module folders, file names and layer imports (.claude/rules/module-structure.md)"
	@echo "  make rules-check # check the .claude/rules that can be verified from the source code"
	@echo "  make runtime-check # run integration tests and Uvicorn smoke (locally after make test-up)"
	@echo "  make container-smoke # run the locally built image, check that it starts and ships one Alembic head"
	@echo "  make compose-check # render Compose and reject dangerous runtime privileges"
	@echo "  make test-up # start the stack's PostgreSQL, Redis and S3 store and create the test database"
	@echo "  make test-drop # remove this linked worktree's databases and free its Redis databases on the shared test stack (run before removing the worktree)"
	@echo '  make test-unit / make test-integration TESTS="tests/<module> ..." # only the given paths when TESTS is set'
	@echo "  make test-all # run all tests against the stack's PostgreSQL, Redis and S3 store"
	@echo "  make contract-sync # copy openapi.yaml from the newest Kezin contracts folder into docs/api and regenerate error-registry.json (CONTRACTS_DIR=<path> to override)"
	@echo "  make contract-diff # print the full oasdiff changelog between the contract and the served API (never fails on differences)"
	@echo "  make contract-check # fail on a breaking difference, a served operation the contract lacks or a stale docs/api copy"
	@echo "  make create-super-admin EMAIL=<address> # create the first super_admin of the local stack (one-off; EMERGENCY_EMAIL=<address> adds the emergency account); prints the setup link once"
	@echo "  make seed-check # validate the catalog, legal document and reports seed files offline and print their counts"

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

stack-info:
	@echo "checkout: $(if $(IS_LINKED_WORKTREE),linked worktree $(WORKTREE_SLUG) (slot $(WORKTREE_SLOT)),main checkout)"
	@echo "compose project: $(STACK_PROJECT)"
	@echo "image: $(LOCAL_IMAGE)"
	@echo "ports: api=$(API_HOST_PORT) postgres=$(POSTGRES_HOST_PORT) redis=$(REDIS_HOST_PORT) s3=$(S3_HOST_PORT) run=$(RUN_PORT) smoke=$(UVICORN_SMOKE_PORT)"
	@echo "tests: $(if $(filter 1,$(SHARED_TEST_STACK)),shared stack $(SHARED_TEST_PROJECT) postgres=$(SHARED_POSTGRES_PORT) redis=$(SHARED_REDIS_PORT) s3=$(SHARED_S3_PORT),own stack) database=$(TEST_POSTGRES_DB) redis_db=$(TEST_REDIS_DB) bucket=$(TEST_S3_BUCKET)"

check-docker:
	@docker info >/dev/null 2>&1 || { echo "Docker daemon is not running. Start Docker Desktop, then run the command again."; exit 1; }

$(DEV_ENV_FILE):
	cp $(EXAMPLE_ENV_FILE) $@

check-env: $(DEV_ENV_FILE)
	@missing="$$(sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' $(EXAMPLE_ENV_FILE) | while read -r key; do grep -q "^$$key=" $(DEV_ENV_FILE) || printf '%s ' "$$key"; done)"; \
	if [ -n "$$missing" ]; then \
		echo "$(DEV_ENV_FILE) lacks keys of $(EXAMPLE_ENV_FILE): $$missing"; \
		exit 1; \
	fi

up: check-docker check-env
	$(STACK_BUILD)
	$(STACK_COMPOSE) up --detach --wait --wait-timeout 300 --remove-orphans
	@echo "Local stack is ready: http://127.0.0.1:$(API_HOST_PORT)/health/ready"

down: check-docker check-env
	$(STACK_COMPOSE) down --remove-orphans

reset: check-docker check-env
	$(STACK_COMPOSE) down --volumes --remove-orphans

logs: check-docker check-env
	$(STACK_COMPOSE) logs --follow $(SERVICE)

job-run: check-docker check-env
	@test -n "$(NAME)" || { echo "Usage: make job-run NAME=<module>.<job>"; exit 1; }
	$(STACK_COMPOSE) exec -T worker python -m app.worker run-job "$(NAME)"

migrate: check-docker check-env
	$(STACK_BUILD)
	$(STACK_COMPOSE) run --rm migrate

migration: check-env
	@test -n "$(NAME)" || { echo "Usage: make migration NAME=add_table"; exit 1; }
	$(STACK_HOST_ENV) $(PYTHON) -m alembic revision --autogenerate -m "$(NAME)"

dev: up

prod: check-docker
	docker build -t $(LOCAL_IMAGE) .
	set -a; . $(PROD_ENV_FILE); set +a; APP_ENV_FILE=$(PROD_ENV_FILE) CONTAINER_IMAGE=$(LOCAL_IMAGE) docker compose up -d

run: check-env
	$(STACK_HOST_ENV) $(PYTHON) -m uvicorn main:app --host $(RUN_HOST) --port $(RUN_PORT) --reload

stop: down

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
	ENVIRONMENT=test $(PYTHON) -m pytest -m "not integration" $(TESTS)

test-integration:
	@$(FULL_SUITE_LOCK) env RUN_INTEGRATION_TESTS=1 ENVIRONMENT=test $(TEST_ENV) $(PYTHON) -m pytest $(PYTEST_XDIST) -m integration $(TESTS)

smoke-uvicorn:
	@set -eu; \
		smoke_port="$(UVICORN_SMOKE_PORT)"; \
		if $(PYTHON) -c 'import socket, sys; sys.exit(socket.socket().connect_ex(("127.0.0.1", int(sys.argv[1]))))' "$$smoke_port" 2>/dev/null; then \
			echo "Port $$smoke_port is already in use. Set UVICORN_SMOKE_PORT to a free port."; \
			exit 1; \
		fi; \
		$(TEST_ENV) UVICORN_SMOKE_PORT="$$smoke_port" $(PYTHON) -m tests.mock_environment & \
		uvicorn_pid=$$!; \
		trap 'kill "$$uvicorn_pid" 2>/dev/null || true' EXIT; \
		for attempt in $$(seq 1 30); do \
			if ! kill -0 "$$uvicorn_pid" 2>/dev/null; then \
				echo "Uvicorn exited before answering on port $$smoke_port."; \
				exit 1; \
			fi; \
			if curl --fail --silent --show-error "http://127.0.0.1:$${smoke_port}$(UVICORN_SMOKE_PATH)"; then \
				exit 0; \
			fi; \
			sleep 1; \
		done; \
		exit 1

runtime-check: test-integration smoke-uvicorn

container-smoke: check-docker
	bash tool/ci/container_smoke.sh "$(LOCAL_IMAGE)"

compose-check:
	$(POLICY_COMPOSE_ENV) APP_ENV_FILE=$(EXAMPLE_ENV_FILE) CONTAINER_IMAGE=template-backend:policy docker compose --profile '*' config --format json | $(PYTHON) tool/ci/compose_policy.py

test: test-unit

test-up: check-docker check-env
ifeq ($(SHARED_TEST_STACK),1)
	@docker image inspect $(SHARED_POSTGRES_IMAGE) >/dev/null 2>&1 || docker build -t $(SHARED_POSTGRES_IMAGE) infra/test-postgres
	$(SHARED_COMPOSE) up --detach --no-recreate --wait --wait-timeout 300 postgres redis s3
	$(SHARED_COMPOSE) exec -T -e TEST_POSTGRES_DBS="$(TEST_POSTGRES_DB) $(TEST_WORKER_DATABASES)" postgres sh -c '$(CREATE_TEST_DATABASES)'
	@set -a; . ./$(DEV_ENV_FILE); set +a; for bucket in $(TEST_S3_BUCKET) $(TEST_WORKER_BUCKETS); do S3_ENDPOINT_URL=$(TEST_S3_ENDPOINT_URL) S3_TEST_BUCKET=$$bucket $(PYTHON) tool/local/s3_init.py || exit 1; done
	@echo "shared test stack: database=$(TEST_POSTGRES_DB) redis_db=$(TEST_REDIS_DB) bucket=$(TEST_S3_BUCKET)"
	@echo "xdist workers $(TEST_WORKER_IDS): databases <database>_gw<n>, redis_dbs=$(TEST_REDIS_DBS), buckets <bucket>-gw<n>"
else
	@docker image inspect $(LOCAL_IMAGE) >/dev/null 2>&1 || $(STACK_BUILD)
	$(STACK_COMPOSE) up --detach --wait --wait-timeout 300 postgres redis s3
	for bucket in $(TEST_S3_BUCKET) $(TEST_WORKER_BUCKETS); do $(STACK_COMPOSE) run --rm -e S3_TEST_BUCKET=$$bucket s3-init || exit 1; done
	$(STACK_COMPOSE) exec -T -e TEST_POSTGRES_DBS="$(TEST_POSTGRES_DB) $(TEST_WORKER_DATABASES)" postgres sh -c '$(CREATE_TEST_DATABASES)'
endif
	@# Migrate the test database to head, so a scoped run on a new database finds every table.
	@# Each xdist worker rebuilds its own database from empty when its session starts.
	ENVIRONMENT=test $(TEST_ENV) $(PYTHON) -c 'from tests.mock_environment import apply_mock_environment; apply_mock_environment(); from alembic import command; from tests.migration_helpers import alembic_config; command.upgrade(alembic_config(), "head")'

test-drop: check-docker check-env
ifeq ($(SHARED_TEST_STACK),1)
	$(SHARED_COMPOSE) exec -T postgres sh -c 'for database in $(TEST_POSTGRES_DB) $(TEST_WORKER_DATABASES); do dropdb -U "$$POSTGRES_USER" --if-exists --force "$$database" || exit 1; done'
	@$(SHARED_REDIS_DB_TOOL) free "$(WORKTREE_SLUG)" $(addprefix $(WORKTREE_SLUG)/,$(TEST_WORKER_IDS))
else
	@echo "test-drop only removes a linked worktree's database from the shared test stack."
endif

test-all: test-up
	@$(FULL_SUITE_LOCK) env RUN_INTEGRATION_TESTS=1 ENVIRONMENT=test $(TEST_ENV) $(PYTHON) -m pytest $(PYTEST_XDIST)

structure-check:
	$(PYTHON) tool/ci/module_structure.py

rules-check:
	$(PYTHON) tool/ci/code_rules.py

validate: format-check lint type-check structure-check rules-check test-unit

contract-sync:
	@$(PYTHON) -m tool.contracts.sync_contract "$(CONTRACTS_DIR)"

contract-diff: check-docker
	@$(CONTRACT_SCHEMA_ENV) $(PYTHON) -m tool.contracts.contract_check diff

contract-check: check-docker
	@$(CONTRACT_SCHEMA_ENV) $(PYTHON) -m tool.contracts.contract_check check

create-super-admin: check-env
	@test -n "$(EMAIL)" || { echo "Usage: make create-super-admin EMAIL=<address> [EMERGENCY_EMAIL=<address>]"; exit 1; }
	@$(STACK_HOST_ENV) $(PYTHON) -m tool.local.create_first_super_admin --email "$(EMAIL)" $(if $(EMERGENCY_EMAIL),--emergency-email "$(EMERGENCY_EMAIL)")

seed-check:
	@$(PYTHON) -m tool.seed.validate_catalog_seed
	@$(PYTHON) -m tool.seed.validate_legal_seed
	@$(PYTHON) -m tool.seed.validate_reports_seed
