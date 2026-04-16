"""PDF-to-Qdrant ingestion pipeline orchestrator.

Ten-stage pipeline:

    Stage 1  — Detect vehicle from filename + first-page content
    Stage 2  — Extract text per page with pypdf (BSD-3)
    Stage 3  — Extract tables with pdfplumber (MIT); auto-classify type
    Stage 4  — Rasterize pages with Pillow / pypdfium2 at 300 DPI
    Stage 5  — Chunk text: header-aware recursive splitter (parent 1024t / child 512t)
    Stage 6  — Embed text chunks with BGE-M3 (dense 1024-d + sparse)
    Stage 7  — Embed page images with ColQwen2.5 (128 multi-vectors per page)
    Stage 8  — Upsert to Qdrant (manuals_text + manuals_visual collections)
    Stage 9  — Move file inbox/ → completed/
    Stage 10 — Return IngestionResult stats

Table-type auto-classification uses keyword scanning across all cell text:
  torque_specs | fuse_chart | pinout | fluid_specs | (None for unrecognised)

Usage::

    from pathlib import Path
    from backend.services.ingestion.pipeline import IngestionPipeline

    pipeline = IngestionPipeline()                   # reads QDRANT_URL from env
    result   = pipeline.process_document(Path("manual.pdf"))
    print(result)
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

# ── table type classification ─────────────────────────────────────────────────
_TABLE_KEYWORDS: dict[str, set[str]] = {
    "torque_specs": {"torque", "nm", "ft-lb", "ft·lb", "lbf·ft", "n·m", "newton-metre"},
    "fuse_chart": {"fuse", "relay", "circuit", "ampere", "amp"},
    "pinout": {"pin", "connector", "terminal", "ecu", "ecm", "socket", "harness"},
    "fluid_specs": {"oil", "fluid", "capacity", "litre", "liter", "quart", "viscosity", "sae"},
}

# ── vehicle detection ─────────────────────────────────────────────────────────
_KNOWN_MAKES = frozenset(
    {
        "toyota", "honda", "ford", "chevrolet", "gmc", "bmw", "mercedes", "benz",
        "volkswagen", "vw", "audi", "subaru", "mazda", "nissan", "hyundai", "kia",
        "jeep", "dodge", "ram", "chrysler", "mitsubishi", "lexus", "acura", "infiniti",
        "cadillac", "buick", "lincoln", "volvo", "porsche", "jaguar", "land", "rover",
        "tesla", "rivian", "lucid", "fiat", "alfa", "romeo", "suzuki", "isuzu",
    }
)
_YEAR_RE = re.compile(r"\b(19[89]\d|20[0-3]\d)\b")


@dataclass
class IngestionResult:
    """Statistics returned after processing one PDF."""

    source_file: str
    vehicle: str          # "make model year" or "unknown"
    pages: int
    chunks: int           # total parent + child chunks indexed
    tables: int           # tables extracted
    images_embedded: int  # pages with visual vectors
    time_taken: float     # wall-clock seconds
    errors: list[str] = field(default_factory=list)
    status: str = "success"  # "success" | "partial" | "failed"

    def __str__(self) -> str:
        return (
            f"IngestionResult({self.source_file!r}: {self.status}, "
            f"{self.pages}p, {self.chunks}c, {self.tables}t, {self.images_embedded}v, "
            f"{self.time_taken:.1f}s)"
        )


class IngestionPipeline:
    """Orchestrate the PDF → Qdrant ingestion pipeline.

    Args:
        kb_root: Path to the knowledge_base directory.
                 Defaults to ``backend/knowledge_base`` relative to this file.
        qdrant_url: Qdrant server URL.  Defaults to ``$QDRANT_URL`` or
                    ``http://localhost:6333``.
        qdrant_api_key: Qdrant API key (optional).
        text_embedder: Pre-built :class:`~embedder.TextEmbedder` (or ``None``
                       to build a default stub embedder).
        visual_embedder: Pre-built :class:`~embedder.VisualEmbedder` (or
                         ``None`` to build a default stub embedder).
        qdrant_client: Pre-built :class:`qdrant_client.QdrantClient` (or
                       ``None`` to build from ``qdrant_url``).
    """

    def __init__(
        self,
        kb_root: Optional[Path] = None,
        qdrant_url: Optional[str] = None,
        qdrant_api_key: Optional[str] = None,
        text_embedder: Any = None,
        visual_embedder: Any = None,
        qdrant_client: Any = None,
    ) -> None:
        # ── directory layout ─────────────────────────────────────
        if kb_root is None:
            _here = Path(__file__).resolve().parent
            kb_root = _here.parent.parent / "knowledge_base"
        self._kb_root = Path(kb_root)
        self._inbox_dir = self._kb_root / "manuals" / "inbox"
        self._processing_dir = self._kb_root / "manuals" / "processing"
        self._completed_dir = self._kb_root / "manuals" / "completed"
        self._failed_dir = self._kb_root / "manuals" / "failed"
        self._images_dir = self._kb_root / "manuals" / "page_images"

        for d in (
            self._processing_dir,
            self._completed_dir,
            self._failed_dir,
            self._images_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

        # ── chunker ──────────────────────────────────────────────
        from backend.services.ingestion.chunker import HeaderAwareChunker

        self._chunker = HeaderAwareChunker()

        # ── embedders ────────────────────────────────────────────
        if text_embedder is None:
            from backend.services.ingestion.embedder import TextEmbedder

            text_embedder = TextEmbedder()
        if visual_embedder is None:
            from backend.services.ingestion.embedder import VisualEmbedder

            visual_embedder = VisualEmbedder()
        self._text_embedder = text_embedder
        self._visual_embedder = visual_embedder

        # ── Qdrant client ────────────────────────────────────────
        if qdrant_client is None:
            from qdrant_client import QdrantClient  # type: ignore[import]

            url = qdrant_url or os.getenv("QDRANT_URL", "http://localhost:6333")
            api_key = qdrant_api_key or os.getenv("QDRANT_API_KEY")
            qdrant_client = QdrantClient(url=url, api_key=api_key)
        self._qdrant = qdrant_client

    # ── public entry point ────────────────────────────────────────────────────

    def process_document(self, file_path: Path) -> IngestionResult:
        """Run all ten pipeline stages on a single PDF.

        Args:
            file_path: Absolute path to the PDF to ingest.

        Returns:
            :class:`IngestionResult` with per-stage statistics.

        Notes:
            The file is moved to ``processing/`` at the start and to
            ``completed/`` on success (or ``failed/`` on error).
        """
        file_path = Path(file_path)
        t_start = time.perf_counter()
        errors: list[str] = []

        # Move to processing/ (atomic rename on same filesystem)
        processing_path = self._processing_dir / file_path.name
        try:
            shutil.move(str(file_path), str(processing_path))
        except Exception as exc:  # noqa: BLE001
            logger.exception("Stage 0: failed to move %s to processing/", file_path)
            return IngestionResult(
                source_file=file_path.name,
                vehicle="unknown",
                pages=0,
                chunks=0,
                tables=0,
                images_embedded=0,
                time_taken=time.perf_counter() - t_start,
                errors=[str(exc)],
                status="failed",
            )

        try:
            return self._run_pipeline(processing_path, t_start, errors)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Pipeline failed for %s", processing_path.name)
            failed_path = self._failed_dir / processing_path.name
            shutil.move(str(processing_path), str(failed_path))
            # Write error sidecar
            (self._failed_dir / f"{processing_path.stem}.error.txt").write_text(
                str(exc), encoding="utf-8"
            )
            return IngestionResult(
                source_file=file_path.name,
                vehicle="unknown",
                pages=0,
                chunks=0,
                tables=0,
                images_embedded=0,
                time_taken=time.perf_counter() - t_start,
                errors=[str(exc)],
                status="failed",
            )

    # ── pipeline stages ───────────────────────────────────────────────────────

    def _run_pipeline(
        self, pdf_path: Path, t_start: float, errors: list[str]
    ) -> IngestionResult:
        """Internal: execute Stages 1-10 on an already-moved file."""
        logger.info("Ingesting %s …", pdf_path.name)

        # ── Stage 1: Detect vehicle ──────────────────────────────
        vehicle_str = self._detect_vehicle(pdf_path)
        logger.debug("Stage 1 — vehicle: %s", vehicle_str)

        # ── Stage 2: Extract text ────────────────────────────────
        pages = self._extract_text(pdf_path)
        n_pages = len(pages)
        logger.debug("Stage 2 — %d pages extracted", n_pages)

        # Fill vehicle from first-page content if filename gave "unknown"
        if vehicle_str == "unknown" and pages:
            vehicle_str = self._detect_vehicle_from_text(pages[0].get("text", "")) or "unknown"

        # ── Stage 3: Extract tables ──────────────────────────────
        tables = self._extract_tables(pdf_path)
        logger.debug("Stage 3 — %d tables extracted", len(tables))

        # ── Stage 4: Rasterize pages ─────────────────────────────
        images = self._rasterize_pages(pdf_path, n_pages)
        logger.debug("Stage 4 — %d page images rasterized", len(images))

        # Save images to disk for the visual payload
        image_paths = self._save_page_images(images, pdf_path.stem)

        # ── Stage 5: Chunk text ──────────────────────────────────
        chunks = self._chunker.chunk_pages(pages)
        logger.debug("Stage 5 — %d chunks produced", len(chunks))

        # ── Stage 6: Embed text chunks ───────────────────────────
        chunk_texts = [c.text for c in chunks]
        text_embeddings = self._text_embedder.embed(chunk_texts)
        logger.debug("Stage 6 — text embeddings done")

        # ── Stage 7: Embed page images ───────────────────────────
        visual_embeddings = self._visual_embedder.embed(images)
        logger.debug("Stage 7 — visual embeddings done")

        # ── Stage 8: Upsert to Qdrant ────────────────────────────
        self._upsert_text_chunks(chunks, text_embeddings, vehicle_str, pdf_path.name, tables)
        self._upsert_visual_pages(visual_embeddings, image_paths, vehicle_str, pdf_path.name)
        logger.debug("Stage 8 — Qdrant upsert done")

        # ── Stage 9: Move to completed/ ──────────────────────────
        completed_path = self._completed_dir / pdf_path.name
        shutil.move(str(pdf_path), str(completed_path))
        logger.info("Completed: %s", pdf_path.name)

        # ── Stage 10: Return stats ───────────────────────────────
        return IngestionResult(
            source_file=pdf_path.name,
            vehicle=vehicle_str,
            pages=n_pages,
            chunks=len(chunks),
            tables=len(tables),
            images_embedded=len(visual_embeddings),
            time_taken=time.perf_counter() - t_start,
            errors=errors,
            status="success" if not errors else "partial",
        )

    # ── Stage 1: Vehicle detection ────────────────────────────────────────────

    def _detect_vehicle(self, pdf_path: Path) -> str:
        """Infer make/model/year from the filename stem."""
        stem = pdf_path.stem.lower().replace("-", "_").replace(" ", "_")
        tokens = re.split(r"[_\s]+", stem)

        make: Optional[str] = None
        year: Optional[str] = None
        model_tokens: list[str] = []

        for tok in tokens:
            if tok in _KNOWN_MAKES and make is None:
                make = tok
            elif _YEAR_RE.fullmatch(tok) and year is None:
                year = tok
            elif tok not in {"service", "manual", "workshop", "repair", "guide", "book"}:
                model_tokens.append(tok)

        if not make:
            return "unknown"

        model = " ".join(model_tokens) if model_tokens else ""
        parts = [p for p in [make, model, year] if p]
        return " ".join(parts)

    @staticmethod
    def _detect_vehicle_from_text(text: str) -> Optional[str]:
        """Scan first-page text for a make/year combination as fallback."""
        lower = text.lower()
        year_match = _YEAR_RE.search(lower)
        year = year_match.group(1) if year_match else None

        for make in sorted(_KNOWN_MAKES, key=len, reverse=True):
            if make in lower:
                return f"{make} {year}" if year else make

        return None

    # ── Stage 2: Text extraction ──────────────────────────────────────────────

    @staticmethod
    def _extract_text(pdf_path: Path) -> list[dict[str, Any]]:
        """Return one dict per page with keys ``page_number`` and ``text``."""
        import pypdf  # type: ignore[import]

        pages: list[dict[str, Any]] = []
        with open(pdf_path, "rb") as fh:
            reader = pypdf.PdfReader(fh)
            for i, page in enumerate(reader.pages, start=1):
                try:
                    text = page.extract_text() or ""
                except Exception as exc:  # noqa: BLE001
                    logger.warning("pypdf: page %d text extraction error: %s", i, exc)
                    text = ""
                pages.append({"page_number": i, "text": text})
        return pages

    # ── Stage 3: Table extraction ─────────────────────────────────────────────

    def _extract_tables(self, pdf_path: Path) -> list[dict[str, Any]]:
        """Extract and classify tables using pdfplumber."""
        import pdfplumber  # type: ignore[import]

        results: list[dict[str, Any]] = []
        try:
            with pdfplumber.open(pdf_path) as pdf:
                for page in pdf.pages:
                    raw_tables = page.extract_tables() or []
                    for table in raw_tables:
                        table_type = self._classify_table(table)
                        results.append(
                            {
                                "page": page.page_number,
                                "table_type": table_type,
                                "rows": len(table),
                                "cols": max((len(r) for r in table), default=0),
                                "data": table,
                            }
                        )
        except Exception as exc:  # noqa: BLE001
            logger.warning("pdfplumber table extraction failed: %s", exc)

        return results

    @staticmethod
    def _classify_table(table: list[list[Any]]) -> Optional[str]:
        """Classify a pdfplumber table by scanning cell content for keyword signals.

        Args:
            table: 2-D list of cell values (may contain ``None``).

        Returns:
            One of ``"torque_specs"``, ``"fuse_chart"``, ``"pinout"``,
            ``"fluid_specs"``, or ``None`` for unrecognised tables.
        """
        flat = " ".join(
            str(cell).lower()
            for row in table
            for cell in row
            if cell is not None and str(cell).strip()
        )
        for table_type, keywords in _TABLE_KEYWORDS.items():
            if any(kw in flat for kw in keywords):
                return table_type
        return None

    # ── Stage 4: Page rasterization ───────────────────────────────────────────

    def _rasterize_pages(self, pdf_path: Path, n_pages: int) -> list[Any]:
        """Render PDF pages to PIL Images at 300 DPI.

        Tries pypdfium2 first (Apache 2.0, no system deps), then falls back to
        pdfplumber's ``to_image()`` (requires Wand/Ghostscript), then to blank
        placeholder images.  Missing renderer is a soft failure: visual vectors
        will be stubs, but text ingestion continues uninterrupted.
        """
        from PIL import Image  # type: ignore[import]

        # --- attempt 1: pypdfium2 ----------------------------------------
        try:
            import pypdfium2 as pdfium  # type: ignore[import]

            doc = pdfium.PdfDocument(str(pdf_path))
            images: list[Any] = []
            for i in range(len(doc)):
                page = doc[i]
                # scale=300/72 → 300 DPI from 72 DPI baseline
                bitmap = page.render(scale=300 / 72)
                images.append(bitmap.to_pil())
            return images
        except ImportError:
            pass
        except Exception as exc:  # noqa: BLE001
            logger.warning("pypdfium2 rasterization failed (%s); trying pdfplumber", exc)

        # --- attempt 2: pdfplumber to_image() ----------------------------
        try:
            import pdfplumber  # type: ignore[import]

            images = []
            with pdfplumber.open(pdf_path) as pdf:
                for page in pdf.pages:
                    img = page.to_image(resolution=300).original
                    images.append(img)
            return images
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "pdfplumber rasterization failed (%s); using placeholder images", exc
            )

        # --- fallback: white placeholder ----------------------------------
        logger.info(
            "No PDF renderer available — visual embeddings will use placeholder images."
        )
        # A4 at 300 DPI ≈ 2480 × 3508 px
        return [Image.new("RGB", (2480, 3508), color=(255, 255, 255)) for _ in range(n_pages)]

    def _save_page_images(self, images: list[Any], stem: str) -> list[Optional[str]]:
        """Persist page images to disk; return relative paths (or None on error)."""
        out_dir = self._images_dir / stem
        out_dir.mkdir(parents=True, exist_ok=True)
        paths: list[Optional[str]] = []
        for i, img in enumerate(images, start=1):
            dest = out_dir / f"page_{i:04d}.webp"
            try:
                img.save(str(dest), format="WEBP", quality=85)
                paths.append(str(dest))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to save page image %d: %s", i, exc)
                paths.append(None)
        return paths

    # ── Stage 8: Qdrant upsert ────────────────────────────────────────────────

    def _upsert_text_chunks(
        self,
        chunks: list[Any],
        embeddings: list[dict[str, Any]],
        vehicle: str,
        source_file: str,
        tables: list[dict[str, Any]],
    ) -> None:
        """Upsert text chunk points to ``manuals_text`` collection."""
        from qdrant_client.models import PointStruct, SparseVector  # type: ignore[import]

        # Build a quick lookup: page → table_type (first classified table wins)
        page_table_type: dict[int, Optional[str]] = {}
        for t in tables:
            pg = t.get("page")
            if pg is not None and pg not in page_table_type:
                page_table_type[pg] = t.get("table_type")

        points: list[PointStruct] = []
        for chunk, emb in zip(chunks, embeddings):
            dense = emb["dense"].tolist()
            sparse_dict: dict[int, float] = emb.get("sparse") or {}
            sparse_indices = list(sparse_dict.keys())
            sparse_values = list(sparse_dict.values())

            points.append(
                PointStruct(
                    id=str(uuid.uuid4()),
                    vector={
                        "dense": dense,
                        "sparse": SparseVector(
                            indices=sparse_indices,
                            values=sparse_values,
                        ),
                    },
                    payload={
                        "text": chunk.text,
                        "vehicle": vehicle,
                        "page": chunk.page_number,
                        "section": " > ".join(chunk.section_path) if chunk.section_path else "",
                        "table_type": page_table_type.get(chunk.page_number),
                        "source_file": source_file,
                        "chunk_type": chunk.chunk_type,
                        "parent_chunk_id": chunk.parent_chunk_id,
                    },
                )
            )

        if points:
            self._qdrant.upsert(collection_name="manuals_text", points=points)
            logger.debug("Upserted %d text points to manuals_text", len(points))

    def _upsert_visual_pages(
        self,
        embeddings: list[Any],
        image_paths: list[Optional[str]],
        vehicle: str,
        source_file: str,
    ) -> None:
        """Upsert multi-vector page points to ``manuals_visual`` collection."""
        from qdrant_client.models import PointStruct  # type: ignore[import]

        points: list[PointStruct] = []
        for i, (multi_vec, img_path) in enumerate(zip(embeddings, image_paths), start=1):
            points.append(
                PointStruct(
                    id=str(uuid.uuid4()),
                    vector={"image": multi_vec.tolist()},
                    payload={
                        "image_path": img_path or "",
                        "vehicle": vehicle,
                        "page": i,
                        "source_file": source_file,
                    },
                )
            )

        if points:
            self._qdrant.upsert(collection_name="manuals_visual", points=points)
            logger.debug("Upserted %d visual points to manuals_visual", len(points))
