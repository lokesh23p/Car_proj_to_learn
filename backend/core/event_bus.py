"""In-memory async event bus.

Phase 1 placeholder for the eventual NATS JetStream backend. The interface
mirrors what NATS will expose so callers (agents, bridge, ingestion) don't
need to change when we swap implementations in Phase 5.

Subjects are dot-delimited strings (``diagnostic.dtc.detected``,
``twin.highlight.requested``, …) following the NATS convention so the
later cutover is mechanical.
"""
from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

logger = logging.getLogger(__name__)

Handler = Callable[[str, dict[str, Any]], Awaitable[None]]


class EventBus:
    """Async fan-out pub/sub keyed by dot-delimited subject.

    Handlers are invoked concurrently via ``asyncio.gather``. Exceptions in
    a handler are logged and swallowed so one bad subscriber does not break
    the others — same semantics NATS will give us later.
    """

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Handler]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def subscribe(self, subject: str, handler: Handler) -> None:
        """Register ``handler`` for ``subject``."""
        async with self._lock:
            self._subscribers[subject].append(handler)
        logger.debug("event_bus: subscribed to %s (%d handlers)", subject, len(self._subscribers[subject]))

    async def unsubscribe(self, subject: str, handler: Handler) -> None:
        """Remove ``handler`` from ``subject``. No-op if absent."""
        async with self._lock:
            if subject in self._subscribers and handler in self._subscribers[subject]:
                self._subscribers[subject].remove(handler)

    async def publish(self, subject: str, payload: dict[str, Any]) -> None:
        """Fan out ``payload`` to every handler subscribed to ``subject``."""
        handlers = list(self._subscribers.get(subject, ()))
        if not handlers:
            return
        results = await asyncio.gather(
            *(h(subject, payload) for h in handlers),
            return_exceptions=True,
        )
        for h, r in zip(handlers, results, strict=True):
            if isinstance(r, Exception):
                logger.exception("event_bus: handler %s raised on %s: %s", h, subject, r)

    def subscriber_count(self, subject: str) -> int:
        """Return the number of handlers registered for ``subject``."""
        return len(self._subscribers.get(subject, ()))

    async def reset(self) -> None:
        """Drop every subscription. Intended for tests."""
        async with self._lock:
            self._subscribers.clear()


_default_bus: EventBus | None = None


def get_event_bus() -> EventBus:
    """Return the process-wide default event bus."""
    global _default_bus
    if _default_bus is None:
        _default_bus = EventBus()
    return _default_bus
