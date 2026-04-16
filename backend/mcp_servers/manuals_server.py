"""FastMCP server exposing manual search, diagram search, torque specs, and TSB search.

The four tools wrap :class:`backend.agents.tools.rag_retriever.RagRetriever`,
the shared retrieval layer used by the knowledge agent. Running this server
as a standalone MCP process allows external MCP clients (Claude Desktop,
other agents) to call the same retrieval functions the in-process knowledge
agent uses.

Collection mapping (production Qdrant — Phase 3 Step 24):
- ``search_manual``    → ``manuals_text``   (BGE-M3 dense + sparse, RRF fusion)
- ``search_diagram``   → ``manuals_visual`` (ColQwen2.5 multi-vector, 128 vecs/page)
- ``get_torque_specs`` → ``manuals_text``   payload filter: table_type='torque_specs'
- ``search_tsb``       → ``manuals_text``   payload filter: doc_type='tsb'

Phase 3 note: Qdrant payload filters for ``get_torque_specs`` and ``search_tsb``
are stubbed in the :class:`RagRetriever` fixture mode. When Step 24 wires the
live Qdrant client the filter parameter will be forwarded as a Qdrant ``Filter``
object. Return shapes are identical between fixture and production modes.

License: FastMCP (MIT via ``mcp`` package). No GPL contamination.
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

from backend.agents.tools.rag_retriever import (
    RagRetriever,
    RRF_K,
    _reciprocal_rank_fusion,
    _score_and_rank,
)

log = logging.getLogger(__name__)

mcp = FastMCP("autodiag-manuals")

_retriever: Optional[RagRetriever] = None


def init_retriever(
    fixtures_path: Optional[Path] = None,
    preloaded_corpus: Optional[dict[str, Any]] = None,
) -> RagRetriever:
    """Initialize the module-level RagRetriever.

    Args:
        fixtures_path: Override the default fixture path. Used in tests and
            offline development. Ignored when ``preloaded_corpus`` is given.
        preloaded_corpus: Inject a pre-built corpus dict directly. Useful in
            unit and integration tests that want deterministic responses without
            touching the filesystem.

    Returns:
        The initialized :class:`RagRetriever` instance, also stored at module
        scope so the ``@mcp.tool()`` functions can find it.
    """
    global _retriever
    _retriever = RagRetriever(
        fixtures_path=fixtures_path,
        preloaded_corpus=preloaded_corpus,
    )
    log.info(
        "manuals MCP server: retriever ready (fixture=%s, preloaded=%s)",
        fixtures_path,
        preloaded_corpus is not None,
    )
    return _retriever


def _require_retriever() -> RagRetriever:
    """Return the module-level retriever, initializing lazily with defaults."""
    global _retriever
    if _retriever is None:
        _retriever = RagRetriever()
    return _retriever


# ── tools ─────────────────────────────────────────────────────────────────────


@mcp.tool()
def search_manual(query: str, vehicle: str, top_k: int = 5) -> str:
    """Search service manual text chunks for a given query and vehicle.

    Performs hybrid dense + sparse search (Reciprocal Rank Fusion) over the
    ``manuals_text`` Qdrant collection, filtered to the specified vehicle
    profile. Returns numbered chunks with source document and page references
    so the caller can cite evidence.

    Args:
        query: Natural-language search query, e.g.
            ``"spark plug replacement procedure"``.
        vehicle: Vehicle profile ID matching the asset manifest, e.g.
            ``"toyota_corolla_2020"``.
        top_k: Maximum number of text chunks to return. Default 5.

    Returns:
        Multi-line string of numbered chunks with headers
        ``[N] source.pdf p.42 — Section``.  Returns a not-found message when
        the corpus has no hits for the query/vehicle combination.
    """
    retriever = _require_retriever()
    hits = retriever.search_manual(query, vehicle, top_k=top_k)
    if not hits:
        return (
            f"No manual content found for query '{query}' "
            f"on vehicle '{vehicle}'."
        )
    parts: list[str] = []
    for i, hit in enumerate(hits, start=1):
        source = hit.get("source", "unknown.pdf")
        page = hit.get("page", "?")
        section = hit.get("section", "")
        text = hit.get("text", "")
        header = f"[{i}] {source} p.{page}"
        if section:
            header += f" — {section}"
        parts.append(f"{header}\n{text}")
    return "\n\n".join(parts)


@mcp.tool()
def search_diagram(query: str, vehicle: str, top_k: int = 3) -> list[str]:
    """Search for wiring diagrams and schematics using visual multi-vector search.

    Searches the ``manuals_visual`` Qdrant collection with ColQwen2.5
    multi-vector embeddings (128 patch vectors per rendered page image). Each
    result entry is a path string that the frontend or bridge can use to
    display the rendered diagram image.

    Args:
        query: Description of the diagram needed, e.g.
            ``"ignition coil wiring harness pinout"``.
        vehicle: Vehicle profile ID, e.g. ``"toyota_corolla_2020"``.
        top_k: Maximum number of diagram pages to return. Default 3.

    Returns:
        List of path strings. Each entry has the form
        ``"knowledge_base/manuals/rendered/<source>/page_NNN.webp | <caption>"``
        when a caption is available, or the bare path otherwise. Empty list
        when no diagrams match.
    """
    retriever = _require_retriever()
    hits = retriever.search_diagram(query, vehicle, top_k=top_k)
    paths: list[str] = []
    for hit in hits:
        source = hit.get("source", "unknown.pdf")
        page = hit.get("page", "?")
        caption = hit.get("caption", "")
        stem = source.replace("/", "_").replace(" ", "_")
        page_str = f"{page:03d}" if isinstance(page, int) else str(page)
        path = f"knowledge_base/manuals/rendered/{stem}/page_{page_str}.webp"
        entry = f"{path} | {caption}" if caption else path
        paths.append(entry)
    return paths


@mcp.tool()
def get_torque_specs(component: str, vehicle: str) -> str:
    """Look up torque specifications for a named component on a given vehicle.

    Searches the ``manuals_text`` collection filtered by
    ``table_type='torque_specs'``. In Phase 3 production this uses a Qdrant
    payload filter; in fixture mode it reads the ``torque_specs`` corpus
    section loaded at startup.

    Args:
        component: Component display name, e.g. ``"Spark Plug"`` or
            ``"Oil Drain Plug"``. Case-insensitive substring match.
        vehicle: Vehicle profile ID, e.g. ``"toyota_corolla_2020"``.

    Returns:
        Bullet-point string of matching torque entries with values in both
        Nm and lb-ft and a source citation. Returns a not-found message when
        no entries match.
    """
    retriever = _require_retriever()
    hits = retriever.get_torque_specs(component, vehicle)
    if not hits:
        return (
            f"No torque specifications found for '{component}' "
            f"on '{vehicle}'."
        )
    lines: list[str] = []
    for hit in hits:
        comp = hit.get("component", "?")
        nm = hit.get("torque_nm", "?")
        lbft = hit.get("torque_lbft", "?")
        source = hit.get("source", "?")
        page = hit.get("page", "?")
        part_uid = hit.get("part_uid", "")
        line = f"• {comp}: {nm} Nm ({lbft} lb-ft)  [source: {source} p.{page}]"
        if part_uid:
            line += f"  [part_uid: {part_uid}]"
        lines.append(line)
    return "\n".join(lines)


@mcp.tool()
def search_tsb(symptoms: str, vehicle: str) -> str:
    """Search Technical Service Bulletins matching the described symptoms.

    Searches the ``manuals_text`` collection filtered by ``doc_type='tsb'``.
    In Phase 3 production this uses a Qdrant payload filter; in fixture mode
    it reads the ``tsb_chunks`` corpus section if present, falling back to an
    empty result (the default fixture contains no TSB data).

    Args:
        symptoms: Symptom description or DTC pattern, e.g.
            ``"P0171 lean mixture high altitude cold start"``.
        vehicle: Vehicle profile ID, e.g. ``"toyota_corolla_2020"``.

    Returns:
        Formatted TSB summaries with bulletin numbers, titles, excerpt, and
        source citations. Returns a not-found message when no TSBs match.
    """
    retriever = _require_retriever()

    # Production path: Qdrant payload filter {"must": [{"key": "doc_type",
    #   "match": {"value": "tsb"}}]}. In fixture mode we read tsb_chunks.
    corpus = retriever._load_corpus()
    tsb_docs: list[dict[str, Any]] = list(
        corpus.get("tsb_chunks", {}).get(vehicle, [])
    )

    if tsb_docs:
        dense = _score_and_rank(symptoms, tsb_docs, signal="dense_tokens")
        sparse = _score_and_rank(symptoms, tsb_docs, signal="sparse_tokens")
        tsb_hits = _reciprocal_rank_fusion([dense, sparse], k=RRF_K)[:3]
    else:
        # No TSB corpus loaded — production Qdrant will filter by doc_type.
        # Return graceful not-found so agents can proceed without crashing.
        tsb_hits = []

    if not tsb_hits:
        return (
            f"No Technical Service Bulletins found for symptoms "
            f"'{symptoms}' on '{vehicle}'."
        )

    lines: list[str] = []
    for i, hit in enumerate(tsb_hits, start=1):
        tsb_num = hit.get("tsb_number", f"TSB-{i:04d}")
        title = hit.get("title", hit.get("section", "Unknown"))
        excerpt = (hit.get("text", "") or "")[:200]
        source = hit.get("source", "?")
        page = hit.get("page", "?")
        lines.append(
            f"[{i}] {tsb_num} — {title}\n"
            f"    {excerpt}\n"
            f"    [source: {source} p.{page}]"
        )
    return "\n\n".join(lines)


# ── CLI entrypoint ────────────────────────────────────────────────────────────


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="autodiag-manuals-mcp",
        description="AutoDiag manuals MCP server (search_manual, search_diagram, "
        "get_torque_specs, search_tsb)",
    )
    parser.add_argument(
        "--fixtures",
        default=None,
        help="Path to rag_corpus.json fixture file (default: auto-discover)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Logging level (DEBUG, INFO, WARNING, ERROR)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    """CLI entrypoint — initialize retriever then run the FastMCP server.

    Args:
        argv: Argument list. Defaults to ``sys.argv[1:]`` when ``None``.
    """
    args = _parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    fixtures_path = Path(args.fixtures) if args.fixtures else None
    init_retriever(fixtures_path=fixtures_path)
    mcp.run()


if __name__ == "__main__":
    main()
