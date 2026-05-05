"""Unit tests for the PDF-to-Qdrant ingestion pipeline.

All tests use:
  - A real 3-page test PDF (built in-memory via create_test_pdf)
  - Stub embedders (random vectors — no GPU / model weights required)
  - Mocked QdrantClient (verifies correct collection names and call count)
  - Real chunker, real pypdf/pdfplumber text+table extraction

Run:
    pytest backend/tests/unit/test_ingestion_pipeline.py -v
"""
from __future__ import annotations

import asyncio
import shutil
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest

from backend.tests.fixtures.create_test_pdf import (
    FIXTURE_PAGES,
    build_test_pdf_bytes,
    write_fixture_pdf,
)


# ── helpers ───────────────────────────────────────────────────────────────────


def _make_stub_qdrant() -> MagicMock:
    """Return a MagicMock QdrantClient with a tracked upsert method."""
    client = MagicMock()
    client.upsert = MagicMock()
    return client


def _make_pipeline(tmp_path: Path, qdrant_client: Any = None) -> Any:
    """Build an IngestionPipeline wired to *tmp_path* and a stub Qdrant client."""
    from backend.services.ingestion.pipeline import IngestionPipeline

    kb_root = tmp_path / "knowledge_base"
    (kb_root / "manuals" / "inbox").mkdir(parents=True)

    return IngestionPipeline(
        kb_root=kb_root,
        qdrant_client=qdrant_client or _make_stub_qdrant(),
    )


def _pdf_in_inbox(tmp_path: Path, name: str = "generic_dev_vehicle_service.pdf") -> Path:
    """Write the 3-page fixture PDF into the pipeline's inbox directory."""
    inbox = tmp_path / "knowledge_base" / "manuals" / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    dest = inbox / name
    dest.write_bytes(build_test_pdf_bytes(FIXTURE_PAGES))
    return dest


# ── test: chunker ─────────────────────────────────────────────────────────────


class TestHeaderAwareChunker:
    def test_produces_parent_and_child_chunks(self) -> None:
        from backend.services.ingestion.chunker import HeaderAwareChunker

        chunker = HeaderAwareChunker(parent_size=256, child_size=128,
                                     parent_overlap=32, child_overlap=16)
        pages = [
            {"page_number": 1, "text": "ENGINE OVERVIEW\n" + ("word " * 60)},
            {"page_number": 2, "text": "1.2 Torque Specs\n" + ("spec " * 60)},
        ]
        chunks = chunker.chunk_pages(pages)

        parents = [c for c in chunks if c.chunk_type == "parent"]
        children = [c for c in chunks if c.chunk_type == "child"]

        assert len(parents) >= 1, "Expected at least one parent chunk"
        assert len(children) >= len(parents), (
            "Each parent should produce at least one child chunk"
        )

    def test_child_references_parent(self) -> None:
        from backend.services.ingestion.chunker import HeaderAwareChunker

        chunker = HeaderAwareChunker(parent_size=200, child_size=80,
                                     parent_overlap=20, child_overlap=10)
        pages = [{"page_number": 1, "text": "word " * 100}]
        chunks = chunker.chunk_pages(pages)

        parents = {c.chunk_id: c for c in chunks if c.chunk_type == "parent"}
        children = [c for c in chunks if c.chunk_type == "child"]

        for child in children:
            assert child.parent_chunk_id in parents, (
                "Child must reference a valid parent chunk_id"
            )

    def test_section_path_populated(self) -> None:
        from backend.services.ingestion.chunker import HeaderAwareChunker

        chunker = HeaderAwareChunker()
        pages = [
            {
                "page_number": 1,
                "text": "IGNITION SYSTEM\nSome detail about spark plugs.",
            }
        ]
        chunks = chunker.chunk_pages(pages)
        # At least one chunk should carry the heading in its section_path
        paths = [c.section_path for c in chunks]
        assert any("IGNITION SYSTEM" in " ".join(p) for p in paths), (
            "Section heading should appear in at least one chunk's section_path"
        )

    def test_empty_pages_returns_empty(self) -> None:
        from backend.services.ingestion.chunker import HeaderAwareChunker

        chunker = HeaderAwareChunker()
        assert chunker.chunk_pages([]) == []
        assert chunker.chunk_pages([{"page_number": 1, "text": ""}]) == []

    def test_chunk_counts_real_fixture(self, tmp_path: Path) -> None:
        """Process the real 3-page fixture and verify chunk counts are sane."""
        from backend.services.ingestion.chunker import HeaderAwareChunker

        import pypdf

        pdf_path = write_fixture_pdf(tmp_path / "fixture.pdf")
        pages = []
        with open(pdf_path, "rb") as fh:
            reader = pypdf.PdfReader(fh)
            for i, page in enumerate(reader.pages, start=1):
                pages.append({"page_number": i, "text": page.extract_text() or ""})

        chunker = HeaderAwareChunker()
        chunks = chunker.chunk_pages(pages)

        parents = [c for c in chunks if c.chunk_type == "parent"]
        children = [c for c in chunks if c.chunk_type == "child"]

        assert len(parents) >= 1
        assert len(children) >= 1
        assert all(c.token_count > 0 for c in chunks)


# ── test: embedder stubs ──────────────────────────────────────────────────────


class TestEmbedderStubs:
    def test_text_embedder_stub_shape(self) -> None:
        from backend.services.ingestion.embedder import TextEmbedder

        emb = TextEmbedder()
        assert not emb.is_loaded
        results = emb.embed(["hello world", "torque spec"])
        assert len(results) == 2
        for r in results:
            assert "dense" in r and "sparse" in r
            assert r["dense"].shape == (1024,)
            assert r["dense"].dtype == np.float32

    def test_visual_embedder_stub_shape(self) -> None:
        from backend.services.ingestion.embedder import VisualEmbedder
        from PIL import Image

        emb = VisualEmbedder()
        assert not emb.is_loaded
        imgs = [Image.new("RGB", (100, 100)) for _ in range(2)]
        results = emb.embed(imgs)
        assert len(results) == 2
        for r in results:
            assert r.shape == (128, 128)
            assert r.dtype == np.float32

    def test_empty_input(self) -> None:
        from backend.services.ingestion.embedder import TextEmbedder, VisualEmbedder

        assert TextEmbedder().embed([]) == []
        assert VisualEmbedder().embed([]) == []


# ── test: table classification ────────────────────────────────────────────────


class TestTableClassification:
    def _classify(self, table: list) -> Any:
        from backend.services.ingestion.pipeline import IngestionPipeline

        return IngestionPipeline._classify_table(table)

    def test_torque_specs(self) -> None:
        table = [
            ["Component", "Torque (Nm)", "Notes"],
            ["Spark Plug", "25", "Use calibrated torque wrench"],
            ["Oil Drain Plug", "40", "Replace washer"],
        ]
        assert self._classify(table) == "torque_specs"

    def test_fuse_chart(self) -> None:
        table = [
            ["Fuse No.", "Ampere", "Circuit"],
            ["F1", "10A", "Engine Control Module"],
            ["F2", "15A", "Fuel Pump"],
        ]
        assert self._classify(table) == "fuse_chart"

    def test_pinout(self) -> None:
        table = [
            ["Pin", "Signal", "Connector"],
            ["A1", "GND", "ECU Main"],
            ["A2", "+12V", "ECU Main"],
        ]
        assert self._classify(table) == "pinout"

    def test_fluid_specs(self) -> None:
        table = [
            ["Fluid", "Capacity", "Grade"],
            ["Engine Oil", "4.2 litre", "0W-20"],
            ["Coolant", "6.6 litre", "SLLC"],
        ]
        assert self._classify(table) == "fluid_specs"

    def test_unclassified_returns_none(self) -> None:
        table = [
            ["Part Number", "Description", "Qty"],
            ["12345", "Bolt M6×20", "4"],
        ]
        assert self._classify(table) is None

    def test_none_cells_handled(self) -> None:
        table = [[None, "Torque", None], [None, "25 Nm", None]]
        assert self._classify(table) == "torque_specs"


# ── test: vehicle detection ───────────────────────────────────────────────────


class TestVehicleDetection:
    def _detect(self, filename: str) -> str:
        from backend.services.ingestion.pipeline import IngestionPipeline

        dummy = IngestionPipeline.__new__(IngestionPipeline)
        return dummy._detect_vehicle(Path(filename))

    def test_generic_dev_vehicle_2020(self) -> None:
        result = self._detect("generic_dev_vehicle_2020_service_manual.pdf")
        assert "generic" in result
        assert "2020" in result

    def test_honda_civic_2019(self) -> None:
        result = self._detect("2019_honda_civic_workshop.pdf")
        assert "honda" in result

    def test_unknown_returns_unknown(self) -> None:
        result = self._detect("random_document.pdf")
        assert result == "unknown"

    def test_vehicle_from_first_page_text(self) -> None:
        from backend.services.ingestion.pipeline import IngestionPipeline

        text = "Toyota Corolla 2020\nService Manual\n1.8L Engine Specifications"
        result = IngestionPipeline._detect_vehicle_from_text(text)
        assert result is not None
        assert "toyota" in result.lower()


# ── test: full pipeline with mocked Qdrant ────────────────────────────────────


class TestIngestionPipeline:
    def test_process_document_success(self, tmp_path: Path) -> None:
        """End-to-end pipeline run: verify result stats and Qdrant upsert calls."""
        qdrant = _make_stub_qdrant()
        pipeline = _make_pipeline(tmp_path, qdrant_client=qdrant)
        pdf = _pdf_in_inbox(tmp_path)

        # Mock rasterization to avoid needing a PDF renderer
        from PIL import Image

        with patch.object(
            pipeline, "_rasterize_pages",
            return_value=[Image.new("RGB", (100, 100)) for _ in range(3)]
        ):
            result = pipeline.process_document(pdf)

        assert result.status == "success"
        assert result.pages == 3
        assert result.chunks > 0
        assert result.images_embedded == 3
        assert result.time_taken > 0

        # Verify Qdrant was called with the correct collection names
        upsert_calls = qdrant.upsert.call_args_list
        collection_names = [call.kwargs.get("collection_name") for call in upsert_calls]
        assert "manuals_text" in collection_names
        assert "manuals_visual" in collection_names

    def test_file_moved_to_completed(self, tmp_path: Path) -> None:
        """After success the PDF must appear in completed/, not inbox/."""
        pipeline = _make_pipeline(tmp_path)
        pdf = _pdf_in_inbox(tmp_path)

        from PIL import Image

        with patch.object(
            pipeline, "_rasterize_pages",
            return_value=[Image.new("RGB", (100, 100)) for _ in range(3)]
        ):
            result = pipeline.process_document(pdf)

        assert result.status == "success"
        completed = tmp_path / "knowledge_base" / "manuals" / "completed" / pdf.name
        assert completed.exists(), "PDF should be in completed/ after success"
        assert not pdf.exists(), "PDF should no longer be in inbox/"

    def test_file_moved_to_failed_on_error(self, tmp_path: Path) -> None:
        """A pipeline crash must move the file to failed/ and write an error log."""
        qdrant = _make_stub_qdrant()
        qdrant.upsert.side_effect = RuntimeError("Qdrant connection refused")
        pipeline = _make_pipeline(tmp_path, qdrant_client=qdrant)
        pdf = _pdf_in_inbox(tmp_path)

        from PIL import Image

        with patch.object(
            pipeline, "_rasterize_pages",
            return_value=[Image.new("RGB", (100, 100)) for _ in range(3)]
        ):
            result = pipeline.process_document(pdf)

        assert result.status == "failed"
        failed = tmp_path / "knowledge_base" / "manuals" / "failed" / pdf.name
        assert failed.exists(), "PDF should be in failed/ after error"
        error_log = (
            tmp_path / "knowledge_base" / "manuals" / "failed"
            / f"{pdf.stem}.error.txt"
        )
        assert error_log.exists(), "Error sidecar file should be written"

    def test_vehicle_detected_from_filename(self, tmp_path: Path) -> None:
        pipeline = _make_pipeline(tmp_path)
        pdf = _pdf_in_inbox(tmp_path, name="generic_dev_vehicle_service.pdf")

        from PIL import Image

        with patch.object(
            pipeline, "_rasterize_pages",
            return_value=[Image.new("RGB", (100, 100)) for _ in range(3)]
        ):
            result = pipeline.process_document(pdf)

        assert "generic" in result.vehicle.lower()
        assert "2020" in result.vehicle

    def test_qdrant_upsert_vector_structure(self, tmp_path: Path) -> None:
        """Each text upsert point must carry 'dense' and 'sparse' vector keys."""
        qdrant = _make_stub_qdrant()
        pipeline = _make_pipeline(tmp_path, qdrant_client=qdrant)
        pdf = _pdf_in_inbox(tmp_path)

        from PIL import Image

        with patch.object(
            pipeline, "_rasterize_pages",
            return_value=[Image.new("RGB", (100, 100)) for _ in range(3)]
        ):
            pipeline.process_document(pdf)

        # Find the manuals_text upsert call and inspect points
        text_call = next(
            c for c in qdrant.upsert.call_args_list
            if c.kwargs.get("collection_name") == "manuals_text"
        )
        points = text_call.kwargs.get("points", [])
        assert len(points) > 0
        first_point = points[0]
        assert "dense" in first_point.vector
        assert "sparse" in first_point.vector

        # Visual points must carry 'image' multi-vector
        vis_call = next(
            c for c in qdrant.upsert.call_args_list
            if c.kwargs.get("collection_name") == "manuals_visual"
        )
        vis_points = vis_call.kwargs.get("points", [])
        assert len(vis_points) == 3  # one per page
        assert "image" in vis_points[0].vector


# ── test: watcher detects new PDF ─────────────────────────────────────────────


class TestInboxWatcher:
    def test_watcher_detects_new_pdf(self, tmp_path: Path) -> None:
        """Dropping a PDF into inbox must trigger pipeline.process_document."""
        pipeline = _make_pipeline(tmp_path)
        process_calls: list[Path] = []

        original = pipeline.process_document

        def _fake_process(path: Path):  # noqa: ANN202
            process_calls.append(path)
            # Still need to move the file so watcher doesn't retry
            dest = pipeline._completed_dir / path.name
            try:
                shutil.move(str(path), str(dest))
            except Exception:  # noqa: BLE001
                pass
            from backend.services.ingestion.pipeline import IngestionResult
            return IngestionResult(
                source_file=path.name,
                vehicle="toyota corolla 2020",
                pages=3, chunks=10, tables=1, images_embedded=3,
                time_taken=0.1,
            )

        pipeline.process_document = _fake_process  # type: ignore[method-assign]

        from backend.services.ingestion.watcher import InboxWatcher

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        watcher = InboxWatcher(pipeline, inbox_dir=pipeline._inbox_dir)
        try:
            watcher.start(loop=loop)

            # Write PDF to inbox _after_ watcher is running
            inbox = pipeline._inbox_dir
            pdf = inbox / "test_manual.pdf"
            pdf.write_bytes(build_test_pdf_bytes(["Hello World"]))

            # Give watchdog time to detect the file (+ settle delay)
            deadline = time.monotonic() + 5.0
            while not process_calls and time.monotonic() < deadline:
                loop.run_until_complete(asyncio.sleep(0.1))

            assert len(process_calls) >= 1, (
                "pipeline.process_document should have been called after PDF was dropped"
            )
        finally:
            watcher.stop()
            loop.close()

    def test_watcher_ignores_non_pdf(self, tmp_path: Path) -> None:
        """Non-PDF files in the inbox must not trigger the pipeline."""
        pipeline = _make_pipeline(tmp_path)
        process_calls: list[Path] = []
        pipeline.process_document = lambda p: process_calls.append(p)  # type: ignore[method-assign]

        from backend.services.ingestion.watcher import InboxWatcher

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        watcher = InboxWatcher(pipeline, inbox_dir=pipeline._inbox_dir)
        try:
            watcher.start(loop=loop)
            (pipeline._inbox_dir / "notes.txt").write_text("ignore me")
            loop.run_until_complete(asyncio.sleep(1.5))
            assert process_calls == [], "Non-PDF should not trigger pipeline"
        finally:
            watcher.stop()
            loop.close()


# ── test: init_qdrant ─────────────────────────────────────────────────────────


class TestInitQdrant:
    def test_creates_missing_collections(self) -> None:
        from backend.scripts.init_qdrant import init_collections

        client = MagicMock()
        client.get_collections.return_value = MagicMock(collections=[])
        client.create_collection = MagicMock()

        results = init_collections(client)

        assert set(results.keys()) == {"manuals_text", "manuals_visual", "decision_traces"}
        assert all(v == "created" for v in results.values())
        assert client.create_collection.call_count == 3

    def test_skips_existing_collections(self) -> None:
        from backend.scripts.init_qdrant import init_collections

        existing_col = MagicMock()
        existing_col.name = "manuals_text"  # must assign after construction, not via kwarg
        client = MagicMock()
        client.get_collections.return_value = MagicMock(collections=[existing_col])
        client.create_collection = MagicMock()

        results = init_collections(client)

        assert results["manuals_text"] == "skipped"
        assert results["manuals_visual"] == "created"
        assert results["decision_traces"] == "created"
        assert client.create_collection.call_count == 2

    def test_idempotent_when_all_exist(self) -> None:
        from backend.scripts.init_qdrant import init_collections

        # MagicMock(name=...) sets the mock's display name, not the .name attribute.
        # Must assign .name explicitly after construction.
        names = ["manuals_text", "manuals_visual", "decision_traces"]
        cols = []
        for n in names:
            m = MagicMock()
            m.name = n
            cols.append(m)
        client = MagicMock()
        client.get_collections.return_value = MagicMock(collections=cols)
        client.create_collection = MagicMock()

        results = init_collections(client)

        assert all(v == "skipped" for v in results.values())
        client.create_collection.assert_not_called()
