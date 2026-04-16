"""Initialize Qdrant collections required by AutoDiag.

Idempotent — safe to run multiple times.  Collections that already exist
are skipped without error.  Run this once before starting the ingestion
pipeline or the knowledge agent.

Collections created:
  manuals_text    — BGE-M3 text chunks: 1024-d dense + sparse named vectors
  manuals_visual  — ColQwen2.5 page images: 128 multi-vectors of 128-d
  decision_traces — Episodic graph retrieval: 1024-d dense vectors

Usage::

    # with default http://localhost:6333
    python -m backend.scripts.init_qdrant

    # custom URL
    QDRANT_URL=http://qdrant:6333 python -m backend.scripts.init_qdrant
"""
from __future__ import annotations

import logging
import os
import sys

logger = logging.getLogger(__name__)


# ── collection specs ──────────────────────────────────────────────────────────

def _build_specs() -> dict:
    """Return collection creation kwargs (built lazily to avoid import-time side effects)."""
    from qdrant_client.models import (  # type: ignore[import]
        Distance,
        MultiVectorComparator,
        MultiVectorConfig,
        SparseIndexParams,
        SparseVectorParams,
        VectorParams,
    )

    return {
        "manuals_text": {
            # Named vectors: 'dense' (BGE-M3 1024-d) + 'sparse' (lexical BM25-style)
            "vectors_config": {
                "dense": VectorParams(size=1024, distance=Distance.COSINE),
            },
            "sparse_vectors_config": {
                "sparse": SparseVectorParams(
                    index=SparseIndexParams(on_disk=False)
                ),
            },
        },
        "manuals_visual": {
            # Multi-vector: 128 ColQwen2.5 patch vectors × 128-d, MaxSim scoring
            "vectors_config": {
                "image": VectorParams(
                    size=128,
                    distance=Distance.COSINE,
                    multivector_config=MultiVectorConfig(
                        comparator=MultiVectorComparator.MAX_SIM
                    ),
                ),
            },
        },
        "decision_traces": {
            # Episodic memory: 1024-d dense for GraphRAG precedent retrieval
            "vectors_config": {
                "dense": VectorParams(size=1024, distance=Distance.COSINE),
            },
        },
    }


# ── public API ────────────────────────────────────────────────────────────────

def init_collections(client: object, specs: dict | None = None) -> dict[str, str]:
    """Create Qdrant collections, skipping those that already exist.

    Args:
        client: A ``QdrantClient`` instance.
        specs: Collection spec dict.  Defaults to the built-in AutoDiag specs.

    Returns:
        Mapping of ``collection_name → "created" | "skipped"``.
    """
    if specs is None:
        specs = _build_specs()

    existing = {c.name for c in client.get_collections().collections}  # type: ignore[union-attr]
    results: dict[str, str] = {}

    for name, kwargs in specs.items():
        if name in existing:
            logger.info("Collection '%s' already exists — skipping.", name)
            results[name] = "skipped"
            continue

        client.create_collection(name, **kwargs)  # type: ignore[union-attr]
        logger.info("Created collection '%s'.", name)
        results[name] = "created"

    return results


# ── CLI entry point ───────────────────────────────────────────────────────────

def main() -> None:
    """CLI entry point: initialise all AutoDiag Qdrant collections."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)-8s %(message)s",
    )

    qdrant_url = os.getenv("QDRANT_URL", "http://localhost:6333")
    qdrant_api_key = os.getenv("QDRANT_API_KEY") or None

    try:
        from qdrant_client import QdrantClient  # type: ignore[import]
    except ImportError:
        print("ERROR: qdrant-client is not installed.", file=sys.stderr)
        sys.exit(1)

    logger.info("Connecting to Qdrant at %s …", qdrant_url)
    client = QdrantClient(url=qdrant_url, api_key=qdrant_api_key)

    try:
        results = init_collections(client)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    print("\nQdrant collection initialisation:")
    for name, status in results.items():
        icon = "✓" if status == "created" else "–"
        print(f"  {icon}  {name}: {status}")
    print("\nDone.")


if __name__ == "__main__":
    main()
