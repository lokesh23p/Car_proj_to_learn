# AutoDiag Platform

> Agentic AI & 3D Digital Twin Vehicle Diagnostic Platform
> Built with Claude Code · 100% MIT / Apache 2.0 / BSD licensed stack

AutoDiag is a modular monolith pairing a FastAPI + LangGraph backend with a
Tauri 2 + Next.js 16 + React Three Fiber client. The backend owns all
reasoning (multi-agent diagnosis, multimodal RAG, Bayesian knowledge graph),
while the client renders a live 3D digital twin synced via JSON-RPC 2.0 over
WebSocket.

## Five-Stage Diagnostic Pipeline

```
CONNECT → SCAN → DIAGNOSE → VISUALIZE → REPAIR & LEARN
```

OBD-II auto-detect → ECU/DTC enum → multi-agent LangGraph reasoning →
3D part highlight & explode → Bayesian KG + ACE self-learning loop.

## Repository Layout

```
avds-platform/
├─ backend/    FastAPI · LangGraph · MCP servers · KG · ingestion
├─ client/     Tauri 2 · Next.js 16 · R3F digital twin
├─ assets/     Shared 3D models (Docker volume mount)
├─ .claude/    Skills, commands, hooks, agents
└─ docs/       Engineering specs and contracts
```

See `CLAUDE.md` for the full architecture and build phases, and
`BRIDGE_CONTRACT.md` for WebSocket message schemas.

## Quick Start

```bash
cp .env.example .env       # then fill in secrets
make setup                 # install backend + client deps
make docker-up             # start Ollama, Qdrant, Postgres+AGE, NATS
make dev-backend           # terminal 1
make dev-client            # terminal 2
```

## Testing

```bash
make test                  # backend + client
make lint
```

## License

Application code is distributed under permissive licenses only
(MIT / Apache 2.0 / BSD). No copyleft dependencies ship with the
distributed binaries. See `CLAUDE.md` §2 for the full license rule.
