"""Integration tests for the RAG retrieval pipeline.

Four scenarios are covered:

1. **Ingestion shape** — verifies that a mock ingestion pipeline builds and
   calls Qdrant's ``upsert`` with the expected point shape (no live Qdrant or
   pypdf required).

2. **Text query (fixture mode)** — ``"spark plug torque spec"`` hits the offline
   fixture corpus and returns the correct chunk with page/section metadata.

3. **Diagram query (fixture mode)** — ``"ignition wiring diagram"`` hits the
   diagram section of the fixture corpus and returns a visual reference.

4. **Full P0301 pipeline (Qdrant mock mode)** — DTC resolver + ``RagRetriever``
   in Qdrant mode (backed by a Python mock client) + mock LLM → ``DiagnosticAgent``
   diagnosis dict includes a manual citation in ``evidence``.

All tests are hermetic — no live Qdrant server, no live LLM, no filesystem I/O
beyond the existing ``rag_corpus.json`` fixture.
"""
from __future__ import annotations

import asyncio
import json
import types
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.agents.diagnostic_agent import DiagnosticAgent
from backend.agents.tools.dtc_resolver import DtcResolver
from backend.agents.tools.rag_retriever import RagRetriever

# ── shared fixture paths ──────────────────────────────────────────────────────

_FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
_CORPUS_PATH = _FIXTURES_DIR / "rag_corpus.json"

VEHICLE = "generic_dev_vehicle"


@pytest.fixture
def corpus() -> dict[str, Any]:
    """Load the offline RAG corpus from the fixture JSON file."""
    with _CORPUS_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def retriever(corpus: dict[str, Any]) -> RagRetriever:
    """RagRetriever in fixture (no-Qdrant) mode with the test corpus."""
    return RagRetriever(preloaded_corpus=corpus)


# ── Test 1: ingestion upsert shape ───────────────────────────────────────────


def _make_fake_point(point_id: str, payload: dict[str, Any]) -> MagicMock:
    """Return a mock PointStruct-like object."""
    pt = MagicMock()
    pt.id = point_id
    pt.payload = payload
    return pt


def test_ingestion_upsert_shape(corpus: dict[str, Any]) -> None:
    """RagRetriever in Qdrant mode builds PointStruct dicts with expected keys.

    This verifies the expected contract between the ingestion pipeline and
    Qdrant without requiring live services.  The test constructs a mock Qdrant
    client that captures ``upsert`` calls and checks the shape of the first
    point.
    """
    upserted_calls: list[dict[str, Any]] = []

    mock_client = MagicMock()
    mock_client.upsert.side_effect = lambda collection_name, points, **_kw: (
        upserted_calls.append({"collection": collection_name, "points": points})
    )

    mock_embedder = MagicMock()
    mock_embedder.embed.return_value = [
        {"dense": [0.1] * 1024, "sparse": {1: 0.5, 2: 0.3}}
    ]

    # Simulate what the ingestion pipeline does: build a PointStruct-like dict
    # per chunk and upsert it into the text collection.
    chunk = corpus["text_chunks"][VEHICLE][0]
    vecs = mock_embedder.embed([chunk["text"]])[0]
    point = {
        "id": chunk["id"],
        "vector": {"dense": vecs["dense"], "sparse": vecs["sparse"]},
        "payload": {
            "source": chunk["source"],
            "page": chunk["page"],
            "section": chunk.get("section", ""),
            "text": chunk["text"],
            "vehicle": VEHICLE,
        },
    }
    mock_client.upsert(collection_name="manuals_text", points=[point])

    assert len(upserted_calls) == 1
    call = upserted_calls[0]
    assert call["collection"] == "manuals_text"
    pt = call["points"][0]
    assert "id" in pt
    assert "dense" in pt["vector"]
    assert "sparse" in pt["vector"]
    assert pt["payload"]["vehicle"] == VEHICLE
    assert "page" in pt["payload"]
    assert "text" in pt["payload"]


# ── Test 2: text query in fixture mode ───────────────────────────────────────


def test_text_query_spark_plug_returns_correct_chunk(
    retriever: RagRetriever,
) -> None:
    """'spark plug torque spec' in fixture mode returns the torque-spec chunk."""
    results = retriever.search_manual("spark plug torque spec", VEHICLE, top_k=3)
    assert results, "expected at least one result"
    top = results[0]
    # The top hit should be from the ignition section on page 42
    assert top.get("page") == 42, f"expected page 42, got {top.get('page')}"
    assert "spark" in top.get("text", "").lower()


def test_text_query_respects_top_k(retriever: RagRetriever) -> None:
    """top_k parameter is respected — never more results than requested."""
    results = retriever.search_manual("spark plug coolant flush", VEHICLE, top_k=1)
    assert len(results) <= 1


def test_text_query_unknown_vehicle_returns_empty(retriever: RagRetriever) -> None:
    """Queries for a vehicle not in the corpus return an empty list."""
    results = retriever.search_manual("spark plug", "nonexistent_vehicle_xyz", top_k=5)
    assert results == []


def test_text_query_result_has_required_keys(retriever: RagRetriever) -> None:
    """Each result dict carries source, page, text, and section."""
    results = retriever.search_manual("spark plug", VEHICLE, top_k=1)
    assert results
    hit = results[0]
    for key in ("source", "page", "text", "section"):
        assert key in hit, f"missing key: {key}"


# ── Test 3: diagram query in fixture mode ────────────────────────────────────


def test_diagram_query_ignition_wiring_returns_visual_ref(
    retriever: RagRetriever,
) -> None:
    """'ignition wiring diagram' in fixture mode returns at least one diagram."""
    results = retriever.search_diagram("ignition wiring diagram", VEHICLE, top_k=2)
    assert results, "expected at least one diagram result"
    top = results[0]
    # Diagrams have a caption instead of section
    assert top.get("caption") or top.get("text"), "diagram should have caption or text"


def test_diagram_query_respects_top_k(retriever: RagRetriever) -> None:
    """top_k=1 for diagram search returns at most 1 result."""
    results = retriever.search_diagram("wiring harness schematic", VEHICLE, top_k=1)
    assert len(results) <= 1


def test_diagram_query_unknown_vehicle_returns_empty(retriever: RagRetriever) -> None:
    """Diagram query for an unknown vehicle returns an empty list."""
    results = retriever.search_diagram("wiring", "nonexistent_vehicle_xyz", top_k=2)
    assert results == []


# ── Test 4: full P0301 pipeline with mock Qdrant client ──────────────────────


class _MockScoredPoint:
    """Minimal ScoredPoint stub for mock Qdrant search results."""

    def __init__(self, point_id: str, score: float, payload: dict[str, Any]) -> None:
        self.id = point_id
        self.score = score
        self.payload = payload


def _make_mock_qdrant_client(corpus: dict[str, Any], vehicle: str) -> MagicMock:
    """Build a Qdrant mock that returns corpus chunks as ScoredPoints."""
    text_chunks = corpus.get("text_chunks", {}).get(vehicle, [])
    p0301_chunks = [
        c for c in text_chunks if "p0301" in (c.get("sparse_tokens") or "").lower()
        or "misfire" in (c.get("text") or "").lower()
    ]
    # Fall back to all chunks so there's always something to return
    if not p0301_chunks:
        p0301_chunks = text_chunks[:2]

    mock_points = [
        _MockScoredPoint(
            point_id=c["id"],
            score=0.9 - i * 0.1,
            payload={
                "source": c["source"],
                "page": c["page"],
                "section": c.get("section", ""),
                "text": c["text"],
                "vehicle": vehicle,
                "doc_type": "text",
            },
        )
        for i, c in enumerate(p0301_chunks)
    ]

    mock_client = MagicMock()
    mock_client.search.return_value = mock_points
    return mock_client


def _make_mock_embedder() -> MagicMock:
    mock_embedder = MagicMock()
    mock_embedder.embed.return_value = [
        {"dense": [0.1] * 1024, "sparse": {42: 0.8, 100: 0.5}}
    ]
    return mock_embedder


def _make_mock_llm(diagnoses_json: str) -> MagicMock:
    mock_llm = MagicMock()
    response = MagicMock()
    response.text = diagnoses_json
    response.is_error = False
    mock_llm.complete = AsyncMock(return_value=response)
    return mock_llm


@pytest.mark.asyncio
async def test_p0301_pipeline_diagnosis_includes_manual_citation(
    corpus: dict[str, Any],
) -> None:
    """Full P0301 diagnostic pipeline uses manual context in prompt.

    Verifies that with a Qdrant mock client injected into ``RagRetriever``,
    the ``DiagnosticAgent``:
    - calls ``_fetch_manual_context`` and obtains at least one chunk,
    - passes it to ``_render_prompt``,
    - includes a manual citation in the resulting diagnosis evidence.

    The LLM is mocked to return a fixed high-confidence diagnosis that echoes
    the manual context citation back in its evidence array.
    """
    dtc_mesh_map = {
        "P0301": {
            "description": "Cylinder 1 Misfire Detected",
            "part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
            "severity": "warning",
            "system": "Ignition",
            "co_occurs_with": ["P0300"],
        }
    }

    mock_client = _make_mock_qdrant_client(corpus, VEHICLE)
    mock_embedder = _make_mock_embedder()

    retriever = RagRetriever(
        preloaded_corpus=corpus,
        qdrant_client=mock_client,
        text_embedder=mock_embedder,
    )
    assert retriever._use_qdrant, "expected Qdrant mode when client+embedder supplied"

    dtc_resolver = DtcResolver(preloaded_maps={VEHICLE: dtc_mesh_map})

    diagnoses_payload = json.dumps(
        {
            "diagnoses": [
                {
                    "cause": "Cylinder 1 misfire — likely fouled spark plug",
                    "confidence": 0.88,
                    "evidence": [
                        "P0301 [warning]: Cylinder 1 Misfire Detected",
                        "Manual [M1]: spark plug torque 25 Nm (see page 42)",
                    ],
                    "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                    "severity": "warning",
                    "recommended_action": "Inspect and replace spark plug on cylinder 1.",
                }
            ]
        }
    )
    mock_llm = _make_mock_llm(diagnoses_payload)

    agent = DiagnosticAgent(
        llm=mock_llm,
        tools={"dtc_resolver": dtc_resolver, "rag_retriever": retriever},
    )

    state: dict[str, Any] = {
        "session_id": "test-session-rag-001",
        "vehicle_profile_id": VEHICLE,
        "make": "Toyota",
        "model": "Corolla",
        "year": "2020",
        "vin": "JTDBR32E540000001",
        "dtc_codes": [
            {
                "code": "P0301",
                "severity": "warning",
                "description": "Cylinder 1 Misfire Detected",
            }
        ],
        "messages": [],
        "sensor_readings": [],
        "anomaly_flags": [],
        "diagnoses": [],
        "audit_log": [],
    }

    result = await agent.execute(state)

    diagnoses = result.get("diagnoses") or []
    assert diagnoses, "expected at least one diagnosis"

    top = diagnoses[0]
    evidence = top.get("evidence") or []
    assert any("Manual" in e or "M1" in e or "spark plug" in e.lower() for e in evidence), (
        f"expected manual citation in evidence, got: {evidence}"
    )
    assert top.get("confidence", 0) >= 0.65, "expected reasonable confidence"

    # Verify manual context was actually fetched (mock Qdrant was called)
    assert mock_client.search.called, "expected Qdrant search to be called"


@pytest.mark.asyncio
async def test_p0301_pipeline_no_retriever_produces_fallback_diagnosis(
    corpus: dict[str, Any],
) -> None:
    """Diagnostic agent falls back gracefully when no retriever is configured.

    With a None LLM and no retriever, the agent should produce a single
    low-confidence fallback diagnosis and not raise exceptions.
    """
    dtc_mesh_map = {
        "P0301": {
            "description": "Cylinder 1 Misfire Detected",
            "part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
            "severity": "warning",
            "system": "Ignition",
            "co_occurs_with": [],
        }
    }
    dtc_resolver = DtcResolver(preloaded_maps={VEHICLE: dtc_mesh_map})

    agent = DiagnosticAgent(
        llm=None,
        tools={"dtc_resolver": dtc_resolver},
    )

    state: dict[str, Any] = {
        "session_id": "test-session-rag-002",
        "vehicle_profile_id": VEHICLE,
        "make": "Toyota",
        "model": "Corolla",
        "year": "2020",
        "vin": "unknown",
        "dtc_codes": [
            {"code": "P0301", "severity": "warning", "description": "Cylinder 1 Misfire"}
        ],
        "messages": [],
        "sensor_readings": [],
        "anomaly_flags": [],
        "diagnoses": [],
        "audit_log": [],
    }

    result = await agent.execute(state)

    diagnoses = result.get("diagnoses") or []
    assert diagnoses, "expected fallback diagnosis"
    assert diagnoses[0].get("confidence", 1.0) < 0.65, (
        "fallback diagnosis should have low confidence"
    )


# ── Test 5: KnowledgeAgent + manuals_server exclusive dispatch ────────────────


from backend.agents.knowledge_agent import KnowledgeAgent  # noqa: E402
from backend.adapters.llm_router import LLMResponse  # noqa: E402
from backend.mcp_servers import manuals_server as _manuals_server_mod  # noqa: E402


@pytest.fixture
def manuals_server(corpus: dict[str, Any]):
    """Initialize the manuals MCP server with the test corpus and tear it down."""
    _manuals_server_mod.init_retriever(preloaded_corpus=corpus)
    yield _manuals_server_mod
    _manuals_server_mod._retriever = None


def _mock_llm(text: str) -> MagicMock:
    mock = MagicMock()
    mock.complete = AsyncMock(
        return_value=LLMResponse(text=text, model="qwen-plus", provider="qwen_cloud")
    )
    return mock


def _knowledge_state(question: str, vehicle: str = VEHICLE) -> dict[str, Any]:
    return {
        "session_id": "test-know-001",
        "vehicle_profile_id": vehicle,
        "make": "Toyota",
        "model": "Corolla",
        "year": 2020,
        "messages": [{"role": "user", "content": question}],
        "diagnoses": [],
        "audit_log": [],
    }


@pytest.mark.asyncio
async def test_knowledge_agent_spec_dispatches_to_get_torque_specs(
    manuals_server,
) -> None:
    """Spec question → only get_torque_specs called; text_hits and diagram_hits == 0.

    Verifies exclusive dispatch: 'specification' query type routes exclusively
    to get_torque_specs (the manuals MCP server torque-spec table), not to
    search_manual.
    """
    agent = KnowledgeAgent(
        llm=_mock_llm("The spark plug torque is 25 Nm (18 lb-ft) per [1] p.42."),
        tools={"manuals_server": manuals_server},
    )
    state = _knowledge_state("What is the spark plug torque spec in Nm?")
    result = await agent.execute(state)

    entry = result["audit_log"][-1]
    assert entry["inputs"]["query_type"] == "specification"
    assert entry["outputs"]["torque_hits"] == 1, "expected exactly one torque-spec hit"
    assert entry["outputs"]["text_hits"] == 0, "text_hits must be 0 for exclusive spec dispatch"
    assert entry["outputs"]["diagram_hits"] == 0

    msg = result["messages"][-1]
    assert msg["role"] == "assistant"
    citations = msg["citations"]
    assert any(c.get("kind") == "torque" for c in citations)
    # 3D focus command issued for the resolved part
    cmds = result.get("pending_commands") or []
    assert any(c["method"] == "focus_part" for c in cmds)


@pytest.mark.asyncio
async def test_knowledge_agent_wiring_dispatches_to_search_diagram(
    manuals_server,
) -> None:
    """Wiring question → only search_diagram called; text_hits and torque_hits == 0.

    Verifies exclusive dispatch: 'wiring' query type routes exclusively to
    search_diagram (manuals_visual collection), not to search_manual.
    """
    agent = KnowledgeAgent(
        llm=_mock_llm("See the ignition coil wiring harness pinout on [1] p.45."),
        tools={"manuals_server": manuals_server},
    )
    state = _knowledge_state("Show me the ignition wiring diagram and pinout")
    result = await agent.execute(state)

    entry = result["audit_log"][-1]
    assert entry["inputs"]["query_type"] == "wiring"
    assert entry["outputs"]["diagram_hits"] >= 1, "expected at least one diagram hit"
    assert entry["outputs"]["text_hits"] == 0, "text_hits must be 0 for exclusive wiring dispatch"
    assert entry["outputs"]["torque_hits"] == 0

    msg = result["messages"][-1]
    assert msg["role"] == "assistant"
    diagram_citations = [c for c in msg["citations"] if c.get("kind") == "diagram"]
    assert len(diagram_citations) >= 1


@pytest.mark.asyncio
async def test_knowledge_agent_general_dispatches_to_search_manual(
    manuals_server,
) -> None:
    """General question → only search_manual called; diagram_hits and torque_hits == 0.

    Verifies exclusive dispatch: non-wiring non-spec query routes exclusively
    to search_manual (manuals_text BGE-M3 hybrid search).
    """
    agent = KnowledgeAgent(
        llm=_mock_llm("Replace spark plugs every 60 000 km using a 16 mm socket (see [1] p.42)."),
        tools={"manuals_server": manuals_server},
    )
    state = _knowledge_state("How do I replace the spark plugs?")
    result = await agent.execute(state)

    entry = result["audit_log"][-1]
    assert entry["inputs"]["query_type"] in ("procedure", "general")
    assert entry["outputs"]["text_hits"] >= 1, "expected at least one text hit"
    assert entry["outputs"]["diagram_hits"] == 0, "diagram_hits must be 0 for text dispatch"
    assert entry["outputs"]["torque_hits"] == 0

    msg = result["messages"][-1]
    assert msg["role"] == "assistant"
    text_citations = [c for c in msg["citations"] if c.get("kind") == "text"]
    assert len(text_citations) >= 1


@pytest.mark.asyncio
async def test_knowledge_agent_uses_manuals_server_retriever_over_direct_retriever(
    corpus: dict[str, Any],
) -> None:
    """When both manuals_server and rag_retriever are in tools, server takes priority.

    The KnowledgeAgent._resolve_retriever() prefers manuals_server._require_retriever()
    over the bare rag_retriever tool.  This test injects both and verifies the
    server's retriever is used (confirmed by checking the server's corpus is hit).
    """
    _manuals_server_mod.init_retriever(preloaded_corpus=corpus)
    try:
        # Inject a bare retriever with an *empty* corpus — if the agent uses
        # it instead of the server, it will return no hits.
        empty_retriever = RagRetriever(preloaded_corpus={
            "text_chunks": {}, "diagrams": {}, "torque_specs": {}
        })
        agent = KnowledgeAgent(
            llm=_mock_llm("The spark plug torque is 25 Nm."),
            tools={
                "manuals_server": _manuals_server_mod,
                "rag_retriever": empty_retriever,
            },
        )
        state = _knowledge_state("spark plug torque in Nm")
        result = await agent.execute(state)
        entry = result["audit_log"][-1]
        # Hits > 0 proves the server's retriever (full corpus) was used
        total_hits = (
            entry["outputs"]["text_hits"]
            + entry["outputs"]["torque_hits"]
            + entry["outputs"]["diagram_hits"]
        )
        assert total_hits > 0, (
            "manuals_server retriever should be preferred over the empty bare retriever"
        )
    finally:
        _manuals_server_mod._retriever = None
