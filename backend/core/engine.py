"""LangGraph StateGraph that wires the six AutoDiag agents together.

Topology (per ``.claude/skills/langgraph-agents/SKILL.md``)::

                     ┌───────────────┐
                     │  Supervisor   │ ◄── entry point
                     └───┬─────┬─────┴─────┬─────────┐
                         │     │           │         │
                         ▼     ▼           ▼         ▼
                  ┌────────┐ ┌────────┐ ┌──────┐ ┌─────────┐
                  │Diagnos-│ │Trouble-│ │Sensor│ │Knowledge│
                  │tic     │ │shoot   │ │      │ │         │
                  └───┬────┘ └───┬────┘ └──┬───┘ └────┬────┘
                      │          │         │          │
                      └──────────┴────┬────┴──────────┘
                                      ▼
                                 supervisor / END

Routing rule is identical for the supervisor and each specialist: look at
``state['next_agent']`` and forward to the matching node. Specialists are
allowed to jump *directly* to another specialist (e.g. diagnostic →
troubleshoot when the confidence gate opens) without a supervisor
round-trip, while ``knowledge`` and ``troubleshoot`` (no-diagnosis path)
bounce back to the supervisor for re-classification.

Recursion limit: 10 hops per user message. Above that LangGraph raises
``GraphRecursionError``. The bridge catches it and surfaces a "max
iterations" message to the technician.

Checkpointer: :class:`langgraph.checkpoint.memory.MemorySaver` in Phase 3.
Phase 5 swaps this for ``PostgresSaver`` once Docker is up — the interface
is compatible so nothing else has to change.
"""
from __future__ import annotations

import logging
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from backend.agents.diagnostic_agent import DiagnosticAgent
from backend.agents.knowledge_agent import KnowledgeAgent
from backend.agents.rul_agent import RulAgent
from backend.agents.scan_agent import ScanAgent
from backend.agents.sensor_agent import SensorAgent
from backend.agents.supervisor_agent import SupervisorAgent
from backend.agents.troubleshoot_agent import TroubleshootAgent
from backend.core.interfaces.agent_interface import AgentInterface
from backend.core.state import DiagnosticState

logger = logging.getLogger("autodiag.engine")


RECURSION_LIMIT = 10
SPECIALISTS: tuple[str, ...] = (
    "scan",
    "diagnostic",
    "troubleshoot",
    "sensor",
    "knowledge",
    "rul",
)
NODE_NAMES: tuple[str, ...] = ("supervisor", *SPECIALISTS)

# Non-literal next_agent values emitted by specialists that should all map
# to the graph terminator. "waiting_human" pauses the conversation until
# the client sends a feedback message; the engine reports it as END so the
# bridge can return control immediately.
TERMINAL_ROUTES: frozenset[str] = frozenset({"END", "waiting_human", "end", ""})


def route_from_state(state: DiagnosticState) -> str:
    """Single shared router. Reads ``state['next_agent']`` and resolves a target.

    Invariants:
    - Unknown / missing values → END (fail safe).
    - ``waiting_human`` → END (bridge will reopen the session on feedback).
    - Specialists can jump directly to other specialists without routing
      through the supervisor — the ``next_agent`` field is the source of
      truth for the next hop.
    """
    nxt = (state.get("next_agent") or "END")
    if isinstance(nxt, str):
        nxt_lower = nxt.strip()
    else:
        nxt_lower = "END"
    if nxt_lower in TERMINAL_ROUTES:
        return END
    if nxt_lower in NODE_NAMES:
        return nxt_lower
    # Anything unexpected collapses to supervisor so the graph keeps classifying.
    return "supervisor"


def build_diagnostic_engine(
    llm_router: Any | None = None,
    tools: dict[str, Any] | None = None,
    pg_uri: str | None = None,  # reserved for PostgresSaver in Phase 5
    *,
    checkpointer: BaseCheckpointSaver | None = None,
    agents: dict[str, AgentInterface] | None = None,
    kg_weights: dict[str, dict[str, float]] | None = None,
) -> Any:
    """Build and compile the 6-agent diagnostic StateGraph.

    Args:
        llm_router: The shared LLMRouter passed to every agent that needs an
            LLM. Pass ``None`` only in unit tests where agents are injected
            pre-built via ``agents=``.
        tools: Tool registry shared across agents. Expected keys include
            ``obd_scanner``, ``dtc_resolver``, ``rag_retriever``,
            ``repair_planner``. Any missing tool is silently tolerated by
            the agent that needs it.
        pg_uri: Reserved. When non-empty in Phase 5 this will construct a
            ``PostgresSaver``. Ignored for now.
        checkpointer: Override the default :class:`MemorySaver` (used by
            tests to inspect state history).
        agents: Fully-constructed agents keyed by name. When supplied,
            ``llm_router`` / ``tools`` / ``kg_weights`` are ignored and the
            provided agents are wired in directly. This is the ergonomic
            injection seam for integration tests.
        kg_weights: Stub for the Semantic graph's CAUSED_BY edges until
            Phase 4 wires up Apache AGE. Passed into
            :class:`DiagnosticAgent` only.

    Returns:
        A compiled LangGraph ready for ``ainvoke`` / ``astream``. The
        caller must provide ``config={"configurable": {"thread_id": ...},
        "recursion_limit": RECURSION_LIMIT}`` on every invocation.
    """
    tools = tools or {}
    if agents is None:
        agents = _default_agents(
            llm_router=llm_router, tools=tools, kg_weights=kg_weights
        )
    else:
        agents = dict(agents)
        agents.setdefault("rul", RulAgent(llm=None, tools=tools))
    _assert_agent_set(agents)

    checkpointer = checkpointer or MemorySaver()

    g: StateGraph = StateGraph(DiagnosticState)
    for name in NODE_NAMES:
        agent = agents[name]
        g.add_node(name, agent.execute)

    g.set_entry_point("supervisor")

    edge_map: dict[str, str] = {name: name for name in NODE_NAMES}
    edge_map[END] = END

    # Every node — supervisor and specialists alike — routes on next_agent.
    # Specialists are allowed to jump directly to another specialist
    # (diagnostic → troubleshoot) or back to supervisor; the router handles
    # both via the same dispatch table.
    for node in NODE_NAMES:
        g.add_conditional_edges(node, route_from_state, edge_map)

    compiled = g.compile(checkpointer=checkpointer)
    logger.info(
        "diagnostic engine compiled — nodes=%s recursion_limit=%d checkpointer=%s",
        NODE_NAMES,
        RECURSION_LIMIT,
        type(checkpointer).__name__,
    )
    return compiled


# ── agent construction ──────────────────────────────────────────────


def _default_agents(
    *,
    llm_router: Any | None,
    tools: dict[str, Any],
    kg_weights: dict[str, dict[str, float]] | None,
) -> dict[str, AgentInterface]:
    """Instantiate the six agents with shared LLM + tool registry."""
    return {
        "supervisor": SupervisorAgent(llm=llm_router, tools=tools),
        "scan": ScanAgent(llm=None, tools=tools),
        "diagnostic": DiagnosticAgent(
            llm=llm_router, tools=tools, kg_weights=kg_weights
        ),
        "troubleshoot": TroubleshootAgent(llm=llm_router, tools=tools),
        "sensor": SensorAgent(llm=llm_router, tools=tools),
        "knowledge": KnowledgeAgent(llm=llm_router, tools=tools),
        "rul": RulAgent(llm=None, tools=tools),
    }


def _assert_agent_set(agents: dict[str, AgentInterface]) -> None:
    missing = [n for n in NODE_NAMES if n not in agents]
    if missing:
        raise ValueError(f"build_diagnostic_engine: missing agents {missing}")


# ── invocation helpers ──────────────────────────────────────────────


def engine_config(session_id: str, recursion_limit: int = RECURSION_LIMIT) -> dict[str, Any]:
    """Standard invocation config for a session.

    Centralized so the bridge and the tests can't drift on ``thread_id``
    or ``recursion_limit``.
    """
    return {
        "configurable": {"thread_id": session_id},
        "recursion_limit": recursion_limit,
    }
