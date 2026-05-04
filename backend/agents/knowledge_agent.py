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
import os
import re
import time
from typing import Any

from backend.core.interfaces.agent_interface import AgentInterface
from backend.core.state import DiagnosticState

logger = logging.getLogger("autodiag.agents.knowledge")


MAX_TEXT_CHUNKS = 5
MAX_DIAGRAMS = 2
KNOWLEDGE_MAX_TOKENS = 1200
KNOWLEDGE_TEMPERATURE = 1.0
NO_MATCH_ANSWER = (
    "I couldn't find this in the available manuals. Try rephrasing, or "
    "scan the vehicle for additional context."
)
RAG_DISABLED_SYSTEM_PROMPT = (
    "You are AutoDiag's vehicle diagnostics assistant. "
    "Help with symptoms, DTCs, repair reasoning, safety warnings, and next checks. "
    "Answer with at most 6 concise checks. Stop after the checklist. "
    "Do not claim manual citations."
)


def _rag_disabled() -> bool:
    return (os.getenv("AUTODIAG_DISABLE_RAG", "0").strip().lower() in {"1", "true", "yes", "on"})


def _format_telemetry_context(state: DiagnosticState) -> str:
    """Build a readable telemetry block from whatever is live in state.

    Returns empty string if no telemetry is present.
    """
    parts: list[str] = []

    vehicle = " ".join(
        filter(None, [str(state.get("year", "")), state.get("make", ""), state.get("model", "")])
    ).strip()
    if vehicle:
        parts.append(f"Vehicle: {vehicle}")

    dtcs = state.get("dtc_codes") or []
    if dtcs:
        lines = ", ".join(
            f"{d['code']} — {d.get('description', '')} ({d.get('severity', '')})"
            for d in dtcs
        )
        parts.append(f"Active DTCs: {lines}")

    sensors = state.get("sensor_readings") or []
    if sensors:
        lines = ", ".join(
            f"{s.get('name', s['pid'])}: {s['value']} {s.get('unit', '')}" for s in sensors
        )
        parts.append(f"Live sensors: {lines}")

    anomalies = state.get("anomaly_flags") or []
    if anomalies:
        lines = ", ".join(str(a.get("description", a)) for a in anomalies[:5])
        parts.append(f"Anomalies: {lines}")

    return "\n".join(parts)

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
{past_cases}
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

        rag_disabled = _rag_disabled()
        retriever = None if rag_disabled else self._resolve_retriever()
        if rag_disabled:
            logger.info("knowledge.rag bypass enabled — skipping retriever/manual lookups")
        retrieval_error: str | None = None
        if retriever is None or not vehicle:
            # Without a retriever or vehicle context we cannot answer deterministically.
            # Treat this as a fail-soft runtime error and terminate to avoid
            # supervisor ↔ knowledge ping-pong loops.
            text_hits, diagram_hits, torque_hits = [], [], []
            retrieval_blocked = True
        else:
            retrieval_blocked = False
            text_hits, diagram_hits, torque_hits, retrieval_error = await self._retrieve(
                retriever, question, vehicle, query_type
            )

        references = _build_references(text_hits, diagram_hits, torque_hits)
        citations = _build_citations(references)

        precedents: list[dict] = []
        if not _rag_disabled():
            age_client = self.tools.get("age_client")
            qdrant_client = self.tools.get("qdrant_client")
            if age_client and qdrant_client:
                try:
                    from backend.knowledge_graph.precedent_retrieval import retrieve_precedents
                    dtc_codes = [d["code"] for d in (state.get("dtc_codes") or []) if d.get("code")]
                    precedents = await retrieve_precedents(
                        age_client=age_client,
                        qdrant_client=qdrant_client,
                        dtc_codes=dtc_codes,
                        part_uid=state.get("selected_part_uid"),
                        query_text=question,
                        collection="decision_traces",
                        top_k=5,
                    )
                except Exception:
                    logger.warning("precedent retrieval failed, continuing without", exc_info=True)

        rag_fallback_used = False
        if retrieval_blocked:
            if rag_disabled and self.llm is not None:
                try:
                    answer = await self._llm_fallback(state, question)
                    llm_error = None
                    rag_fallback_used = True
                except Exception as exc:  # noqa: BLE001
                    logger.warning("knowledge.llm_fallback failed: %s", exc)
                    answer = NO_MATCH_ANSWER
                    llm_error = str(exc)
            else:
                answer = NO_MATCH_ANSWER
                llm_error = (
                    "RAG disabled by AUTODIAG_DISABLE_RAG"
                    if rag_disabled
                    else "retrieval unavailable (missing vehicle_profile_id or retriever)"
                )
        elif retrieval_error:
            # Qdrant/retriever raised during search — treat as a terminal error so
            # the graph does not bounce supervisor ↔ knowledge until recursion_limit.
            answer = NO_MATCH_ANSWER
            llm_error = retrieval_error
        elif not references:
            # Retriever worked but found nothing for this query.
            # Treat as terminal: bouncing to supervisor re-routes back here
            # because the supervisor has no memory of visited specialists and
            # will classify the same message as 'knowledge' every time.
            answer = NO_MATCH_ANSWER
            llm_error = "no_references_found"
        else:
            prompt = self._render_prompt(state, question, query_type, references, precedents)
            answer, llm_error = await self._call_llm(prompt)
            if llm_error:
                answer = _deterministic_answer_from_references(
                    references=references,
                    query_type=query_type,
                    llm_error=llm_error,
                )
            elif not answer.strip() or NO_MATCH_ANSWER.split(".")[0] in answer:
                answer = answer.strip() or NO_MATCH_ANSWER

        assistant_msg: dict[str, Any] = {
            "role": "assistant",
            "content": answer,
            "citations": citations,
            "agent": self.name,
        }
        state.setdefault("messages", []).append(assistant_msg)

        self._emit_3d_commands(state, torque_hits, references, answer)

        # Routing contract:
        # - llm_error set (LLM failure, Qdrant down, retrieval blocked) → END
        #   Prevents supervisor ↔ knowledge ping-pong when infrastructure is absent.
        # - rag_fallback_used (answered via LLM without RAG) → END
        #   Supervisor has no memory of visited nodes; re-routing here repeats the call.
        # - llm_error None, references present → supervisor (answered from RAG, follow-up ok)
        next_agent = "END" if (llm_error or self.llm is None or rag_fallback_used) else "supervisor"
        state["next_agent"] = next_agent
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
                    "retrieval_error": retrieval_error,
                    "llm_error": llm_error,
                    "next_agent": next_agent,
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
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], str | None]:
        """Dispatch to the appropriate MCP tool based on query type.

        Dispatch is *exclusive*:

        - ``"wiring"`` → :func:`search_diagram` only (wiring / connector / pinout questions)
        - ``"specification"`` → :func:`get_torque_specs` only (torque / spec / Nm questions)
        - ``"procedure"`` / ``"general"`` → :func:`search_manual` only (everything else)

        Returns a 4-tuple ``(text_hits, diagram_hits, torque_hits, retrieval_error)``.
        ``retrieval_error`` is a non-None string when the underlying store raised —
        e.g. Qdrant is unreachable. Callers must treat this as a terminal condition
        (route to END) to prevent supervisor ↔ knowledge ping-pong loops.
        """
        if retriever is None or not vehicle:
            return [], [], [], None
        text_hits: list[dict[str, Any]] = []
        diagram_hits: list[dict[str, Any]] = []
        torque_hits: list[dict[str, Any]] = []
        retrieval_error: str | None = None

        if query_type == "wiring":
            # search_diagram → manuals_visual collection (ColQwen2.5 multi-vector)
            try:
                diagram_hits = list(
                    retriever.search_diagram(question, vehicle, top_k=MAX_DIAGRAMS)
                )
            except Exception as exc:  # noqa: BLE001
                retrieval_error = f"diagram search failed: {type(exc).__name__}: {exc}"
                logger.warning("rag diagram search failed: %s", exc)

        elif query_type == "specification":
            # get_torque_specs → payload-filtered torque_specs table
            component = _extract_component_hint(question)
            try:
                torque_hits = list(retriever.get_torque_specs(component, vehicle))
            except Exception as exc:  # noqa: BLE001
                retrieval_error = f"torque spec lookup failed: {type(exc).__name__}: {exc}"
                logger.warning("torque spec lookup failed: %s", exc)

        else:
            # procedure / general → search_manual (manuals_text, BGE-M3 hybrid)
            try:
                text_hits = list(
                    retriever.search_manual(question, vehicle, top_k=MAX_TEXT_CHUNKS)
                )
            except Exception as exc:  # noqa: BLE001
                retrieval_error = f"text search failed: {type(exc).__name__}: {exc}"
                logger.warning("rag text search failed: %s", exc)

        return (
            text_hits[:MAX_TEXT_CHUNKS],
            diagram_hits[:MAX_DIAGRAMS],
            torque_hits,
            retrieval_error,
        )

    def _render_prompt(
        self,
        state: DiagnosticState,
        question: str,
        query_type: str,
        references: list[dict[str, Any]],
        precedents: list[dict[str, Any]] | None = None,
    ) -> str:
        return KNOWLEDGE_PROMPT.format(
            make=state.get("make", "unknown"),
            model=state.get("model", "unknown"),
            year=state.get("year", "unknown"),
            vehicle_profile_id=state.get("vehicle_profile_id", "unknown"),
            question=question,
            query_type=query_type,
            references_block=_format_references_block(references),
            past_cases=_format_past_cases(precedents or []),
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
                max_tokens=KNOWLEDGE_MAX_TOKENS,
                temperature=KNOWLEDGE_TEMPERATURE,
            )
            text = getattr(response, "text", "") or ""
            if getattr(response, "is_error", False):
                return text, getattr(response, "error", "llm error")
            return text, None
        except Exception as exc:  # noqa: BLE001
            logger.warning("knowledge llm call failed: %s", exc)
            return "", f"{type(exc).__name__}: {exc}"

    async def _llm_fallback(self, state: DiagnosticState, question: str) -> str:
        """Call the LLM as a general automotive assistant without RAG context."""
        telemetry = _format_telemetry_context(state)
        system_content = RAG_DISABLED_SYSTEM_PROMPT
        if telemetry:
            system_content += (
                "\n\nCurrent vehicle state (use only if the question is about it):\n"
                + telemetry
            )
        response = await self.llm.complete(
            messages=[
                {"role": "system", "content": system_content},
                {"role": "user", "content": question},
            ],
            max_tokens=KNOWLEDGE_MAX_TOKENS,
            temperature=KNOWLEDGE_TEMPERATURE,
        )
        text = getattr(response, "text", "") or ""
        if getattr(response, "is_error", False):
            raise RuntimeError(getattr(response, "error", "llm error"))
        return text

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
        # Route to END, not supervisor. With no question in state the supervisor
        # would fall through to DEFAULT_INTENT='knowledge' and re-enter here
        # immediately, creating a supervisor ↔ knowledge ping-pong loop.
        state["next_agent"] = "END"
        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "retrieve_and_answer",
                "inputs": {"question": None},
                "outputs": {
                    "next_agent": "END",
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


def _format_past_cases(precedents: list[dict[str, Any]]) -> str:
    """Format top precedent traces as a ## Past Cases prompt section."""
    if not precedents:
        return ""
    lines = ["\n## Past Cases"]
    for i, p in enumerate(precedents[:5], start=1):
        status = p.get("outcome_status", "unknown")
        dtcs = ", ".join(p.get("dtc_codes") or []) or "—"
        part = p.get("part_uid") or "—"
        score = f"{p.get('score', 0.0):.2f}"
        lines.append(
            f"[Case {i}] DTCs: {dtcs} | Part: {part} | Outcome: {status} | Relevance: {score}"
        )
    return "\n".join(lines) + "\n"


def _deterministic_answer_from_references(
    *,
    references: list[dict[str, Any]],
    query_type: str,
    llm_error: str,
) -> str:
    """Build a deterministic fallback answer when LLM synthesis is unavailable."""
    if not references:
        return NO_MATCH_ANSWER

    if query_type == "specification":
        torque_rows = [r for r in references if r.get("kind") == "torque"]
        if torque_rows:
            row = torque_rows[0]
            component = row.get("component") or "component"
            nm = row.get("torque_nm")
            lbft = row.get("torque_lbft")
            source = row.get("source", "manual")
            page = row.get("page", "?")
            return (
                "Fallback mode (LLM unavailable): "
                f"{component} torque is {nm} Nm ({lbft} lb-ft) "
                f"from {source} page {page}."
            )

    ref = references[0]
    snippet = str(ref.get("text") or "").strip()
    source = ref.get("source", "manual")
    page = ref.get("page", "?")
    if len(snippet) > 220:
        snippet = f"{snippet[:217]}..."
    return (
        "Fallback mode (LLM unavailable): "
        f"using {source} page {page}. "
        f"Reference snippet: {snippet or 'No snippet available.'} "
        f"(reason: {llm_error})"
    )
