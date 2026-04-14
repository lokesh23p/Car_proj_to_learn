---
description: Scaffold a new backend module (folder, __init__, interface, impl, test)
argument-hint: "<module_name>  e.g. obd_scanner | bayesian_updater | knowledge_agent"
allowed-tools: Write, Read, Bash(ls:*), Glob
---

# /bootstrap — Scaffold a New Backend Module

Create a new backend module named `$ARGUMENTS`, following the conventions in
CLAUDE.md §3 and §5. Refuse and ask for clarification if `$ARGUMENTS` is empty,
contains spaces, uppercase letters, or hyphens (must be `snake_case`).

## Step 1 — Pick the right home

Map the module to its parent based on responsibility — ask the user if
ambiguous, do not guess:

| Responsibility                       | Parent                          |
|--------------------------------------|---------------------------------|
| LangGraph agent                      | `backend/agents/`               |
| MCP tool server                      | `backend/mcp_servers/`          |
| LLM / vendor adapter                 | `backend/adapters/`             |
| Ingestion / connector service        | `backend/services/<area>/`      |
| Knowledge-graph component            | `backend/knowledge_graph/`      |
| Cross-cutting core (state, bridge)   | `backend/core/`                 |

## Step 2 — Create files

Inside the chosen parent, create:

1. `__init__.py` — empty (the new module is a sub-package only if it owns
   multiple files; a single-file module skips this and lives directly in the
   parent).
2. `<module_name>.py` — implementation skeleton with:
   - Module docstring (what + why, one paragraph).
   - Imports stub (`from __future__ import annotations`, typing, structlog).
   - One class or function placeholder with full type hints and a
     `raise NotImplementedError` body.
3. The matching ABC in `backend/core/interfaces/<module_name>_interface.py`
   **only** if the module is a pluggable contract (agent, tool, adapter,
   memory, vehicle). Otherwise skip.
4. `backend/tests/unit/test_<module_name>.py` — one failing placeholder test
   asserting the implementation raises `NotImplementedError`, so the suite
   stays red until real code lands.

## Step 3 — Confirm

Print the list of files created with absolute paths, then remind the user to:

- Wire the module into `backend/core/registry.py` if it's a plugin.
- Add a one-line entry to the relevant CLAUDE.md section if the module
  introduces a new public surface.

Do **not** implement business logic. This command only scaffolds.
