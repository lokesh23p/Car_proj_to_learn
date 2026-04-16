"""Watchdog-based inbox monitor for automatic PDF ingestion.

Watches ``knowledge_base/manuals/inbox/`` for new ``.pdf`` files.  On
detection it moves the file to ``processing/``, runs the ten-stage
ingestion pipeline, then emits a ``manual_ingested`` event via the NATS
event bus so the UI can show a toast notification.

Concurrency model
-----------------
``watchdog`` uses a background OS thread. The ingestion pipeline is
CPU-heavy (PDF parsing, ML inference). To avoid blocking the asyncio event
loop both the file-event dispatch and the pipeline execution run in the
default ``ThreadPoolExecutor`` via ``loop.run_in_executor``.  The NATS
publish call (async) is scheduled on the event loop with
``asyncio.run_coroutine_threadsafe``.

Usage::

    from backend.services.ingestion.watcher import InboxWatcher
    from backend.services.ingestion.pipeline import IngestionPipeline

    pipeline = IngestionPipeline()
    watcher  = InboxWatcher(pipeline)
    watcher.start(loop=asyncio.get_event_loop())

    # ... inside FastAPI shutdown handler:
    watcher.stop()
"""
from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any, Callable, Coroutine, Optional

from watchdog.events import FileCreatedEvent, FileSystemEventHandler  # type: ignore[import]
from watchdog.observers import Observer  # type: ignore[import]

from backend.services.ingestion.pipeline import IngestionPipeline, IngestionResult

logger = logging.getLogger(__name__)

# Seconds to wait after a PDF appears before processing (guards partial writes)
_SETTLE_DELAY = 1.0

OnCompleteCallback = Callable[[IngestionResult], Coroutine[Any, Any, None]]


class _PDFEventHandler(FileSystemEventHandler):
    """Watchdog handler: reacts to new PDFs in the inbox directory."""

    def __init__(
        self,
        pipeline: IngestionPipeline,
        loop: asyncio.AbstractEventLoop,
        on_complete: Optional[OnCompleteCallback] = None,
    ) -> None:
        super().__init__()
        self._pipeline = pipeline
        self._loop = loop
        self._on_complete = on_complete
        # Guard against double-firing for the same path
        self._in_flight: set[str] = set()

    # watchdog calls this from a background thread
    def on_created(self, event: FileCreatedEvent) -> None:  # type: ignore[override]
        if event.is_directory:
            return
        path = Path(str(event.src_path))
        if path.suffix.lower() != ".pdf":
            return
        key = str(path)
        if key in self._in_flight:
            return
        self._in_flight.add(key)

        logger.info("InboxWatcher: new PDF detected → %s", path.name)

        # Schedule processing on the event loop's thread-pool executor
        asyncio.run_coroutine_threadsafe(
            self._process(path), self._loop
        )

    async def _process(self, path: Path) -> None:
        """Settle → pipeline → callback, all non-blocking to the loop."""
        await asyncio.sleep(_SETTLE_DELAY)

        try:
            result: IngestionResult = await asyncio.get_event_loop().run_in_executor(
                None, self._pipeline.process_document, path
            )
            logger.info("InboxWatcher: ingestion complete — %s", result)

            if self._on_complete is not None:
                await self._on_complete(result)

        except Exception as exc:  # noqa: BLE001
            logger.exception("InboxWatcher: pipeline failed for %s: %s", path.name, exc)
        finally:
            self._in_flight.discard(str(path))


class InboxWatcher:
    """Monitor the inbox directory and trigger ingestion for each new PDF.

    Args:
        pipeline: Configured :class:`~pipeline.IngestionPipeline` instance.
        inbox_dir: Directory to watch.  Defaults to the pipeline's inbox.
        bus: Optional :class:`~backend.core.event_bus.EventBus`.  When
             provided, emits a ``ingestion.manual_ingested`` event on
             completion so the UI can display a toast.
    """

    def __init__(
        self,
        pipeline: IngestionPipeline,
        inbox_dir: Optional[Path] = None,
        bus: Any = None,
    ) -> None:
        self._pipeline = pipeline
        self._inbox_dir = inbox_dir or pipeline._inbox_dir  # noqa: SLF001
        self._bus = bus
        self._observer: Optional[Observer] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    # ── lifecycle ─────────────────────────────────────────────────────────────

    def start(self, loop: Optional[asyncio.AbstractEventLoop] = None) -> None:
        """Start the watchdog observer thread.

        Args:
            loop: Running asyncio event loop.  Defaults to the current loop
                  (``asyncio.get_event_loop()``).  Must be running at the
                  time on_complete callbacks fire.
        """
        if self._observer is not None:
            logger.warning("InboxWatcher.start() called while already running — ignoring.")
            return

        self._loop = loop or asyncio.get_event_loop()
        handler = _PDFEventHandler(
            pipeline=self._pipeline,
            loop=self._loop,
            on_complete=self._on_complete,
        )

        self._observer = Observer()
        self._observer.schedule(handler, str(self._inbox_dir), recursive=False)
        self._observer.start()

        logger.info("InboxWatcher: watching %s", self._inbox_dir)

    def stop(self) -> None:
        """Stop the watchdog observer and join its thread."""
        if self._observer is None:
            return
        self._observer.stop()
        self._observer.join(timeout=10)
        self._observer = None
        logger.info("InboxWatcher: stopped.")

    def is_running(self) -> bool:
        """Return True if the observer thread is alive."""
        return self._observer is not None and self._observer.is_alive()

    # ── internal callback ─────────────────────────────────────────────────────

    async def _on_complete(self, result: IngestionResult) -> None:
        """Emit ``ingestion.manual_ingested`` on the NATS bus if configured."""
        if self._bus is None:
            return
        try:
            payload = {
                "vehicle": result.vehicle,
                "source_file": result.source_file,
                "pages": result.pages,
                "chunks": result.chunks,
                "tables": result.tables,
                "status": result.status,
                "time_taken": round(result.time_taken, 2),
                "timestamp": time.time(),
            }
            await self._bus.publish("ingestion.manual_ingested", payload)
            logger.debug("InboxWatcher: published manual_ingested for %s", result.source_file)
        except Exception as exc:  # noqa: BLE001
            logger.warning("InboxWatcher: failed to publish event: %s", exc)
