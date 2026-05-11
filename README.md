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

---

## Prerequisites

Before cloning the repo, make sure every tool below is installed and reachable
from your terminal. Open a **new** PowerShell / Terminal window after each
install so the updated PATH takes effect.

### 1. Python 3.11+

**Windows** — download and run the installer from https://www.python.org/downloads/  
During install, tick **"Add Python to PATH"** on the first screen. Then verify:

```powershell
python --version    # expected: Python 3.11.x or higher
```

**macOS**
```bash
brew install python@3.11
python3 --version
```

**Linux (Ubuntu/Debian)**
```bash
sudo apt update && sudo apt install python3.11 python3.11-venv python3-pip -y
python3 --version
```

---

### 2. Node.js 18+ and npm

npm is **bundled with Node.js** — installing Node gives you both.  
The recommended way on any OS is via the official installer or a version manager.

**Windows** — download and run the LTS installer from https://nodejs.org/  
The installer adds both `node` and `npm` to your PATH automatically.

**macOS**
```bash
brew install node
```

**Linux (Ubuntu/Debian)**
```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install nodejs -y
```

After installing, open a **new terminal** and verify:

```powershell
node --version    # expected: v18.x or higher
npm --version     # expected: 9.x or higher
```

> **Common issue:** If `npm` is not recognised after installing Node, close all
> terminal windows completely and reopen — the PATH update only applies to new
> shells.

---

### 3. Docker Desktop

Required to run Ollama, Qdrant, PostgreSQL+AGE, and NATS locally.

Download from https://www.docker.com/products/docker-desktop/ and follow the
installer. Once installed, start Docker Desktop and wait for the whale icon in
the system tray to turn solid (engine is running). Verify:

```bash
docker --version
docker compose version
```

---

### Prerequisites summary

| Tool | Minimum version | Check command |
|------|----------------|---------------|
| Python | 3.11+ | `python --version` |
| Node.js | 18+ | `node --version` |
| npm | 9+ | `npm --version` |
| Docker Desktop | latest | `docker --version` |

---

## Quick Start (if you have `make`)

```bash
cp .env.example .env       # fill in secrets
make setup                 # install backend + client deps
make docker-up             # start all Docker services
make dev-backend           # terminal 1
make dev-client            # terminal 2
```

```bash
make test                  # run all tests
make lint                  # run all linters
```

---

## Manual Setup (no `make` required)

Use this path if you are on Windows without `make`, or prefer explicit commands.
All commands are run from the **repo root** (`avds-platform/`) unless noted.

### Step 1 — Copy environment file

**Windows (PowerShell)**
```powershell
Copy-Item .env.example .env
```

**macOS / Linux**
```bash
cp .env.example .env
```

Open `.env` and fill in your secrets (API keys, DB passwords, etc.).

---

### Step 2 — Start Docker services

Ollama, Qdrant, PostgreSQL+AGE, and NATS all run in Docker.

```bash
docker compose up -d
```

To stop them later:

```bash
docker compose down
```

---

### Step 3 — Set up the Python backend

#### 3a. Create a virtual environment

**Windows (PowerShell)**
```powershell
python -m venv backend\.venv
```

**macOS / Linux**
```bash
python3 -m venv backend/.venv
```

#### 3b. Activate the virtual environment

**Windows (PowerShell)**
```powershell
backend\.venv\Scripts\Activate.ps1
```

> If you get an execution-policy error, run:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

**Windows (Command Prompt)**
```cmd
backend\.venv\Scripts\activate.bat
```

**macOS / Linux**
```bash
source backend/.venv/bin/activate
```

Your prompt should now show `(.venv)`.

#### 3c. Install backend dependencies

```bash
pip install --upgrade pip
pip install -e "backend/.[dev]"
```

#### 3d. Remove GPL transitive dependencies (required)

FlagEmbedding pulls in `ir_datasets` and related packages that carry GPL-2.0
licenses. These are not needed at runtime and must be removed to keep the stack
MIT/Apache/BSD only.

```bash
pip uninstall -y ir_datasets warc3-wet warc3-wet-clueweb09 trec-car-tools unlzw3 zlib-state inscriptis
```

> Re-run this command any time you upgrade backend dependencies.

---

### Step 4 — Set up the frontend client

```bash
cd client
npm install
cd ..
```

---

### Step 5 — Initialise the knowledge graph (first run only)

With the virtual environment still active and Docker services running:

**Windows (PowerShell)**
```powershell
backend\.venv\Scripts\python.exe -m backend.scripts.init_knowledge_graph
```

**macOS / Linux**
```bash
python -m backend.scripts.init_knowledge_graph
```

This creates the three Apache AGE graphs, seeds DTC/Component data, and builds indexes.

---

### Step 6 — Run the application

Open **two separate terminals** and activate the virtual environment in the backend terminal.

**Terminal 1 — Backend (FastAPI + LangGraph)**

*Windows (PowerShell)*
```powershell
backend\.venv\Scripts\uvicorn.exe backend.main:app --host 0.0.0.0 --port 8765 --reload --reload-dir backend
```

*macOS / Linux*
```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8765 --reload --reload-dir backend
```

The API and WebSocket server will be available at `http://localhost:8765`.

**Terminal 2 — Frontend (Next.js)**

```bash
cd client
npm run dev
```

The UI will be available at `http://localhost:3000`.

---

## Testing

### Backend tests

**Windows (PowerShell)**
```powershell
backend\.venv\Scripts\pytest.exe -v --rootdir=backend backend/tests
```

**macOS / Linux**
```bash
pytest -v --rootdir=backend backend/tests
```

### Frontend tests

```bash
cd client
npm run test
```

---

## Linting

### Backend

**Windows (PowerShell)**
```powershell
backend\.venv\Scripts\ruff.exe check backend
backend\.venv\Scripts\mypy.exe backend
```

**macOS / Linux**
```bash
ruff check backend
mypy backend
```

### Frontend

```bash
cd client
npm run lint
```

---

## License

Application code is distributed under permissive licenses only
(MIT / Apache 2.0 / BSD). No copyleft dependencies ship with the
distributed binaries. See `CLAUDE.md` §2 for the full license rule.
