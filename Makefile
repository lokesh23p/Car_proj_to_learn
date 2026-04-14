# AutoDiag — top-level developer Makefile
# Targets: setup | dev | test | lint | docker-up | docker-down

.PHONY: help setup setup-backend setup-client dev dev-backend dev-client \
        test test-backend test-client lint lint-backend lint-client \
        docker-up docker-down clean

PYTHON ?= python
PIP    ?= pip
NPM    ?= npm

help:
	@echo "AutoDiag — common targets"
	@echo "  make setup        Install backend + client dependencies"
	@echo "  make dev          Run backend and client in dev mode"
	@echo "  make test         Run backend and client test suites"
	@echo "  make lint         Run linters on backend and client"
	@echo "  make docker-up    Start Ollama, Qdrant, Postgres+AGE, NATS"
	@echo "  make docker-down  Stop docker services"

# ── setup ────────────────────────────────────────────────────
setup: setup-backend setup-client

setup-backend:
	cd backend && $(PYTHON) -m venv .venv && \
	. .venv/bin/activate && \
	$(PIP) install --upgrade pip && \
	$(PIP) install -e ".[dev]"

setup-client:
	cd client && $(NPM) install

# ── dev ──────────────────────────────────────────────────────
dev:
	@echo "Run 'make dev-backend' and 'make dev-client' in two terminals."

dev-backend:
	cd backend && . .venv/bin/activate && \
	uvicorn main:app --host 0.0.0.0 --port 8765 --reload

dev-client:
	cd client && $(NPM) run dev

# ── test ─────────────────────────────────────────────────────
test: test-backend test-client

test-backend:
	cd backend && . .venv/bin/activate && pytest -v

test-client:
	cd client && $(NPM) run test

# ── lint ─────────────────────────────────────────────────────
lint: lint-backend lint-client

lint-backend:
	cd backend && . .venv/bin/activate && \
	ruff check . && \
	mypy .

lint-client:
	cd client && $(NPM) run lint

# ── docker ───────────────────────────────────────────────────
docker-up:
	docker compose up -d

docker-down:
	docker compose down

# ── clean ────────────────────────────────────────────────────
clean:
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +
	find . -type d -name ".pytest_cache" -prune -exec rm -rf {} +
	find . -type d -name ".ruff_cache" -prune -exec rm -rf {} +
	find . -type d -name ".mypy_cache" -prune -exec rm -rf {} +
