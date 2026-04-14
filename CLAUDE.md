# CLAUDE.md — AutoDiag Platform

> Agentic AI & 3D Digital Twin Vehicle Diagnostic Platform
> Built with Claude Code | 100% MIT / Apache 2.0 / BSD Licensed Stack

---

## 1. Architecture Overview

AutoDiag is a **modular monolith** (Phase 1): all backend services in a single FastAPI process with strict internal interfaces. Frontend uses **Tauri 2** wrapping **Next.js 16** + **React Three Fiber** for 3D digital twin. Backend is the single source of truth; frontend is a rendering surface only.

### Five-Stage Diagnostic Pipeline

```
CONNECT → SCAN → DIAGNOSE → VISUALIZE → REPAIR & LEARN
  │          │        │           │             │
  OBD-II    ECU     Multi-     3D Twin      Bayesian KG
  auto-     enum    agent      highlight    + DPO pairs
  detect    DTCs    LangGraph  + explode    + ACE loop
```

### Core Principles

1. **Backend-Centric**: All AI reasoning, RAG retrieval, diagnostic logic live in Python backend
2. **Contract-Driven**: JSON-RPC 2.0 over WebSocket for all cross-boundary messages
3. **Engine-Agnostic 3D**: Backend emits abstract commands (`highlight_part`, `focus_part`, `explode_assembly`). Zero knowledge of Three.js
4. **Audit by Default**: Every agent action, tool call, retrieval, technician interaction is logged
5. **Offline-First**: Full functionality without internet via Ollama + cached Qdrant + PostgreSQL/AGE

---

## 2. Tech Stack & Versions

### License Rule: STRICTLY MIT / Apache 2.0 / BSD only. Zero copyleft in distributed code.

> Full stack table: ENGG_DOC.md Section 11

**Core stack**: Tauri 2.10 (MIT) | Next.js 16 (MIT) | React Three Fiber 9.5 (MIT) | FastAPI 0.115+ (MIT) | LangGraph 1.1.6 (MIT) | Ollama/Qwen3-8B (MIT/Apache 2.0) | Qdrant 1.17 (Apache 2.0) | Apache AGE (Apache 2.0) | PostgreSQL 17 | NATS JetStream (Apache 2.0)

**AI/ML**: LiteLLM (MIT) — cloud/local failover | BGE-M3 (MIT) — dense+sparse embeddings | ColQwen2.5 (MIT) — visual multi-vector | bge-reranker-v2-m3 (MIT) | PyOD (BSD-2) — IsolationForest | Unsloth (Apache 2.0) — DPO fine-tuning

**OBD-II**: pyserial (BSD-3) — ELM327 | udsoncan (MIT) — UDS/ISO-14229 | cantools (MIT) — DBC decode | python-can (LGPL-3.0)* — dynamic import only

**3D Pipeline**: @react-three/drei (MIT) | Zustand 5.x (MIT) | gltf-transform (MIT) | @react-spring/three (MIT)

> *python-can LGPL-3.0: dynamically imported. Run CAN connector as separate process with IPC if needed.
> **Blender GPL-2.0: authoring tool only. NOT distributed. GLBs are not derivative works.

---

## 3. Repo Map

```
autodiag-platform/
├─ CLAUDE.md                     # ← YOU ARE HERE
├─ BRIDGE_CONTRACT.md            # WebSocket JSON-RPC 2.0 message schemas
├─ README.md
├─ Makefile
├─ docker-compose.yml
├─ .claude/
│  ├─ settings.json
│  ├─ settings.local.json        # → .gitignore this
│  ├─ commands/
│  │  ├─ review.md               # /review — code review on diff
│  │  ├─ deploy.md               # /deploy — build + push
│  │  ├─ test-all.md             # /test-all — full test suite
│  │  ├─ bootstrap.md            # /bootstrap — scaffold new module
│  │  └─ document.md             # /document — auto-generate docs
│  ├─ skills/
│  │  ├─ r3f-twin/
│  │  │  ├─ SKILL.md             # R3F 3D digital twin patterns
│  │  │  ├─ references/          # Shader docs, part hierarchy spec
│  │  │  └─ scripts/             # GLB validation, part registry tests
│  │  ├─ obd-diag/
│  │  │  ├─ SKILL.md             # OBD-II / CAN protocol patterns
│  │  │  └─ references/          # DTC code tables, PID formulas
│  │  ├─ langgraph-agents/
│  │  │  ├─ SKILL.md             # Agent architecture, state management
│  │  │  └─ references/          # DiagnosticState schema, routing rules
│  │  ├─ knowledge-graph/
│  │  │  ├─ SKILL.md             # Apache AGE patterns, Bayesian updating
│  │  │  └─ references/          # Cypher queries, 3-graph schema
│  │  └─ blender-pipeline/
│  │     ├─ SKILL.md             # Custom properties, export, validation
│  │     └─ scripts/             # assign_metadata.py, validate_model.py
│  ├─ hooks/
│  │  ├─ pre-commit-secrets.sh   # Secret scanning before commit
│  │  └─ post-tool-lint.sh       # Auto-lint after file writes
│  └─ agents/
│     ├─ code-reviewer.yml
│     ├─ test-writer.yml
│     └─ security-auditor.yml
├─ backend/
│  ├─ pyproject.toml
│  ├─ main.py                    # FastAPI entrypoint (WS + REST)
│  ├─ core/
│  │  ├─ interfaces/
│  │  │  ├─ agent_interface.py   # ABC: execute(state) -> state
│  │  │  ├─ tool_interface.py    # ABC: run(params) -> result
│  │  │  ├─ memory_interface.py  # ABC: store/retrieve/search
│  │  │  └─ vehicle_interface.py # ABC: connect/read_dtcs/read_pid
│  │  ├─ engine.py               # LangGraph StateGraph builder
│  │  ├─ state.py                # DiagnosticState TypedDict
│  │  ├─ bridge.py               # WebSocket JSON-RPC 2.0 server
│  │  ├─ event_bus.py            # NATS JetStream async pub/sub
│  │  └─ registry.py             # Plugin discovery + DI
│  ├─ agents/
│  │  ├─ supervisor_agent.py     # Intent classify + route
│  │  ├─ diagnostic_agent.py     # DTC analysis + root cause (ReAct)
│  │  ├─ troubleshoot_agent.py   # Step-by-step repair procedures
│  │  ├─ sensor_agent.py         # Anomaly detection (threshold/z-score/IForest)
│  │  ├─ knowledge_agent.py      # Agentic multimodal RAG
│  │  └─ skills/
│  │     └─ DiagnosticSkills.md  # Versioned agent skill specifications
│  ├─ mcp_servers/
│  │  ├─ manuals_server.py       # search_manual, search_diagram, get_torque_specs
│  │  ├─ obd_server.py           # read_dtcs, read_sensor, read_vin
│  │  ├─ parts_server.py         # search_parts, cross_reference
│  │  └─ history_server.py       # search_cases, log_repair
│  ├─ adapters/
│  │  ├─ llm_router.py           # Cloud/local failover via LiteLLM
│  │  ├─ qwen_cloud_adapter.py   # Qwen3-Plus API
│  │  └─ ollama_adapter.py       # Qwen3-8B local
│  ├─ services/
│  │  ├─ ingestion/              # PDF → chunk → embed → Qdrant pipeline
│  │  └─ connector/              # OBD-II / CAN adapter (ELM327 + CANable)
│  ├─ knowledge_graph/
│  │  ├─ bayesian_updater.py     # P_new = α × obs + (1−α) × P_old
│  │  ├─ decision_trace.py       # Episodic graph DecisionTrace CRUD
│  │  ├─ precedent_retrieval.py  # Hybrid GraphRAG: embed→vector→graph→rank
│  │  ├─ ace_reflector.py        # ACE loop: Generator → Reflector → Curator
│  │  └─ cooccurrence_miner.py   # FP-Growth DTC association rules
│  ├─ vehicle_profiles/          # YAML per make/model/year
│  ├─ knowledge_base/
│  │  ├─ manuals/inbox/          # DROP PDFs HERE → auto-ingested
│  │  ├─ seed_data/              # DTC database, common failure patterns
│  │  └─ dpo_pairs/              # Technician correction pairs (optional)
│  └─ tests/
│     ├─ unit/
│     ├─ integration/
│     └─ e2e/
├─ client/
│  ├─ src-tauri/
│  │  ├─ src/main.rs             # Tauri entry, serial port access
│  │  ├─ tauri.conf.json
│  │  └─ Cargo.toml
│  ├─ src/
│  │  ├─ app/                    # Next.js App Router
│  │  │  ├─ layout.tsx           # Root layout, WS provider
│  │  │  ├─ page.tsx             # Session home
│  │  │  └─ session/[id]/page.tsx
│  │  ├─ components/
│  │  │  ├─ twin/                # ← 3D DIGITAL TWIN COMPONENTS
│  │  │  │  ├─ VehicleScene.tsx  # R3F Canvas root
│  │  │  │  ├─ VehicleModel.tsx  # GLB loader + part registry builder
│  │  │  │  ├─ PartMesh.tsx      # Individual part w/ highlight shader
│  │  │  │  ├─ PartHighlighter.tsx # Severity-coded material swap
│  │  │  │  ├─ ExplodedView.tsx  # Spring-animated disassembly
│  │  │  │  ├─ XRayMaterial.tsx  # Fresnel transparency shader
│  │  │  │  ├─ CameraController.tsx # Orbit + fly-to-part
│  │  │  │  └─ shaders/
│  │  │  │     ├─ xray.glsl      # F = (1 - |dot(N,V)|)^p
│  │  │  │     ├─ highlightPulse.glsl
│  │  │  │     └─ cutaway.glsl
│  │  │  ├─ panels/
│  │  │  │  ├─ ChatPanel.tsx     # AI chat + thumbs up/down + correction
│  │  │  │  ├─ DTCPanel.tsx      # DTC list with severity badges
│  │  │  │  ├─ SensorDashboard.tsx # Live PID gauges
│  │  │  │  ├─ WorkflowPanel.tsx # Repair step-by-step with 3D sync
│  │  │  │  └─ AuditPanel.tsx    # Session audit trail
│  │  │  └─ ui/                  # shadcn/ui components
│  │  ├─ hooks/
│  │  │  ├─ useBridge.ts         # WebSocket JSON-RPC client
│  │  │  ├─ useSession.ts
│  │  │  ├─ useTelemetry.ts
│  │  │  └─ use3DCommands.ts     # 3D action queue consumer
│  │  ├─ store/
│  │  │  ├─ sessionStore.ts      # Zustand: session + diagnoses
│  │  │  ├─ telemetryStore.ts    # Zustand: live PIDs + anomalies
│  │  │  └─ sceneStore.ts        # Zustand: 3D command queue + part registry
│  │  ├─ lib/bridge/             # WS client + JSON-RPC helpers
│  │  └─ types/                  # Zod schemas for all contracts
│  └─ public/assets/vehicles/    # GLB models + metadata JSONs
│     ├─ manifest.json           # VIN pattern → asset path mapping
│     ├─ toyota_corolla_2020/
│     │  ├─ vehicle.glb          # Optimized GLB with custom properties
│     │  ├─ vehicle_profile.yaml # Sensor thresholds, PID definitions
│     │  ├─ dtc_mesh_map.json    # DTC code → part_uid[] mapping
│     │  └─ disassembly_sequences.json
│     └─ generic_sedan/          # Fallback model
└─ assets/                       # Shared 3D models (Docker volume mount)
```

---

## 4. Blender 3D Asset Pipeline

> Full spec: ENGG_DOC.md Section 3 | Skill: `.claude/skills/blender-pipeline/SKILL.md`

**Part ID Pattern**: `{DOMAIN}.{SYSTEM}.{SUBSYSTEM}.{ASSEMBLY}.{COMPONENT}.{INSTANCE}`
Example: `PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1`. Prefix queries: `PWR.ENG.*` = all engine parts.

**7-Level Hierarchy**: Vehicle → Domain(5-7) → System(15-25) → Subsystem(40-70) → Assembly(100-200) → Component(300-800) → Fastener(LOD-gated)

**Required Custom Properties** (per mesh): `part_uid`, `display_name`, `domain`, `system`, `subsystem`, `related_dtcs` (JSON string). Optional: `part_number`, `related_pids`, `connected_parts`, `disassembly_group`, `torque_spec`, `material_zone`.

**Data Flow**: `Blender obj['part_uid'] → glTF extras → node.userData → buildPartRegistry() → Map<string, PartEntry>`

**Export**: glTF Binary (.glb), Custom Properties ENABLED, MeshOpt compression (not Draco), 100K-200K triangles.
**Optimize**: `gltf-transform optimize vehicle.glb vehicle_opt.glb --compress meshopt --texture-compress webp`

---

## 5. Naming Conventions & Style

### Python (Backend)

- **Files**: `snake_case.py` — `diagnostic_agent.py`, `bayesian_updater.py`
- **Classes**: `PascalCase` — `DiagnosticAgent`, `ELM327Client`
- **Functions**: `snake_case` — `read_dtcs()`, `update_on_confirmation()`
- **Constants**: `UPPER_SNAKE` — `SUPERVISOR_PROMPT`, `SEVERITY_COLORS`
- **Type hints**: Required on all function signatures. Use `TypedDict` for state.
- **Imports**: stdlib → third-party → local, separated by blank lines
- **Docstrings**: Google style, required on all public methods

### TypeScript (Frontend)

- **Files**: `PascalCase.tsx` for components, `camelCase.ts` for hooks/stores/utils
- **Components**: `PascalCase` — `VehicleModel`, `PartHighlighter`
- **Hooks**: `useCamelCase` — `useBridge`, `use3DCommands`
- **Stores**: `camelCaseStore.ts` — `sceneStore.ts`, `sessionStore.ts`
- **Types**: `PascalCase` interfaces — `PartEntry`, `HighlightEntry`, `FocusTarget`
- **Zod schemas**: `camelCaseSchema` in `types/` directory
- **CSS**: Tailwind utility classes only (no custom CSS files)

### Commit Messages

```
feat(agents): add diagnostic agent ReAct loop
fix(twin): correct part registry traversal for nested meshes
refactor(bridge): extract JSON-RPC parser to lib
test(sensor): add z-score anomaly detection unit tests
docs(blender): update custom properties schema table
chore(deps): bump qdrant-client to 1.17
```

---

## 6. Testing Requirements

### Coverage Targets

- **Backend agents**: 80%+ — every agent.execute() with mock LLM responses
- **Core interfaces**: 100% — all ABCs must have contract tests
- **Bridge/WebSocket**: Integration tests with mock client
- **3D components**: Snapshot tests for shader output, unit tests for registry builder
- **Knowledge graph**: Bayesian updater math verified with known inputs

### Test Categories

```bash
# Unit tests (fast, no external deps)
pytest backend/tests/unit/ -v

# Integration tests (requires Docker services)
pytest backend/tests/integration/ -v

# E2E: mock OBD → scan → diagnose → highlight → explode → feedback loop
pytest backend/tests/e2e/ -v

# Frontend
cd client && npm run test
```

### Test Patterns

- Mock LLM responses with deterministic JSON fixtures
- Mock OBD-II with ELM327 simulator (backend/tests/fixtures/elm327_responses.json)
- Test DiagnosticState transitions independently of agents
- Test Bayesian updater convergence: P_new = α × obs + (1−α) × P_old where α = 2/(n+1)
- Test DTC-to-mesh mapping resolves correctly for all entries in dtc_mesh_map.json

### Verification Rule

**Never mark done without proof.** Run tests, check logs, compare expected vs actual. Ask: "Would a senior engineer approve this?"

---

## 7. Git Workflow & Branch Strategy

```
main ← stable, passing CI, deployable
  └─ develop ← integration branch
       ├─ feat/obd-elm327-wrapper
       ├─ feat/langgraph-supervisor
       ├─ feat/r3f-part-registry
       ├─ fix/bayesian-updater-alpha
       └─ refactor/bridge-jsonrpc
```

- Feature branches from `develop`, PR with tests passing
- Squash merge to develop, conventional commit message
- Tag releases: `v0.1.0-skeleton`, `v0.2.0-obd-3d`, `v0.3.0-agents`, `v0.4.0-learning`, `v1.0.0`

---

## 8. Security & Compliance

### CAN Bus Safety — CRITICAL

- **READ-ONLY by default**. No write commands to CAN bus without explicit technician confirmation + audit log
- OBD-II Mode 03/07/09 (read DTCs/VIN) = SAFE. Mode 04 (clear DTCs) = REQUIRES CONFIRMATION
- UDS WriteDataByIdentifier / RoutineControl = BLOCKED unless safety override enabled
- All CAN frames logged with timestamp, source ECU, arbitration ID

### Secrets Management

- **Never store secrets in CLAUDE.md or any committed file**
- Use `.env.example` as template, actual `.env` in `.gitignore`
- `settings.local.json` → `.gitignore`
- PreCommit hook scans for API keys, tokens, passwords
- MCP scope: minimum permissions only

### Input Sanitization

- All WebSocket messages validated against Zod schemas before processing
- SQL parameters always parameterized (never string interpolation in Cypher queries)
- File upload paths sanitized — no path traversal
- Rate limit WebSocket: max 60 messages/minute per session

### Vibe Coding Security Checklist

Before every PR, verify:
- [ ] No hardcoded secrets, tokens, or API keys
- [ ] No secrets leaking through logs, errors, or API responses
- [ ] .env files in .gitignore
- [ ] API keys server-side only (not exposed to Tauri webview)
- [ ] CORS configured for localhost only (Tauri origin)
- [ ] Dependencies scanned (`pip audit`, `npm audit`)
- [ ] No default credentials or example configs in production
- [ ] Debug mode disabled in production builds
- [ ] All routes require auth (WebSocket session token)
- [ ] No IDOR vulnerabilities (session-scoped data access)
- [ ] Tokens stored securely (not in localStorage)
- [ ] Error responses don't expose internal details
- [ ] Endpoints return minimum necessary data
- [ ] Sensitive actions (clear DTCs) require confirmation step

---

## 9. Agent Architecture

### LangGraph Engine — Supervisor + 4 Specialists

```
                    ┌─────────────┐
                    │  Supervisor  │ ← Intent classify + route
                    │  (Router)    │
                    └──────┬──────┘
            ┌──────────────┼──────────────┐──────────────┐
            ▼              ▼              ▼              ▼
     ┌─────────────┐ ┌──────────┐ ┌──────────┐ ┌──────────────┐
     │ Diagnostic   │ │ Trouble- │ │ Sensor   │ │ Knowledge    │
     │ Agent        │ │ shoot    │ │ Agent    │ │ Agent        │
     │ (ReAct)      │ │ Agent    │ │ (Stats)  │ │ (Multimodal  │
     │              │ │          │ │          │ │  RAG)        │
     └─────────────┘ └──────────┘ └──────────┘ └──────────────┘
            │              │              │              │
            └──────────────┴──────────────┴──────────────┘
                                   │
                            Back to Supervisor
```

### DiagnosticState (TypedDict) — Single Source of Truth

Key fields: `messages`, `session_id`, `vin`, `make`, `model`, `year`, `vehicle_profile_id`, `dtc_codes`, `sensor_readings`, `sensor_history`, `anomaly_flags`, `diagnoses`, `selected_part_uid`, `repair_steps`, `feedback_history`, `next_agent`, `audit_log`.

### Human-in-Loop Confidence Gate

```
confidence ≥ 0.85  →  Auto-act: highlight 3D twin, proceed to troubleshoot
0.65 ≤ conf < 0.85 →  Human gate: present top-3 alternatives, require confirmation
confidence < 0.65  →  Escalate: flag novel/uncertain, technician decides
```

### Tools Available to Agents

- `obd_scanner` — read DTCs, PIDs, VIN via MCP
- `dtc_resolver` — DTC code → part_uid[] via dtc_mesh_map.json
- `kg_query` — Cypher queries against 3 Apache AGE graphs
- `precedent_retrieval` — Hybrid GraphRAG over Episodic graph
- `manual_search` — Dual-index RAG (text BGE-M3 + visual ColQwen2.5)
- `sensor_anomaly_check` — Threshold + Z-score + IsolationForest

---

## 10. Three-Graph Knowledge System

### Semantic Graph (`autodiag_semantic`)
- DTC → CAUSED_BY → Component (Bayesian-weighted edges)
- DTC → CO_OCCURS_WITH → DTC (FP-Growth association rules)
- Component → PART_OF → System → PART_OF → Domain

### Episodic Graph (`autodiag_episodic`)
- DecisionTrace nodes: what was decided, why, alternatives considered, outcome
- (DecisionTrace)-[:AFFECTS]->(Component)
- (DecisionTrace)-[:HAS_OUTCOME]->(Outcome)

### Procedural Graph (`autodiag_procedural`)
- DiagnosticSkill → HAS_VERSION → SkillVersion → USED_IN → DecisionTrace
- Tracks per-version success rates per vehicle class

### Bayesian Edge Update Formula

```
P_new = α × observation + (1 − α) × P_old
α = 2 / (n + 1)     # learning rate shrinks as evidence grows
observation = 1.0    # confirmation
observation = 0.0    # denial
```

### ACE Self-Learning Loop

```
Repair outcome → Reflector (min 3 data points) → Curator (5-gate validation) → Human review → New SkillVersion
```

---

## 11. WebSocket Bridge Contract

Direction: `Client→BE` or `BE→Client`. Protocol: JSON-RPC 2.0.

Key methods:
- `user_message` (C→B): text, selected_part_uid?, session_id
- `scan_request` (C→B): scan_type: full|quick|live
- `part_selected` (C→B): part_uid + full metadata from registry
- `feedback` (C→B): diagnosis_id, rating:1-5, correction?
- `highlight_parts` (B→C): part_uids[], severity, pulse_speed
- `focus_part` (B→C): part_uid, zoom_level, animate
- `explode_to_part` (B→C): target_part_uid, up_to_step
- `ai_response` (B→C): text, confidence, diagnoses[], citations[]

Full schema: see `BRIDGE_CONTRACT.md`

---

## 12. Build Phases (Execute Sequentially)

> Full build sequence with prompts: ENGG_DOC.md Section 13

**Phase 1: Skeleton (Days 1-3)** — Monorepo init, core interfaces, DiagnosticState TypedDict, FastAPI WS endpoint, Next.js + R3F Canvas + Zustand stores. Verify WS connection with wscat.

**Phase 2: OBD-II + 3D Model (Days 4-10)** — ELM327 wrapper (pyserial), OBD MCP server, first GLB with 30+ tagged parts, dtc_mesh_map.json, VehicleModel.tsx part registry, PartHighlighter, CameraController fly-to-part, XRayMaterial Fresnel, manifest.json VIN auto-detect.

**Phase 3: AI Agents + RAG (Days 11-22)** — LLM router (LiteLLM), supervisor + diagnostic agent, LangGraph engine wired to WS bridge, ingestion pipeline (watchdog → pypdf → BGE-M3 → ColQwen2.5 → Qdrant), knowledge agent multimodal RAG, troubleshoot agent with explode_to_part.

**Phase 4: Self-Learning + Feedback (Days 23-32)** — ExplodedView spring animations, ChatPanel with feedback, Bayesian KG updater, SensorDashboard + sensor agent (threshold/z-score/IForest), seed Apache AGE graphs, DTC co-occurrence mining.

**Phase 5: Polish + Deploy (Days 33-40)** — docker-compose, 2+ more vehicle profiles, integration tests (full pipeline), security hardening, Tauri build (Linux + Windows), documentation.

---

## 13. Context Management

| Context Usage | Action |
|---------------|--------|
| 0–50% | Work freely |
| 50–70% | Monitor token usage |
| 70–80% | Run `/compact` |
| 70–90% | Run `/compact` |
| 90%+ | `/clear` is mandatory |

---

## 14. Anti-Patterns — DO NOT

- **500+ line CLAUDE.md** — causes context bloat. Link, don't duplicate. Keep under 500 lines
- **Vague instructions** — "Write good code" is useless. Be specific: "All agents must return DiagnosticState"
- **Replicating docs** — Link to `BRIDGE_CONTRACT.md`, don't paste the full schema here
- **No test guidance** — leads to skipped tests. Every phase must have verification steps
- **No error patterns** — assertistent handling. Define what happens on LLM timeout, WS disconnect, CAN bus error
- **GPL contamination** — triple-check every new dependency's license before adding
- **Writing to CAN bus** — unless explicitly confirmed by technician with audit trail
- **Hardcoding VIN/vehicle logic** — always go through manifest.json + vehicle_profile.yaml
- **Bulk-loading all skills** — skills are retrieved selectively per task, never all at once
- **Skipping confidence gate** — never auto-act below 0.85 confidence for safety systems

---

## 15. Pro Tips

- **Subagents**: Use for parallel research (e.g., simultaneous KG query + RAG retrieval)
- **Skills + prompts**: For heavy instructions, use `.claude/skills/` with SKILL.md + references/ + scripts/
- **settings.local.json**: Git-ignore it. Use for local LLM endpoints, dev ports, debug flags
- **Hooks + deterministic**: Skills for AI reasoning, hooks for deterministic enforcement (lint, secret scan)
- **`/init`**: Auto-generate CLAUDE.md sections from codebase analysis
- **MeshOpt over Draco**: Faster decode, better GPU cache, preserves glTF extras
- **NATS JetStream**: Use for decoupling agent → 3D commands (don't block on WS send)
- **Qdrant multi-vector**: ColQwen2.5 produces 128 vectors per page — use multi-vector search
- **Apache AGE**: Cypher on PostgreSQL — no separate graph DB to manage. Same conn string
- **PyOD IForest contamination=0.05**: 5% expected anomaly rate. Tune per vehicle class if needed

---

## 16. Key Formulas Quick Reference

- **Fresnel X-ray**: `F = (1 - |dot(N,V)|)^p` (p=2.0-3.0) → `shaders/xray.glsl`
- **Highlight pulse**: `emissive = 0.3 + 0.7 × (sin(t × speed × π) × 0.5 + 0.5)` → `PartMesh.tsx`
- **Bayesian update**: `P_new = α × obs + (1−α) × P_old, α=2/(n+1)` → `bayesian_updater.py`
- **Z-score anomaly**: `z = (x − μ) / σ, flag if |z| > 3.0` → `sensor_agent.py`
- **Isolation Forest**: `s(x) = 2^(-E(h(x))/c(n))`, contamination=0.05 → `sensor_agent.py`
- **RRF merge**: `RRF(d) = Σ(1/(k + rank_r(d))), k=60` → `knowledge_agent.py`
- **Precedent rank**: `0.6×semantic + 0.2×entity + 0.1×policy + 0.1×recency` → `precedent_retrieval.py`
- **Co-occurrence gates**: `support ≥ 0.02, confidence ≥ 0.50, lift ≥ 2.0` → `cooccurrence_miner.py`

---

## 17. Docker Services

```yaml
services:
  ollama:     # port 11434, GPU passthrough
  qdrant:     # port 6333, persistent volume
  postgres:   # port 5432, Apache AGE extension loaded
  nats:       # port 4222, JetStream enabled
  backend:    # port 8765, depends_on all above
```

Hardware minimum: i5/Ryzen 5, 16GB RAM, 256GB SSD, ELM327 USB adapter.
Recommended: i7/Ryzen 7, 32GB RAM, RTX 4060 8GB, 512GB NVMe, CANable 2.0.

---

*Reference: Full engineering specification in `ENGG_DOC.md`. Bridge contract in `BRIDGE_CONTRACT.md`.*
*License compliance verified: zero copyleft in distributed application code.*
