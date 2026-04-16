"""Integration tests for the manuals FastMCP server.

Tests run in-process against a server initialized with a pre-built corpus
dict, so they are fast, deterministic, and require no live Qdrant instance.
The corpus mimics what the ingestion pipeline would store in Qdrant, giving
coverage of all four tools with realistic data.

Test structure mirrors ``test_obd_server.py``:
- A ``server`` fixture initializes the module-level retriever with a known
  corpus and tears down after the test.
- ``_call()`` invokes tools via ``mcp.call_tool`` and unwraps results to
  native Python.
"""
from __future__ import annotations

import json
from typing import Any

import pytest

from backend.mcp_servers import manuals_server


# ── test corpus ───────────────────────────────────────────────────────────────

VEHICLE = "test_vehicle_2024"

_CORPUS: dict[str, Any] = {
    "text_chunks": {
        VEHICLE: [
            {
                "id": "tv2024-pg010-chunk1",
                "source": "2024_TestVehicle_Service_Manual.pdf",
                "page": 10,
                "section": "Engine — Ignition",
                "text": "Replace spark plugs every 60 000 km. Torque to 25 Nm using a 16 mm deep socket.",
                "dense_tokens": "spark plug replace torque 25 nm ignition 60000 km socket",
                "sparse_tokens": "spark plug torque ignition replace",
            },
            {
                "id": "tv2024-pg050-chunk1",
                "source": "2024_TestVehicle_Service_Manual.pdf",
                "page": 50,
                "section": "Cooling System",
                "text": "Coolant flush interval: 2 years or 40 000 km. Use Toyota Super Long Life Coolant.",
                "dense_tokens": "coolant flush interval two years 40000 km long life toyota",
                "sparse_tokens": "coolant flush interval toyota",
            },
        ]
    },
    "diagrams": {
        VEHICLE: [
            {
                "id": "tv2024-diag-ign-01",
                "source": "2024_TestVehicle_Service_Manual.pdf",
                "page": 15,
                "caption": "Figure 2.1 — Ignition system wiring harness pinout",
                "text": "ignition wiring harness pinout connector coil",
                "dense_tokens": "ignition wiring harness pinout connector coil figure",
                "sparse_tokens": "ignition wiring harness pinout",
            },
            {
                "id": "tv2024-diag-cool-01",
                "source": "2024_TestVehicle_Service_Manual.pdf",
                "page": 55,
                "caption": "Figure 5.3 — Coolant circuit schematic",
                "text": "coolant circuit schematic thermostat water pump radiator",
                "dense_tokens": "coolant circuit schematic thermostat water pump radiator figure",
                "sparse_tokens": "coolant circuit schematic thermostat",
            },
        ]
    },
    "torque_specs": {
        VEHICLE: [
            {
                "component": "Spark Plug",
                "part_uid": "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1",
                "torque_nm": 25,
                "torque_lbft": 18,
                "source": "2024_TestVehicle_Service_Manual.pdf",
                "page": 10,
            },
            {
                "component": "Oil Drain Plug",
                "part_uid": "PWR.ENG.LUB.OILPAN.DRAIN",
                "torque_nm": 38,
                "torque_lbft": 28,
                "source": "2024_TestVehicle_Service_Manual.pdf",
                "page": 22,
            },
        ]
    },
    "tsb_chunks": {
        VEHICLE: [
            {
                "id": "tv2024-tsb-001",
                "tsb_number": "TSB-2024-001",
                "title": "Rough Idle After Cold Start — Lean Mixture (P0171)",
                "source": "TSB_2024_001.pdf",
                "page": 1,
                "doc_type": "tsb",
                "text": (
                    "Applies to 2024 Test Vehicle produced before Jan 2024. "
                    "Symptom: rough idle, lean mixture code P0171 on cold start. "
                    "Remedy: update fuel trim maps, replace intake gasket if leaking."
                ),
                "dense_tokens": "rough idle lean mixture p0171 cold start fuel trim intake gasket tsb remedy",
                "sparse_tokens": "lean mixture p0171 cold start fuel trim",
            },
        ]
    },
}


# ── fixture ───────────────────────────────────────────────────────────────────


@pytest.fixture
def server():
    """Initialize the manuals MCP server with the test corpus and clean up."""
    manuals_server.init_retriever(preloaded_corpus=_CORPUS)
    yield manuals_server
    # Reset module-level retriever so tests don't bleed state
    manuals_server._retriever = None


# ── helper ────────────────────────────────────────────────────────────────────


async def _call(name: str, args: dict[str, Any] | None = None) -> Any:
    """Invoke a FastMCP tool and unwrap the result to a native Python value.

    Handles both the structured-result tuple shape and the TextContent list
    shape that FastMCP may return depending on the return type annotation.
    """
    result = await manuals_server.mcp.call_tool(name, args or {})
    if isinstance(result, tuple):
        structured = result[1]
        if isinstance(structured, dict) and "result" in structured:
            return structured["result"]
        return structured
    if result and hasattr(result[0], "text"):
        raw = result[0].text
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return raw
    return result


# ── tool registration ─────────────────────────────────────────────────────────


async def test_all_expected_tools_registered(server) -> None:
    """All four manuals tools must appear in the FastMCP tool list."""
    tools = await manuals_server.mcp.list_tools()
    names = {t.name for t in tools}
    assert {"search_manual", "search_diagram", "get_torque_specs", "search_tsb"} <= names


# ── search_manual ─────────────────────────────────────────────────────────────


async def test_search_manual_returns_text_with_page_reference(server) -> None:
    result = await _call("search_manual", {"query": "spark plug", "vehicle": VEHICLE})
    assert isinstance(result, str)
    # Should contain the source filename and page number
    assert "2024_TestVehicle_Service_Manual.pdf" in result
    assert "p.10" in result


async def test_search_manual_content_contains_query_term(server) -> None:
    result = await _call("search_manual", {"query": "coolant flush", "vehicle": VEHICLE})
    assert isinstance(result, str)
    assert "coolant" in result.lower()


async def test_search_manual_respects_top_k(server) -> None:
    # Corpus has 2 text chunks; request only 1
    result = await _call(
        "search_manual", {"query": "spark plug coolant", "vehicle": VEHICLE, "top_k": 1}
    )
    # With top_k=1 only a single numbered entry should appear
    assert "[1]" in result
    assert "[2]" not in result


async def test_search_manual_no_hits_returns_not_found_message(server) -> None:
    result = await _call(
        "search_manual", {"query": "quantum engine flux capacitor", "vehicle": VEHICLE}
    )
    assert isinstance(result, str)
    assert "No manual content found" in result


async def test_search_manual_unknown_vehicle_returns_not_found(server) -> None:
    result = await _call(
        "search_manual", {"query": "spark plug", "vehicle": "nonexistent_vehicle"}
    )
    assert "No manual content found" in result


async def test_search_manual_includes_section_in_header(server) -> None:
    result = await _call("search_manual", {"query": "spark plug", "vehicle": VEHICLE})
    assert "Engine — Ignition" in result


# ── search_diagram ────────────────────────────────────────────────────────────


async def test_search_diagram_returns_list_of_strings(server) -> None:
    result = await _call(
        "search_diagram", {"query": "ignition wiring", "vehicle": VEHICLE}
    )
    assert isinstance(result, list)
    assert len(result) >= 1
    assert all(isinstance(p, str) for p in result)


async def test_search_diagram_paths_contain_webp(server) -> None:
    result = await _call(
        "search_diagram", {"query": "ignition wiring pinout", "vehicle": VEHICLE}
    )
    assert any(".webp" in p for p in result)


async def test_search_diagram_includes_caption(server) -> None:
    result = await _call(
        "search_diagram", {"query": "ignition wiring pinout", "vehicle": VEHICLE}
    )
    # Top hit should be the ignition diagram; caption appears after the pipe separator
    joined = " ".join(result)
    assert "Ignition system wiring harness pinout" in joined


async def test_search_diagram_respects_top_k(server) -> None:
    result = await _call(
        "search_diagram",
        {"query": "coolant ignition schematic wiring", "vehicle": VEHICLE, "top_k": 1},
    )
    assert len(result) <= 1


async def test_search_diagram_unknown_vehicle_returns_empty(server) -> None:
    result = await _call(
        "search_diagram", {"query": "wiring", "vehicle": "nonexistent_vehicle"}
    )
    assert result == []


# ── get_torque_specs ──────────────────────────────────────────────────────────


async def test_get_torque_specs_spark_plug(server) -> None:
    result = await _call(
        "get_torque_specs", {"component": "Spark Plug", "vehicle": VEHICLE}
    )
    assert isinstance(result, str)
    assert "25 Nm" in result
    assert "18 lb-ft" in result


async def test_get_torque_specs_includes_part_uid(server) -> None:
    result = await _call(
        "get_torque_specs", {"component": "Spark Plug", "vehicle": VEHICLE}
    )
    assert "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1" in result


async def test_get_torque_specs_includes_source_citation(server) -> None:
    result = await _call(
        "get_torque_specs", {"component": "Oil Drain Plug", "vehicle": VEHICLE}
    )
    assert "2024_TestVehicle_Service_Manual.pdf" in result
    assert "p.22" in result


async def test_get_torque_specs_case_insensitive_match(server) -> None:
    """Component name match must be case-insensitive substring."""
    result = await _call(
        "get_torque_specs", {"component": "spark plug", "vehicle": VEHICLE}
    )
    assert "25 Nm" in result


async def test_get_torque_specs_not_found_message(server) -> None:
    result = await _call(
        "get_torque_specs", {"component": "Turbo Unicorn Bolt", "vehicle": VEHICLE}
    )
    assert "No torque specifications found" in result


async def test_get_torque_specs_unknown_vehicle(server) -> None:
    result = await _call(
        "get_torque_specs", {"component": "Spark Plug", "vehicle": "nonexistent"}
    )
    assert "No torque specifications found" in result


# ── search_tsb ────────────────────────────────────────────────────────────────


async def test_search_tsb_returns_matching_bulletin(server) -> None:
    result = await _call(
        "search_tsb", {"symptoms": "P0171 lean mixture cold start", "vehicle": VEHICLE}
    )
    assert isinstance(result, str)
    assert "TSB-2024-001" in result


async def test_search_tsb_includes_title(server) -> None:
    result = await _call(
        "search_tsb", {"symptoms": "lean mixture p0171", "vehicle": VEHICLE}
    )
    assert "Rough Idle After Cold Start" in result


async def test_search_tsb_includes_source_citation(server) -> None:
    result = await _call(
        "search_tsb", {"symptoms": "p0171 lean mixture", "vehicle": VEHICLE}
    )
    assert "TSB_2024_001.pdf" in result


async def test_search_tsb_no_match_returns_not_found(server) -> None:
    result = await _call(
        "search_tsb", {"symptoms": "transmission slipping reverse gear", "vehicle": VEHICLE}
    )
    assert "No Technical Service Bulletins found" in result


async def test_search_tsb_unknown_vehicle_returns_not_found(server) -> None:
    result = await _call(
        "search_tsb",
        {"symptoms": "lean mixture", "vehicle": "nonexistent_vehicle"},
    )
    assert "No Technical Service Bulletins found" in result


# ── corpus initialisation ─────────────────────────────────────────────────────


async def test_lazy_init_creates_retriever(server) -> None:
    """Calling _require_retriever() after init_retriever() returns the same instance."""
    r1 = manuals_server._require_retriever()
    r2 = manuals_server._require_retriever()
    assert r1 is r2


def test_init_retriever_stores_corpus(server) -> None:
    """The injected corpus is reachable via the module-level retriever."""
    retriever = manuals_server._require_retriever()
    corpus = retriever._load_corpus()
    assert VEHICLE in corpus["text_chunks"]
    assert VEHICLE in corpus["diagrams"]
    assert VEHICLE in corpus["torque_specs"]
    assert VEHICLE in corpus["tsb_chunks"]
