"""Hybrid RAG retriever — dense + sparse Qdrant search with RRF fusion.

Wraps two Qdrant collections:

- ``manuals_text``   — BGE-M3 dense (1024-d) + sparse vectors over PDF chunks.
- ``manuals_visual`` — ColQwen2.5 multi-vector embeddings over page images.

Operating modes
---------------
**Qdrant mode** (production): Requires a live ``QdrantClient`` *and* a loaded
:class:`~backend.services.ingestion.embedder.TextEmbedder`. When both are
supplied, ``hybrid_search`` encodes the query with BGE-M3, searches both the
dense and sparse named-vector indexes, and fuses the two ranked lists with
Reciprocal Rank Fusion (RRF).  The cross-encoder reranker is stubbed — RRF
scores are used as-is until Phase 3 Step 25 wires ``bge-reranker-v2-m3``.

**Fixture mode** (development / tests): When no Qdrant client is provided the
retriever loads a JSON corpus file and scores candidates with a bag-of-words
token-overlap proxy.  This keeps every agent test fast and hermetic.

Reciprocal Rank Fusion formula::

    RRF(d) = Σ (1 / (k + rank_r(d))),  k = 60
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from backend.core.interfaces.tool_interface import ToolInterface

logger = logging.getLogger("autodiag.tools.rag_retriever")

RRF_K = 60
DEFAULT_TOP_K = 10

# Qdrant collection names — match init_qdrant.py
_COL_TEXT = "manuals_text"
_COL_VISUAL = "manuals_visual"


def _default_fixtures_path() -> Path:
    """Walk up to ``backend/tests/fixtures/rag_corpus.json``."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "tests" / "fixtures" / "rag_corpus.json"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "rag_corpus.json"


class RagRetriever(ToolInterface):
    """Hybrid (dense + sparse) RAG over the manuals corpus.

    Args:
        fixtures_path: Path to a ``rag_corpus.json`` fixture file used in
            fixture mode.  Ignored when ``preloaded_corpus`` is given.
        preloaded_corpus: In-memory corpus dict.  Supersedes
            ``fixtures_path`` when provided.  Useful in tests.
        qdrant_client: A ``qdrant_client.QdrantClient`` instance.  When
            *not* ``None``, the retriever switches to Qdrant mode for all
            ``hybrid_search`` calls.  Pass a mock object in integration
            tests to avoid needing a live server.
        text_embedder: A loaded
            :class:`~backend.services.ingestion.embedder.TextEmbedder`
            instance.  Required for Qdrant mode; ignored in fixture mode.
        collection_text: Name of the Qdrant text collection.
            Default: ``"manuals_text"``.
        collection_visual: Name of the Qdrant visual collection.
            Default: ``"manuals_visual"``.
    """

    name = "rag_retriever"
    description = (
        "Hybrid-search the service-manual corpus for a given vehicle. "
        "Returns ranked text chunks and/or diagram pages with source doc, "
        "page number, and a fused relevance score."
    )

    def __init__(
        self,
        fixtures_path: Path | None = None,
        preloaded_corpus: dict[str, Any] | None = None,
        qdrant_client: Any | None = None,
        text_embedder: Any | None = None,
        collection_text: str = _COL_TEXT,
        collection_visual: str = _COL_VISUAL,
    ) -> None:
        super().__init__()
        self._fixtures_path = fixtures_path or _default_fixtures_path()
        self._corpus: dict[str, Any] | None = preloaded_corpus
        self._qdrant = qdrant_client
        self._embedder = text_embedder
        self._col_text = collection_text
        self._col_visual = collection_visual

    # ── ToolInterface API ────────────────────────────────────────────────

    async def run(self, params: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a retrieval request by kind.

        Args:
            params: Dict with required keys ``query`` and ``vehicle``
                (or ``vehicle_profile_id``), and optional ``kind``
                (``"text"`` | ``"diagram"`` | ``"torque"``) and ``top_k``.

        Returns:
            ``{"ok": bool, "results": list}``.
        """
        query = params.get("query")
        vehicle = params.get("vehicle") or params.get("vehicle_profile_id")
        if not query or not vehicle:
            return {"ok": False, "error": "missing param: query and vehicle required"}
        kind = params.get("kind", "text")
        top_k = int(params.get("top_k", DEFAULT_TOP_K))
        if kind == "diagram":
            return {"ok": True, "results": self.search_diagram(query, vehicle, top_k)}
        if kind == "torque":
            component = params.get("component", query)
            return {"ok": True, "results": self.get_torque_specs(component, vehicle)}
        return {"ok": True, "results": self.search_manual(query, vehicle, top_k)}

    # ── public helpers ────────────────────────────────────────────────────

    def search_manual(
        self, query: str, vehicle: str, top_k: int = DEFAULT_TOP_K
    ) -> list[dict[str, Any]]:
        """Hybrid text search over manual chunks.

        Args:
            query: Natural-language search query.
            vehicle: Vehicle profile ID, e.g. ``"toyota_corolla_2020"``.
            top_k: Maximum results to return.

        Returns:
            Ranked list of chunk dicts with ``source``, ``page``, ``text``, etc.
        """
        return self.hybrid_search(query, vehicle, top_k=top_k, kind="text")

    def search_diagram(
        self, query: str, vehicle: str, top_k: int = 2
    ) -> list[dict[str, Any]]:
        """Visual multi-vector search over rendered manual pages.

        Args:
            query: Description of the diagram or schematic needed.
            vehicle: Vehicle profile ID.
            top_k: Maximum results to return.

        Returns:
            Ranked list of diagram dicts with ``source``, ``page``, ``caption``.
        """
        if self._use_qdrant:
            results = self._qdrant_hybrid_search(query, vehicle, top_k=top_k, kind="diagram")
            return results[:top_k]
        docs = self._vehicle_docs(vehicle, kind="diagram")
        return _score_and_rank(query, docs, signal="dense_tokens")[:top_k]

    def get_torque_specs(
        self, component: str, vehicle: str
    ) -> list[dict[str, Any]]:
        """Filter the torque-spec table by component name.

        Args:
            component: Component display name (case-insensitive substring match).
            vehicle: Vehicle profile ID.

        Returns:
            Matching torque spec entries with ``component``, ``torque_nm``,
            ``torque_lbft``, ``part_uid``, ``source``, ``page``.
        """
        corpus = self._load_corpus()
        table = corpus.get("torque_specs", {}).get(vehicle, [])
        needle = component.lower()
        return [row for row in table if needle in row.get("component", "").lower()]

    def hybrid_search(
        self,
        query: str,
        vehicle: str,
        top_k: int = DEFAULT_TOP_K,
        kind: str = "text",
    ) -> list[dict[str, Any]]:
        """Dense + sparse search fused via Reciprocal Rank Fusion.

        Dispatches to the Qdrant path when a client + embedder are available,
        otherwise falls back to the fixture token-overlap stub.

        Args:
            query: Search query string.
            vehicle: Vehicle profile ID.
            top_k: Maximum results to return.
            kind: ``"text"`` or ``"diagram"``.

        Returns:
            Ranked result list. Each dict has a ``rrf_score`` field.
        """
        if self._use_qdrant:
            return self._qdrant_hybrid_search(query, vehicle, top_k=top_k, kind=kind)
        dense = self._qdrant_dense_search(query, vehicle, kind=kind)
        sparse = self._qdrant_sparse_search(query, vehicle, kind=kind)
        fused = _reciprocal_rank_fusion([dense, sparse], k=RRF_K)
        return fused[:top_k]

    # ── Qdrant mode ───────────────────────────────────────────────────────

    @property
    def _use_qdrant(self) -> bool:
        """True when both a Qdrant client and a text embedder are configured."""
        return self._qdrant is not None and self._embedder is not None

    def _qdrant_hybrid_search(
        self, query: str, vehicle: str, top_k: int, kind: str
    ) -> list[dict[str, Any]]:
        """Execute dense + sparse searches on Qdrant, RRF-fuse, and return top-k.

        Pipeline:
            a. Encode ``query`` with BGE-M3 → dense (1024-d) + sparse vectors.
            b. Search ``manuals_text`` (or ``manuals_visual``) with each vector.
            c. RRF merge: RRF(d) = Σ 1/(60 + rank_r(d)).
            d. Stub reranker — RRF scores used as-is (bge-reranker-v2-m3 in Phase 3 Step 25).
            e. Return top-k results with full Qdrant payloads.

        Args:
            query: Search query.
            vehicle: Vehicle profile ID used as Qdrant payload filter.
            top_k: Maximum results.
            kind: ``"text"`` for ``manuals_text`` or ``"diagram"`` for ``manuals_visual``.

        Returns:
            Fused result list with ``rrf_score`` and payload fields.
        """
        # ── a. encode query ──────────────────────────────────────────────
        try:
            vecs = self._embedder.embed([query])
        except Exception as exc:  # noqa: BLE001
            logger.warning("embedding failed: %s — returning empty results", exc)
            return []

        dense_vec = vecs[0]["dense"]    # np.ndarray (1024,) or stub
        sparse_vec = vecs[0]["sparse"]  # dict[int, float]

        collection = self._col_visual if kind == "diagram" else self._col_text
        vec_name = "image" if kind == "diagram" else "dense"
        filt = self._build_vehicle_filter(vehicle)

        # ── b. dense search ──────────────────────────────────────────────
        dense_hits: list[Any] = []
        try:
            dense_query_vec = self._build_dense_vector(dense_vec, name=vec_name)
            dense_hits = list(
                self._qdrant.search(
                    collection_name=collection,
                    query_vector=dense_query_vec,
                    query_filter=filt,
                    limit=50,
                    with_payload=True,
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Qdrant dense search failed: %s", exc)

        # ── b. sparse search (text collections only) ─────────────────────
        sparse_hits: list[Any] = []
        if kind != "diagram" and sparse_vec:
            try:
                sparse_query_vec = self._build_sparse_vector(sparse_vec)
                sparse_hits = list(
                    self._qdrant.search(
                        collection_name=collection,
                        query_vector=sparse_query_vec,
                        query_filter=filt,
                        limit=50,
                        with_payload=True,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Qdrant sparse search failed: %s", exc)

        # ── c. RRF merge ─────────────────────────────────────────────────
        dense_docs = [self._hit_to_doc(h) for h in dense_hits]
        sparse_docs = [self._hit_to_doc(h) for h in sparse_hits]
        fused = _reciprocal_rank_fusion([dense_docs, sparse_docs], k=RRF_K)

        # ── d. stub reranker — use RRF scores as-is ──────────────────────
        # Phase 3 Step 25: replace with bge-reranker-v2-m3 cross-encoder
        # scoring over the top-50 candidates before slicing to top-k.

        return fused[:top_k]

    def _build_dense_vector(self, dense_arr: Any, name: str = "dense") -> Any:
        """Build a Qdrant named dense vector, with fallback for mock clients.

        Args:
            dense_arr: Dense vector as numpy array or list.
            name: Named-vector key in the Qdrant collection schema.

        Returns:
            A ``NamedVector`` when qdrant_client is installed, otherwise a
            plain ``(name, list)`` tuple accepted by mock clients.
        """
        vec_list = dense_arr.tolist() if hasattr(dense_arr, "tolist") else list(dense_arr)
        try:
            from qdrant_client.models import NamedVector  # type: ignore[import]
            return NamedVector(name=name, vector=vec_list)
        except ImportError:
            return (name, vec_list)

    def _build_sparse_vector(self, sparse_dict: dict[int, float]) -> Any:
        """Build a Qdrant named sparse vector, with fallback for mock clients.

        Args:
            sparse_dict: Token-ID → weight mapping from BGE-M3 sparse output.

        Returns:
            A ``NamedSparseVector`` when qdrant_client is installed, otherwise
            a plain tuple accepted by mock clients.
        """
        indices = list(sparse_dict.keys())
        values = list(sparse_dict.values())
        try:
            from qdrant_client.models import (  # type: ignore[import]
                NamedSparseVector,
                SparseVector,
            )
            return NamedSparseVector(
                name="sparse",
                vector=SparseVector(indices=indices, values=values),
            )
        except ImportError:
            return ("sparse", {"indices": indices, "values": values})

    def _build_vehicle_filter(self, vehicle: str) -> Any:
        """Build a Qdrant filter restricting results to a single vehicle profile.

        Args:
            vehicle: Vehicle profile ID to match against the ``vehicle`` payload field.

        Returns:
            A ``Filter`` object when qdrant_client is installed, otherwise a
            plain dict accepted by mock clients.
        """
        try:
            from qdrant_client.models import (  # type: ignore[import]
                FieldCondition,
                Filter,
                MatchValue,
            )
            return Filter(
                must=[FieldCondition(key="vehicle", match=MatchValue(value=vehicle))]
            )
        except ImportError:
            return {"must": [{"key": "vehicle", "match": {"value": vehicle}}]}

    @staticmethod
    def _hit_to_doc(hit: Any) -> dict[str, Any]:
        """Convert a Qdrant ``ScoredPoint`` (or mock object) to a result dict.

        The returned dict is shape-compatible with the fixture corpus dicts so
        that downstream code (RRF, agent formatters) works identically in both
        Qdrant and fixture modes.

        Args:
            hit: A Qdrant ``ScoredPoint`` or any object with ``.id``,
                ``.score``, and ``.payload`` attributes.

        Returns:
            Result dict with ``id``, ``source``, ``page``, ``section``,
            ``text``, ``caption``, ``vehicle``, ``_score``, and
            ``dense_tokens`` / ``sparse_tokens`` aliases (for RRF ID computation).
        """
        payload: dict[str, Any] = {}
        if hasattr(hit, "payload") and hit.payload:
            payload = dict(hit.payload)
        text = payload.get("text", "")
        return {
            "id": getattr(hit, "id", None),
            "source": payload.get("source", "unknown.pdf"),
            "page": payload.get("page", "?"),
            "section": payload.get("section", ""),
            "text": text,
            "caption": payload.get("caption", ""),
            "vehicle": payload.get("vehicle", ""),
            "doc_type": payload.get("doc_type", ""),
            "table_type": payload.get("table_type", ""),
            "_score": getattr(hit, "score", 0.0),
            # Aliases expected by the fixture-mode _score_and_rank helper
            "dense_tokens": text,
            "sparse_tokens": text,
        }

    # ── Fixture mode stubs — used when _use_qdrant is False ─────────────

    def _qdrant_dense_search(
        self, query: str, vehicle: str, kind: str = "text"
    ) -> list[dict[str, Any]]:
        docs = self._vehicle_docs(vehicle, kind=kind)
        return _score_and_rank(query, docs, signal="dense_tokens")

    def _qdrant_sparse_search(
        self, query: str, vehicle: str, kind: str = "text"
    ) -> list[dict[str, Any]]:
        docs = self._vehicle_docs(vehicle, kind=kind)
        return _score_and_rank(query, docs, signal="sparse_tokens")

    # ── corpus loading ────────────────────────────────────────────────────

    def _load_corpus(self) -> dict[str, Any]:
        """Return the in-memory corpus, loading from disk if not yet cached.

        Returns:
            Corpus dict with keys ``text_chunks``, ``diagrams``,
            ``torque_specs``, and optionally ``tsb_chunks``.
        """
        if self._corpus is not None:
            return self._corpus
        path = self._fixtures_path
        if not path.exists():
            logger.warning(
                "rag fixtures not found at %s — returning empty corpus", path
            )
            self._corpus = {"text_chunks": {}, "diagrams": {}, "torque_specs": {}}
            return self._corpus
        try:
            with path.open("r", encoding="utf-8") as f:
                self._corpus = json.load(f)
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to load rag fixtures: %s", exc)
            self._corpus = {"text_chunks": {}, "diagrams": {}, "torque_specs": {}}
        return self._corpus  # type: ignore[return-value]

    def _vehicle_docs(self, vehicle: str, kind: str) -> list[dict[str, Any]]:
        corpus = self._load_corpus()
        key = "diagrams" if kind == "diagram" else "text_chunks"
        return list(corpus.get(key, {}).get(vehicle, []))


# ── RRF + scoring helpers ─────────────────────────────────────────────────────


def _tokenize(text: str) -> list[str]:
    return [
        t
        for t in "".join(
            c.lower() if c.isalnum() else " " for c in text
        ).split()
        if t
    ]


def _score_and_rank(
    query: str, docs: list[dict[str, Any]], signal: str
) -> list[dict[str, Any]]:
    """Crude bag-of-words overlap — proxy for dense/sparse ranking in fixture mode.

    Args:
        query: Search query.
        docs: Corpus documents.
        signal: Field to use for document token comparison
            (``"dense_tokens"`` or ``"sparse_tokens"``).

    Returns:
        Documents with ``_score`` set, sorted by score descending, zeros excluded.
    """
    q_tokens = set(_tokenize(query))
    if not q_tokens:
        return []
    scored: list[tuple[float, dict[str, Any]]] = []
    for doc in docs:
        doc_tokens = set(_tokenize(doc.get(signal) or doc.get("text", "")))
        if not doc_tokens:
            continue
        overlap = len(q_tokens & doc_tokens)
        if overlap == 0:
            continue
        score = overlap / (len(q_tokens) + 0.1)
        scored.append((score, doc))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [dict(doc, _score=round(score, 4)) for score, doc in scored]


def _reciprocal_rank_fusion(
    rankings: list[list[dict[str, Any]]], k: int = RRF_K
) -> list[dict[str, Any]]:
    """Merge parallel ranked lists with RRF(d) = Σ 1/(k + rank).

    Args:
        rankings: Two or more lists of scored documents.
        k: RRF smoothing constant (default 60, from the original paper).

    Returns:
        Merged and re-ranked list with ``rrf_score`` set on every document.
    """
    fused: dict[str, dict[str, Any]] = {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking):
            doc_id = str(
                doc.get("id")
                or f"{doc.get('source', '?')}:{doc.get('page', '?')}"
            )
            entry = fused.setdefault(doc_id, dict(doc, rrf_score=0.0))
            entry["rrf_score"] = float(entry.get("rrf_score", 0.0)) + 1.0 / (
                k + rank + 1
            )
    merged = list(fused.values())
    merged.sort(key=lambda d: d.get("rrf_score", 0.0), reverse=True)
    return merged
