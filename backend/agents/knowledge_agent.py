"""Knowledge agent — multimodal RAG over service manuals.

The knowledge agent answers technician questions that need information from
the documentation corpus: procedures, torque specs, wiring diagrams, fluid
capacities, and so on. It never touches the CAN bus or the knowledge graph;
its only job is *retrieve → cite → answer*.

Pipeline (per ``langgraph-agents`` skill §"Topology"):

1. **Extract question** — pull the latest user turn from ``state['messages']``.
2. **Classify query type** — ``procedure | specification | wiring | general``.
3. **Retrieve** — call the :class:`backend.agents.tools.rag_retriever.RagRetriever`
   tool with a query-type-appropriate signature (text, diagrams, torque table).
4. **Assemble context** — cap at 5 text chunks + 2 diagrams, numbered ``[1]``..
5. **LLM synthesis** — fill ``KNOWLEDGE_PROMPT``, call the LLM with the
   retrieved references, parse the reply.
6. **Attach citations** — every reference used in the answer is mirrored into
   ``state['diagnoses'][...].evidence`` style citations.
7. **3D hint** — if the answer mentions a specific ``part_uid`` (e.g. from a
   torque-spec hit), emit a ``focus_part`` bridge command.
8. **Store reply** — append an assistant message to ``state['messages']``.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

from backend.core.interfaces.agent_interface import AgentInterface
from backend.core.state import DiagnosticState

logger = logging.getLogger("autodiag.agents.knowledge")


MAX_TEXT_CHUNKS = 5
MAX_DIAGRAMS = 2
NO_MATCH_ANSWER = (
    "I couldn't find this in the available manuals. Try rephrasing, or "
    "scan the vehicle for additional context."
)

# Query-type → dispatch keyword sets (task §1 classification spec)
_SPEC_KEYWORDS = (
    "torque", "spec", "specification", "capacity", "pressure",
    "gap", "clearance", "nm", "lb-ft", "lbft", "psi",
)
_WIRING_KEYWORDS = (
    "wiring", "diagram", "schematic", "pinout", "harness", "connector",
)
_PROCEDURE_KEYWORDS = (
    "how do i", "how to", "replace", "remove", "install",
    "bleed", "flush", "procedure", "steps",
)


KNOWLEDGE_PROMPT = """You are an automotive service advisor.
Answer the technician's question using ONLY the provided manual excerpts.
Cite page numbers for every fact you state, using the numbered references
below (e.g. "(see [1] p.42)"). If the excerpts don't contain enough
information, respond with exactly: "I couldn't find this in the available
manuals." Do not invent torque values, specs, or part numbers.

## Vehicle
{make} {model} {year} — profile: {vehicle_profile_id}

## Question
{question}

## Query type
{query_type}

## References
{references_block}

## Answer
Respond in 1-3 short paragraphs, plain text, with inline citations."""


class KnowledgeAgent(AgentInterface):
    """Multimodal RAG agent over the per-vehicle service manual corpus."""

    name = "knowledge"

    def __init__(
        self,
        llm: Any | None = None,
        tools: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(llm=llm, tools=tools)

    async def execute(self, state: DiagnosticState) -> DiagnosticState:
        start = time.time()

        question = _latest_user_question(state)
        if not question:
            return self._finalize_no_question(state, start)

        query_type = _classify_query_type(question)
        vehicle = state.get("vehicle_profile_id") or ""

        retriever = self._resolve_retriever()
        text_hits, diagram_hits, torque_hits = await self._retrieve(
            retriever, question, vehicle, query_type
        )

        references = _build_references(text_hits, diagram_hits, torque_hits)
        citations = _build_citations(references)

        if not references:
            answer = NO_MATCH_ANSWER
            llm_error = "no retrieval hits"
        else:
            prompt = self._render_prompt(state, question, query_type, references)
            answer, llm_error = await self._call_llm(prompt)
            if not answer.strip() or NO_MATCH_ANSWER.split(".")[0] in answer:
                answer = answer.strip() or NO_MATCH_ANSWER

        assistant_msg: dict[str, Any] = {
            "role": "assistant",
            "content": answer,
            "citations": citations,
            "agent": self.name,
        }
        state.setdefault("messages", []).append(assistant_msg)

        self._emit_3d_commands(state, torque_hits, references, answer)

        state["next_agent"] = "supervisor"
        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "retrieve_and_answer",
                "inputs": {
                    "question": question,
                    "query_type": query_type,
                    "vehicle_profile_id": vehicle,
                },
                "outputs": {
                    "text_hits": len(text_hits),
                    "diagram_hits": len(diagram_hits),
                    "torque_hits": len(torque_hits),
                    "citation_count": len(citations),
                    "llm_error": llm_error,
                    "next_agent": "supervisor",
                },
            }
        )
        logger.info(
            "knowledge answered type=%s text=%d diag=%d torque=%d",
            query_type,
            len(text_hits),
            len(diagram_hits),
            len(torque_hits),
        )
        return state

    # ── steps ────────────────────────────────────────────────────────

    async def _retrieve(
        self,
        retriever: Any | None,
        question: str,
        vehicle: str,
        query_type: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Dispatch to the appropriate MCP tool based on query type.

        Dispatch is *exclusive*:

        - ``"wiring"`` → :func:`search_diagram` only (wiring / connector / pinout questions)
        - ``"specification"`` → :func:`get_torque_specs` only (torque / spec / Nm questions)
        - ``"procedure"`` / ``"general"`` → :func:`search_manual` only (everything else)

        This mirrors the manuals MCP server's three primary tools:
        ``search_manual``, ``search_diagram``, ``get_torque_specs``.
        """
        if retriever is None or not vehicle:
            return [], [], []
        text_hits: list[dict[str, Any]] = []
        diagram_hits: list[dict[str, Any]] = []
        torque_hits: list[dict[str, Any]] = []

        if query_type == "wiring":
            # search_diagram → manuals_visual collection (ColQwen2.5 multi-vector)
            try:
                diagram_hits = list(
                    retriever.search_diagram(question, vehicle, top_k=MAX_DIAGRAMS)
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("rag diagram search failed: %s", exc)

        elif query_type == "specification":
            # get_torque_specs → payload-filtered torque_specs table
            component = _extract_component_hint(question)
            try:
                torque_hits = list(retriever.get_torque_specs(component, vehicle))
            except Exception as exc:  # noqa: BLE001
                logger.warning("torque spec lookup failed: %s", exc)

        else:
            # procedure / general → search_manual (manuals_text, BGE-M3 hybrid)
            try:
                text_hits = list(
                    retriever.search_manual(question, vehicle, top_k=MAX_TEXT_CHUNKS)
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("rag text search failed: %s", exc)

        return (
            text_hits[:MAX_TEXT_CHUNKS],
            diagram_hits[:MAX_DIAGRAMS],
            torque_hits,
        )

    def _render_prompt(
        self,
        state: DiagnosticState,
        question: str,
        query_type: str,
        references: list[dict[str, Any]],
    ) -> str:
        return KNOWLEDGE_PROMPT.format(
            make=state.get("make", "unknown"),
            model=state.get("model", "unknown"),
            year=state.get("year", "unknown"),
            vehicle_profile_id=state.get("vehicle_profile_id", "unknown"),
            question=question,
            query_type=query_type,
            references_block=_format_references_block(references),
        )

    async def _call_llm(self, prompt: str) -> tuple[str, str | None]:
        if self.llm is None:
            return "", "no llm configured"
        try:
            response = await self.llm.complete(
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are an automotive service advisor. Answer using "
                            "ONLY the provided manual excerpts. Cite page numbers. "
                            "If unsure say so."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                max_tokens=500,
                temperature=0.2,
            )
            text = getattr(response, "text", "") or ""
            if getattr(response, "is_error", False):
                return text, getattr(response, "error", "llm error")
            return text, None
        except Exception as exc:  # noqa: BLE001
            logger.warning("knowledge llm call failed: %s", exc)
            return "", f"{type(exc).__name__}: {exc}"

    def _emit_3d_commands(
        self,
        state: DiagnosticState,
        torque_hits: list[dict[str, Any]],
        references: list[dict[str, Any]],
        answer: str,
    ) -> None:
        """Highlight the referenced part if a torque-spec hit carries a part_uid."""
        part_uid: str | None = None
        for row in torque_hits:
            if row.get("part_uid"):
                part_uid = row["part_uid"]
                break
        if not part_uid:
            for ref in references:
                if ref.get("part_uid"):
                    part_uid = ref["part_uid"]
                    break
        if not part_uid:
            return
        commands = state.setdefault("pending_commands", [])  # type: ignore[typeddict-item]
        commands.append(
            {
                "method": "focus_part",
                "params": {
                    "part_uid": part_uid,
                    "zoom_level": 0.6,
                    "animate": True,
                },
            }
        )

    def _resolve_retriever(self) -> Any | None:
        """Return the best available retriever.

        Prefers the underlying ``RagRetriever`` obtained directly from the
        manuals MCP server module (avoids JSON-string serialisation overhead).
        Falls back to a directly-registered ``rag_retriever`` tool.
        """
        manuals_server = self.tools.get("manuals_server")
        if manuals_server is not None:
            try:
                return manuals_server._require_retriever()
            except Exception as exc:  # noqa: BLE001
                logger.warning("could not get retriever from manuals_server: %s", exc)
        return self.tools.get("rag_retriever")

    def _finalize_no_question(
        self, state: DiagnosticState, start: float
    ) -> DiagnosticState:
        state["next_agent"] = "supervisor"
        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "retrieve_and_answer",
                "inputs": {"question": None},
                "outputs": {
                    "next_agent": "supervisor",
                    "note": "no user message to answer",
                },
            }
        )
        return state


# ── pure helpers ─────────────────────────────────────────────────────


def _classify_query_type(question: str) -> str:
    q = question.lower()
    if any(w in q for w in _WIRING_KEYWORDS):
        return "wiring"
    if any(w in q for w in _SPEC_KEYWORDS):
        return "specification"
    if any(w in q for w in _PROCEDURE_KEYWORDS):
        return "procedure"
    return "general"


def _latest_user_question(state: DiagnosticState) -> str:
    for msg in reversed(state.get("messages") or []):
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "user":
            content = msg.get("content") or ""
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


_COMPONENT_TOKENS = re.compile(r"[A-Za-z][A-Za-z-]+")


def _extract_component_hint(question: str) -> str:
    """Best-effort noun phrase pull for torque-spec filtering."""
    q = question.lower()
    for anchor in ("spark plug", "oil drain", "ignition coil", "wheel nut", "lug nut"):
        if anchor in q:
            return anchor
    stopwords = {
        "what",
        "whats",
        "is",
        "the",
        "for",
        "a",
        "an",
        "of",
        "me",
        "my",
        "please",
        "tell",
        "show",
        "spec",
        "specs",
        "specification",
        "torque",
        "value",
    }
    tokens = [t for t in _COMPONENT_TOKENS.findall(q) if t not in stopwords]
    return " ".join(tokens[:3]) if tokens else question


def _build_references(
    text_hits: list[dict[str, Any]],
    diagram_hits: list[dict[str, Any]],
    torque_hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    for hit in text_hits:
        refs.append(
            {
                "kind": "text",
                "id": hit.get("id"),
                "source": hit.get("source", "unknown.pdf"),
                "page": hit.get("page"),
                "section": hit.get("section", ""),
                "text": hit.get("text", ""),
            }
        )
    for hit in diagram_hits:
        refs.append(
            {
                "kind": "diagram",
                "id": hit.get("id"),
                "source": hit.get("source", "unknown.pdf"),
                "page": hit.get("page"),
                "caption": hit.get("caption", ""),
                "text": hit.get("caption", ""),
            }
        )
    for hit in torque_hits:
        refs.append(
            {
                "kind": "torque",
                "id": f"torque:{hit.get('component')}",
                "source": hit.get("source", "unknown.pdf"),
                "page": hit.get("page"),
                "component": hit.get("component"),
                "torque_nm": hit.get("torque_nm"),
                "torque_lbft": hit.get("torque_lbft"),
                "part_uid": hit.get("part_uid"),
                "text": (
                    f"{hit.get('component')} torque: {hit.get('torque_nm')} Nm "
                    f"({hit.get('torque_lbft')} lb-ft)"
                ),
            }
        )
    return refs


def _build_citations(references: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "index": i + 1,
            "source": ref.get("source"),
            "page": ref.get("page"),
            "kind": ref.get("kind"),
        }
        for i, ref in enumerate(references)
    ]


def _format_references_block(references: list[dict[str, Any]]) -> str:
    if not references:
        return "(no references retrieved)"
    lines: list[str] = []
    for i, ref in enumerate(references, start=1):
        header = f"[{i}] {ref.get('source', '?')} p.{ref.get('page', '?')}"
        if ref.get("section"):
            header += f" — {ref['section']}"
        if ref.get("kind") == "diagram":
            header += " — (diagram)"
        lines.append(header)
        lines.append(f"    {ref.get('text', '')}")
    return "\n".join(lines)
