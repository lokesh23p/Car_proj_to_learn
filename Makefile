# AutoDiag — top-level developer Makefile
# Targets: setup | dev | test | lint | docker-up | docker-down

.PHONY: help setup setup-backend setup-client purge-gpl dev dev-backend dev-client \
        test test-backend test-client lint lint-backend lint-client \
        docker-up docker-down init-kg clean

PYTHON ?= python
NPM    ?= npm

# ── venv Python/pip/uvicorn paths (Windows: Scripts\, Unix: bin/) ────────────
ifeq ($(OS),Windows_NT)
    VENV_BIN := backend/.venv/Scripts
else
    VENV_BIN := backend/.venv/bin
endif

VENV_PYTHON  := $(VENV_BIN)/python
VENV_PIP     := $(VENV_BIN)/pip
VENV_UVICORN := $(VENV_BIN)/uvicorn
VENV_PYTEST  := $(VENV_BIN)/pytest
VENV_RUFF    := $(VENV_BIN)/ruff
VENV_MYPY    := $(VENV_BIN)/mypy

help:
	@echo "AutoDiag — common targets"
	@echo "  make setup        Install backend + client dependencies"
	@echo "  make dev          Run backend and client in dev mode"
	@echo "  make test         Run backend and client test suites"
	@echo "  make lint         Run linters on backend and client"
	@echo "  make docker-up    Start Ollama, Qdrant, Postgres+AGE, NATS"
	@echo "  make docker-down  Stop docker services"
	@echo "  make init-kg      Create AGE graphs, seed DTCs/Components, create indexes"

# ── setup ────────────────────────────────────────────────────
setup: setup-backend setup-client

setup-backend:
	$(PYTHON) -m venv backend/.venv
	$(VENV_PIP) install --upgrade pip
	$(VENV_PIP) install -e "backend/.[dev]"
	$(VENV_PIP) uninstall -y ir_datasets warc3-wet warc3-wet-clueweb09 \
	    trec-car-tools unlzw3 zlib-state inscriptis || true

# Strips GPL-2.0 transitive deps pulled in by FlagEmbedding→ir_datasets.
# FlagEmbedding inference does not touch ir_datasets; the purge is safe.
# Re-run after any backend dependency upgrade.
purge-gpl:
	$(VENV_PIP) uninstall -y ir_datasets warc3-wet warc3-wet-clueweb09 \
	    trec-car-tools unlzw3 zlib-state inscriptis || true

setup-client:
	cd client && $(NPM) install

# ── dev ──────────────────────────────────────────────────────
dev:
	@echo "Run 'make dev-backend' and 'make dev-client' in two terminals."

dev-backend:
	$(VENV_UVICORN) backend.main:app --host 0.0.0.0 --port 8765 --reload --reload-dir backend

dev-client:
	cd client && $(NPM) run dev

# ── test ─────────────────────────────────────────────────────
test: test-backend test-client

test-backend:
	$(VENV_PYTEST) -v --rootdir=backend backend/tests

test-client:
	cd client && $(NPM) run test

# ── lint ─────────────────────────────────────────────────────
lint: lint-backend lint-client

lint-backend:
	$(VENV_RUFF) check backend
	$(VENV_MYPY) backend

lint-client:
	cd client && $(NPM) run lint

# ── docker ───────────────────────────────────────────────────
docker-up:
	docker compose up -d

docker-down:
	docker compose down

init-kg:
	$(VENV_PYTHON) -m backend.scripts.init_knowledge_graph

# ── clean ────────────────────────────────────────────────────
clean:
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +
	find . -type d -name ".pytest_cache" -prune -exec rm -rf {} +
	find . -type d -name ".ruff_cache" -prune -exec rm -rf {} +
	find . -type d -name ".mypy_cache" -prune -exec rm -rf {} +
