---
description: Run full backend pytest suite, then client npm tests
allowed-tools: Bash(pytest:*), Bash(cd:*), Bash(npm:*), Bash(. *), Read
---

# /test-all — AutoDiag Full Test Sweep

Run the complete test suite across backend and client. Report a single
consolidated pass/fail summary at the end.

## Step 1 — Backend (pytest)

Run from repo root:

```bash
cd backend && . .venv/bin/activate && pytest tests/ -v --tb=short
```

Notes:
- Use `-v` for per-test visibility.
- If the venv is missing, tell the user to run `make setup` instead of trying
  to create it yourself.
- Capture failing test names verbatim — do not paraphrase tracebacks.

## Step 2 — Client (npm test)

```bash
cd client && npm test -- --run
```

- The `--run` flag forces a single non-watch pass (vitest convention).
- If `node_modules/` is missing, instruct the user to run `make setup-client`.

## Step 3 — Report

Output a compact summary:

```
BACKEND : <passed>/<total>   (<duration>)
CLIENT  : <passed>/<total>   (<duration>)
RESULT  : PASS | FAIL
```

If anything failed, list each failing test as `path::test_name — one-line reason`.
Do **not** attempt to fix failures — only report them.
