---
description: Code review on current git diff — license, tests, security
argument-hint: "[base-ref]  (default: HEAD)"
allowed-tools: Bash(git diff:*), Bash(git log:*), Bash(git status:*), Read, Grep, Glob
---

# /review — AutoDiag Code Review

Run a thorough code review on the **current diff** against `${ARGUMENTS:-HEAD}`.
Report findings as a punch list grouped by severity (BLOCKER / MAJOR / MINOR / NIT).

## Step 1 — Collect the diff

Run in parallel:

- `git status --short`
- `git diff ${ARGUMENTS:-HEAD} --stat`
- `git diff ${ARGUMENTS:-HEAD}`
- `git log --oneline -10`

## Step 2 — Audit against AutoDiag rules

For every changed file, check:

### License compliance (BLOCKER if violated — see CLAUDE.md §2)

- No new dependency under GPL / LGPL / AGPL / MPL / SSPL / EPL.
- `python-can` is allowed **only** as a dynamic import in an isolated process.
- Blender exports (`*.glb`) are tooling output, not source, and never link GPL code.
- Flag any `import`, `require`, `from … import`, `Cargo.toml`, `package.json`,
  or `pyproject.toml` change that introduces a copyleft package.

### Test coverage (MAJOR if missing)

- New agent → unit test in `backend/tests/unit/` with mocked LLM.
- New tool / MCP method → integration test in `backend/tests/integration/`.
- New `DiagnosticState` field → state-transition test.
- New 3D component → snapshot or registry test under `client/`.
- Bayesian / statistical code → numeric test with known inputs.

### Security (BLOCKER for secrets, MAJOR for the rest — see CLAUDE.md §8)

- Hardcoded secrets: API keys, tokens, passwords, connection strings.
- CAN-bus writes without an explicit confirmation + audit log path.
- WebSocket payloads not validated by a Zod / Pydantic schema.
- Cypher / SQL built via string interpolation (must be parameterized).
- File paths from user input without traversal protection.
- CORS opened beyond `localhost` / `tauri://localhost`.
- Errors leaking internal stack traces or file paths to the client.

### Architecture & style (MAJOR / MINOR)

- Backend remains the single source of truth — no diagnostic logic in `client/`.
- 3D commands stay engine-agnostic (`highlight_part`, `focus_part`, …).
- Confidence gate respected: no auto-act below 0.85 for safety-relevant calls.
- Naming follows CLAUDE.md §5 (snake_case py, PascalCase tsx, etc.).
- Type hints on every Python signature; Zod schemas on every WS message.
- No new file > 500 lines without a clear reason.

## Step 3 — Report

Output a single review with:

1. **Summary** — one sentence on overall risk.
2. **Findings** — grouped by severity, each entry: `path:line — issue — fix`.
3. **Required follow-ups** — concrete TODOs the author must do before merge.
4. **Approve / Request changes** — final verdict.

Be specific. Cite file paths and line numbers. No vague "consider refactoring".
