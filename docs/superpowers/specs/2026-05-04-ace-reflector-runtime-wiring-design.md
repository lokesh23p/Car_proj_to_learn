# ACE Reflector Runtime Wiring — Design Spec

**Date:** 2026-05-04
**Branch:** troubleshoot_mod
**Checklist item:** ACE Loop Implementation Checklist §1

---

## Problem

`run_reflection(age_client)` exists as a standalone module function but is never called in runtime. Proposals (`PendingProposal` nodes with `status='pending'`) only appear when the function is invoked manually. The ACCUMULATE→CURATE→EVOLVE loop therefore never progresses past Bayesian edge updates.

---

## Goal

Wire the reflector into backend runtime so `PendingProposal` nodes appear automatically, and so the function can be triggered on demand during simulator/dev testing.

---

## Architecture

**Option chosen:** New standalone module `backend/core/ace_scheduler.py` — an `ACEScheduler` class with `start()` / `stop()`, initialized from `main.py` lifespan alongside the AGE client. Follows the same lifecycle pattern as `backend/services/ingestion/watcher.py`.

### File surface

| File | Change |
|---|---|
| `backend/core/ace_scheduler.py` | **New** — `ACEScheduler` class, `ReflectionStatus` dataclass |
| `backend/main.py` | Wire `start()` / `stop()` in lifespan; add two HTTP debug routes |
| `backend/core/bridge.py` | Add `record_outcome()` call in `handle_feedback` and `handle_repair_completed` |
| `backend/tests/unit/test_ace_scheduler.py` | **New** — unit tests |

---

## Section 1: `ACEScheduler` Class

### State

```python
@dataclass
class ReflectionStatus:
    last_run_at: float | None        # epoch seconds; None = never run
    last_trigger: str | None         # "timer" | "batch" | "manual"
    last_proposals_count: int        # proposals emitted in last run
    last_proposal_ids: list[str]     # IDs from last run
    last_status: str                 # "ok" | "error" | "already_running" | "idle"
    last_error: str | None           # exception message if status="error"
    outcome_counter: int             # outcomes written since last reflection
```

### Env vars

| Var | Default | Meaning |
|---|---|---|
| `ACE_REFLECTION_INTERVAL_HOURS` | `24` | Time-based cadence in hours |
| `ACE_REFLECTION_BATCH_THRESHOLD` | `5` | Outcome count that triggers immediate reflection |

### Loop logic

The scheduler runs a single `asyncio.Task` (created via `asyncio.create_task` in `start()`). The loop sleeps in **60-second ticks** rather than one long sleep, keeping shutdown responsive.

```
while True:
    await asyncio.sleep(60)
    if now - last_run_at >= TIME_INTERVAL:
        await _fire(trigger="timer")
    elif outcome_counter >= BATCH_THRESHOLD:
        await _fire(trigger="batch")
```

`_fire(trigger)` checks an `asyncio.Lock` non-blocking via `lock.locked()`:
- If `lock.locked()` is True → log and return (another run is in progress).
- Otherwise → `async with self._lock:` call `run_reflection(age_client)`, update `ReflectionStatus`, reset `outcome_counter`.

### Outcome counting

```python
def record_outcome(self) -> None:
    """Called by bridge after each outcome write. Plain sync, no lock needed."""
    self._status.outcome_counter += 1
```

No lock required — the asyncio event loop is single-threaded. The method is a no-op if the scheduler was never started (null guard on `self._age_client`).

### Public interface

```python
class ACEScheduler:
    def start(self, age_client: AsyncAGEClient) -> None
    async def stop(self) -> None
    async def run_now(self, trigger: str = "manual") -> ReflectionStatus
    def record_outcome(self) -> None
    def get_status(self) -> ReflectionStatus
```

### Error handling

- `run_reflection` raising any exception → sets `last_status="error"`, logs full traceback, does **not** crash the scheduler loop.
- AGE unavailable at startup → `start()` stores `None` for `age_client`; `record_outcome()` and `run_now()` return gracefully with `last_status="error"`.
- Retry/backoff: not implemented in the loop itself (keeps it simple); each 60s tick is a natural retry floor for transient AGE failures.

### Logging

Each `_fire()` call emits a structured log line:

```
[ACEScheduler] run start | trigger=timer | outcome_counter=7
[ACEScheduler] run complete | trigger=timer | duration=1.24s | proposals=3 | ids=[...]
[ACEScheduler] run error | trigger=batch | error=<msg>
[ACEScheduler] run skipped | reason=already_running
```

---

## Section 2: Integration Points

### `main.py` lifespan

**Startup** (after AGE client is opened):
```python
from backend.core.ace_scheduler import get_ace_scheduler
get_ace_scheduler().start(_age_client_instance)
```

**Shutdown** (in `finally` block, before AGE client close):
```python
await get_ace_scheduler().stop()
```

Module-level singleton getter (mirrors existing `get_event_bus()` pattern):
```python
_scheduler: ACEScheduler | None = None
def get_ace_scheduler() -> ACEScheduler: ...
```

### `main.py` HTTP debug routes

```python
@app.post("/debug/run_reflection")
async def debug_run_reflection() -> dict:
    """Trigger reflection immediately. Returns structured result."""
    # Returns: {trigger, status, proposals_count, proposal_ids, error}

@app.get("/debug/reflection_status")
async def debug_reflection_status() -> dict:
    """Return last run metadata."""
```

Both routes are guarded: if `get_ace_scheduler()` has no age_client (KG unavailable), they return HTTP 503 with `{"status": "error", "error": "AGE client not available"}`.

### `bridge.py` — two call sites only

```python
# handle_feedback — after update_outcome succeeds:
get_ace_scheduler().record_outcome()

# handle_repair_completed — after update_outcome succeeds:
get_ace_scheduler().record_outcome()
```

No other changes to bridge.py. Existing fail-soft behavior is preserved.

---

## Section 3: Tests

**File:** `backend/tests/unit/test_ace_scheduler.py`

All tests use `pytest-asyncio`, mock `run_reflection` via `AsyncMock`, and do not touch AGE or the real episodic graph.

| Test | Covers |
|---|---|
| `test_batch_trigger_fires_at_threshold` | N `record_outcome()` calls → `run_reflection` called once |
| `test_batch_trigger_does_not_fire_below_threshold` | N-1 calls → no reflection |
| `test_timer_trigger_fires_when_interval_elapsed` | Mocked time past interval → fires on next tick |
| `test_timer_does_not_fire_before_interval` | Time not elapsed → no fire |
| `test_counter_resets_after_reflection` | After batch fire, `outcome_counter` returns to 0 |
| `test_lock_prevents_concurrent_runs` | Second `run_now()` while first in progress → `already_running` |
| `test_manual_trigger_returns_structured_response` | `run_now("manual")` returns correct count + IDs |
| `test_age_unavailable_returns_error_payload` | `run_reflection` raises → `status="error"`, no crash |
| `test_record_outcome_noop_when_not_started` | Null guard — no exception when scheduler not started |

---

## Acceptance Criteria

- New `PendingProposal` nodes with `status='pending'` appear in `autodiag_procedural` after running the simulator through 5+ feedback/repair-completed cycles, without any manual script call.
- `POST /debug/run_reflection` returns `{"status": "ok", "proposals_count": N, ...}`.
- `GET /debug/reflection_status` returns last run metadata.
- All 9 unit tests pass.
- Existing unit and integration tests are unaffected.

---

## Out of Scope

- Curator wiring (ACE checklist §2 — separate task).
- Outcome status canonicalization (ACE checklist §3 — separate task).
- Persistent scheduler state across restarts (in-memory only for now).
- NATS JetStream integration (Phase 5).
