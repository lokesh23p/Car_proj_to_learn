"""ACE Scheduler - background worker that periodically invokes run_reflection().

Two triggers:
- Timer: every ACE_REFLECTION_INTERVAL_HOURS hours (default 24).
- Batch: every ACE_REFLECTION_BATCH_THRESHOLD new outcomes (default 5).

Also exposes run_now() for manual/dev triggering via HTTP.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("autodiag.core.ace_scheduler")

_DEFAULT_INTERVAL_HOURS = 24
_DEFAULT_BATCH_THRESHOLD = 5
_TICK_SECONDS = 60


@dataclass
class ReflectionStatus:
    """In-memory state of the last reflection run."""

    last_run_at: float | None = None
    last_trigger: str | None = None
    last_proposals_count: int = 0
    last_proposal_ids: list[str] = field(default_factory=list)
    last_status: str = "idle"
    last_error: str | None = None
    outcome_counter: int = 0
    last_curation_status: str = "idle"
    last_curated_count: int = 0
    last_curator_approved_count: int = 0
    last_curator_rejected_count: int = 0
    last_curator_gate_failures: dict[int, int] = field(default_factory=dict)
    last_curation_error: str | None = None


class ACEScheduler:
    """Background reflector scheduler."""

    def __init__(self) -> None:
        self._age_client: Any | None = None
        self._status = ReflectionStatus()
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._timer_baseline = time.time()
        self._interval_seconds = (
            int(os.getenv("ACE_REFLECTION_INTERVAL_HOURS", str(_DEFAULT_INTERVAL_HOURS)))
            * 3600
        )
        self._batch_threshold = int(
            os.getenv("ACE_REFLECTION_BATCH_THRESHOLD", str(_DEFAULT_BATCH_THRESHOLD))
        )

    def start(self, age_client: Any | None) -> None:
        """Arm the background loop. Call from main.py lifespan startup."""
        self._age_client = age_client
        if age_client is None:
            logger.info("ACEScheduler not started: AGE client unavailable")
            return
        if self._task is not None and not self._task.done():
            logger.info("ACEScheduler already started")
            return
        self._task = asyncio.create_task(self._loop())
        logger.info(
            "ACEScheduler started (interval=%ds, batch_threshold=%d)",
            self._interval_seconds,
            self._batch_threshold,
        )

    async def stop(self) -> None:
        """Cancel the background loop and wait for it to exit."""
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._age_client = None
        logger.info("ACEScheduler stopped")

    def record_outcome(self) -> None:
        """Increment the outcome counter. No-op if scheduler was not started."""
        if self._age_client is None:
            return
        self._status.outcome_counter += 1

    def get_status(self) -> ReflectionStatus:
        """Return current in-memory status."""
        return self._status

    async def run_now(self, trigger: str = "manual") -> ReflectionStatus:
        """Trigger a reflection run immediately. Safe to call concurrently."""
        return await self._fire(trigger)

    async def run_due_once(self) -> ReflectionStatus:
        """Evaluate timer and batch triggers once.

        This is the same decision used by the background loop, exposed so unit
        tests can verify cadence behavior without waiting for real time.
        """
        now = time.time()
        last = self._status.last_run_at or self._timer_baseline
        if now - last >= self._interval_seconds:
            return await self._fire("timer")
        if self._status.outcome_counter >= self._batch_threshold:
            return await self._fire("batch")
        return self._status

    async def _loop(self) -> None:
        """Main scheduler loop."""
        while True:
            try:
                await asyncio.sleep(_TICK_SECONDS)
                await self.run_due_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("ACEScheduler: unexpected error in loop")

    async def _fire(self, trigger: str) -> ReflectionStatus:
        """Execute one reflection run under the concurrency lock."""
        if self._lock.locked():
            logger.info("[ACEScheduler] run skipped | reason=already_running")
            self._status.last_status = "already_running"
            return self._status

        if self._age_client is None:
            logger.warning("[ACEScheduler] run skipped | reason=no_age_client")
            self._status.last_status = "error"
            self._status.last_error = "AGE client not available"
            return self._status

        async with self._lock:
            logger.info(
                "[ACEScheduler] run start | trigger=%s | outcome_counter=%d",
                trigger,
                self._status.outcome_counter,
            )
            started = time.time()
            try:
                from backend.knowledge_graph.reflector import run_reflection

                proposals = await run_reflection(self._age_client)
                await self._run_curation()
                duration = time.time() - started
                self._status.last_run_at = time.time()
                self._status.last_trigger = trigger
                self._status.last_proposals_count = len(proposals)
                self._status.last_proposal_ids = [p.proposal_id for p in proposals]
                self._status.last_status = "ok"
                self._status.last_error = None
                self._status.outcome_counter = 0
                logger.info(
                    "[ACEScheduler] run complete | trigger=%s | duration=%.2fs "
                    "| proposals=%d | ids=%s",
                    trigger,
                    duration,
                    len(proposals),
                    self._status.last_proposal_ids,
                )
            except Exception as exc:  # noqa: BLE001
                self._status.last_run_at = time.time()
                self._status.last_trigger = trigger
                self._status.last_status = "error"
                self._status.last_error = str(exc)
                logger.exception(
                    "[ACEScheduler] run error | trigger=%s | error=%s",
                    trigger,
                    exc,
                )
        return self._status

    async def _run_curation(self) -> None:
        """Run curator after a successful reflection batch and record metrics."""
        try:
            from backend.knowledge_graph.curator import run_curation

            verdicts = await run_curation(self._age_client)
            approved = sum(1 for verdict in verdicts if verdict.approved)
            rejected = len(verdicts) - approved
            gate_failures: dict[int, int] = {}
            for verdict in verdicts:
                if verdict.failed_gate is None:
                    continue
                gate_failures[verdict.failed_gate] = (
                    gate_failures.get(verdict.failed_gate, 0) + 1
                )

            self._status.last_curation_status = "ok"
            self._status.last_curated_count = len(verdicts)
            self._status.last_curator_approved_count = approved
            self._status.last_curator_rejected_count = rejected
            self._status.last_curator_gate_failures = gate_failures
            self._status.last_curation_error = None
            logger.info(
                "[ACEScheduler] curation complete | verdicts=%d | approved=%d "
                "| rejected=%d | gate_failures=%s",
                len(verdicts),
                approved,
                rejected,
                gate_failures,
            )
        except Exception as exc:  # noqa: BLE001
            self._status.last_curation_status = "error"
            self._status.last_curation_error = str(exc)
            logger.exception("[ACEScheduler] curation error | error=%s", exc)


_scheduler: ACEScheduler | None = None


def get_ace_scheduler() -> ACEScheduler:
    """Return the process-wide ACEScheduler singleton."""
    global _scheduler
    if _scheduler is None:
        _scheduler = ACEScheduler()
    return _scheduler
