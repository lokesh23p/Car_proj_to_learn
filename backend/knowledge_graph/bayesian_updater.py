"""Bayesian edge-weight updater for the autodiag_semantic knowledge graph.

Updates ``(:DTC)-[:CAUSED_BY {weight, evidence_n}]->(:Component)`` edges using
the AutoDiag Bayesian formula:

    P_new = alpha * observation + (1 - alpha) * P_old
    alpha = 2 / (evidence_n + 1)

Confirmations push weight toward 1.0; denials push toward 0.0. The learning
rate decays as evidence accumulates so early corrections have more impact.

DPO pairs are written to ``backend/knowledge_base/dpo_pairs/`` as daily JSONL
files for future fine-tuning.

See CLAUDE.md §16 for the canonical formula reference.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.knowledge_graph.age_client import AsyncAGEClient, AGEClientError

logger = logging.getLogger("autodiag.knowledge_graph.bayesian_updater")

GRAPH = "autodiag_semantic"
# Weight assigned to a brand-new edge created by a correction (strong first signal)
_NEW_EDGE_WEIGHT = 0.67
_NEW_EDGE_EVIDENCE_N = 1

# Resolved at import time so tests can monkeypatch easily
_DPO_DIR = Path(__file__).resolve().parent.parent / "knowledge_base" / "dpo_pairs"


def bayesian_update(p_old: float, evidence_n: int, observation: float) -> tuple[float, int]:
    """Pure Bayesian update — no I/O.

    Args:
        p_old: Current edge weight in [0, 1].
        evidence_n: Number of prior observations.
        observation: 1.0 for confirmation, 0.0 for denial.

    Returns:
        (p_new, evidence_n + 1)

    Raises:
        ValueError: If p_old is out of range or observation is not 0.0 / 1.0.
    """
    if not (0.0 <= p_old <= 1.0):
        raise ValueError(f"p_old out of range: {p_old}")
    if observation not in (0.0, 1.0):
        raise ValueError(f"observation must be 0.0 or 1.0, got {observation}")
    # Clamp alpha to [0, 1]: when evidence_n < 1, the raw formula exceeds 1.0.
    # Clamping gives alpha=1.0 for the first observation (full replacement of prior).
    alpha = min(1.0, 2.0 / (evidence_n + 1))
    p_new = alpha * observation + (1.0 - alpha) * p_old
    # Defensive clamp — floating-point edge cases near 0.0 / 1.0 boundaries.
    p_new = max(0.0, min(1.0, p_new))
    return p_new, evidence_n + 1


class BayesianKGUpdater:
    """Updates CAUSED_BY edge weights in response to technician feedback.

    Args:
        age_client: Open :class:`AsyncAGEClient` instance.
    """

    def __init__(self, age_client: AsyncAGEClient) -> None:
        self._client = age_client

    # ── private helpers ────────────────────────────────────────────────────────

    async def _fetch_edge(
        self, dtc_code: str, part_uid: str
    ) -> tuple[float, int] | None:
        """Return (weight, evidence_n) for the DTC→Component edge, or None if absent."""
        try:
            rows = await self._client.execute_cypher(
                graph=GRAPH,
                query="""
                    MATCH (d:DTC {code: $code})-[r:CAUSED_BY]->(c:Component {part_uid: $part_uid})
                    RETURN r.weight AS weight, r.evidence_n AS evidence_n
                """,
                params={"code": dtc_code, "part_uid": part_uid},
                columns=["weight", "evidence_n"],
            )
        except AGEClientError as exc:
            logger.warning("_fetch_edge failed %s→%s: %s", dtc_code, part_uid, exc)
            return None
        if not rows:
            return None
        return float(rows[0]["weight"]), int(rows[0]["evidence_n"] or 0)

    async def _set_edge(
        self, dtc_code: str, part_uid: str, weight: float, evidence_n: int
    ) -> None:
        """Write updated weight + evidence_n back to the edge."""
        await self._client.execute_cypher(
            graph=GRAPH,
            query="""
                MATCH (d:DTC {code: $code})-[r:CAUSED_BY]->(c:Component {part_uid: $part_uid})
                SET r.weight = $weight,
                    r.evidence_n = $evidence_n,
                    r.last_updated = $last_updated
            """,
            params={
                "code": dtc_code,
                "part_uid": part_uid,
                "weight": weight,
                "evidence_n": evidence_n,
                "last_updated": time.time(),
            },
        )

    async def _create_edge_with_strong_prior(
        self, dtc_code: str, part_uid: str
    ) -> None:
        """Create a new CAUSED_BY edge with strong-signal initial weight.

        Called when a technician correction names a part that had no prior
        relationship with the DTC in the semantic graph.
        """
        # Ensure reference nodes exist in autodiag_semantic before linking.
        await self._client.execute_cypher(
            graph=GRAPH,
            query="MERGE (c:Component {part_uid: $part_uid}) SET c.display_name = $display_name",
            params={
                "part_uid": part_uid,
                "display_name": part_uid.split(".")[-1].replace("_", " ").title(),
            },
        )
        await self._client.execute_cypher(
            graph=GRAPH,
            query="""
                MATCH (d:DTC {code: $code})
                MATCH (c:Component {part_uid: $part_uid})
                CREATE (d)-[r:CAUSED_BY {
                    weight: $weight,
                    evidence_n: $evidence_n,
                    last_updated: $last_updated
                }]->(c)
            """,
            params={
                "code": dtc_code,
                "part_uid": part_uid,
                "weight": _NEW_EDGE_WEIGHT,
                "evidence_n": _NEW_EDGE_EVIDENCE_N,
                "last_updated": time.time(),
            },
        )
        logger.info(
            "Created new CAUSED_BY edge %s→%s weight=%.3f",
            dtc_code, part_uid, _NEW_EDGE_WEIGHT,
        )

    def _write_dpo_pair(
        self,
        dtc_code: str,
        wrong_part_uid: str,
        correct_part_uid: str,
        trace_id: str,
    ) -> None:
        """Append a DPO pair to the daily JSONL file."""
        _DPO_DIR.mkdir(parents=True, exist_ok=True)
        date_str = datetime.now().strftime("%Y-%m-%d")
        dpo_file = _DPO_DIR / f"dpo_pairs_{date_str}.jsonl"
        pair: dict[str, Any] = {
            "trace_id": trace_id,
            "dtc_code": dtc_code,
            "timestamp": time.time(),
            "prompt": f"Diagnose vehicle fault code {dtc_code}. Identify the root cause component.",
            "preferred": {
                "part_uid": correct_part_uid,
                "reasoning": (
                    f"Technician confirmed {correct_part_uid} as the root cause "
                    f"for fault code {dtc_code}."
                ),
            },
            "rejected": {
                "part_uid": wrong_part_uid,
                "reasoning": (
                    f"Technician denied {wrong_part_uid} as the root cause "
                    f"for fault code {dtc_code}."
                ),
            },
        }
        with dpo_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(pair) + "\n")
        logger.info("DPO pair written to %s", dpo_file.name)

    # ── public API ─────────────────────────────────────────────────────────────

    async def update_on_confirmation(
        self, dtc_code: str, part_uid: str, trace_id: str
    ) -> float:
        """Increase CAUSED_BY weight — technician confirmed the diagnosis.

        Args:
            dtc_code: DTC code, e.g. ``"P0301"``.
            part_uid: Component part UID, e.g. ``"PWR.ENG.IGN.CYL1.SPARKPLUG"``.
            trace_id: DecisionTrace node ID for audit linkage.

        Returns:
            Updated weight (p_new), or 0.5 if the edge was not found.
        """
        edge = await self._fetch_edge(dtc_code, part_uid)
        if edge is None:
            logger.warning(
                "update_on_confirmation: no CAUSED_BY edge %s→%s; skipping",
                dtc_code, part_uid,
            )
            return 0.5
        p_old, n = edge
        p_new, n_new = bayesian_update(p_old, n, 1.0)
        await self._set_edge(dtc_code, part_uid, p_new, n_new)
        logger.info(
            "confirmation %s→%s: %.4f → %.4f (n=%d, trace=%s)",
            dtc_code, part_uid, p_old, p_new, n_new, trace_id,
        )
        return p_new

    async def update_on_denial(
        self, dtc_code: str, part_uid: str, trace_id: str
    ) -> float:
        """Decrease CAUSED_BY weight — technician denied the diagnosis.

        Args:
            dtc_code: DTC code.
            part_uid: Component part UID.
            trace_id: DecisionTrace node ID for audit linkage.

        Returns:
            Updated weight (p_new), or 0.5 if the edge was not found.
        """
        edge = await self._fetch_edge(dtc_code, part_uid)
        if edge is None:
            logger.warning(
                "update_on_denial: no CAUSED_BY edge %s→%s; skipping",
                dtc_code, part_uid,
            )
            return 0.5
        p_old, n = edge
        p_new, n_new = bayesian_update(p_old, n, 0.0)
        await self._set_edge(dtc_code, part_uid, p_new, n_new)
        logger.info(
            "denial %s→%s: %.4f → %.4f (n=%d, trace=%s)",
            dtc_code, part_uid, p_old, p_new, n_new, trace_id,
        )
        return p_new

    async def update_on_correction(
        self,
        dtc_code: str,
        wrong_part_uid: str,
        correct_part_uid: str,
        trace_id: str,
    ) -> tuple[float, float]:
        """Handle technician correction: deny wrong part, confirm correct part.

        If the correct part has no prior CAUSED_BY edge, it is created with
        weight ``_NEW_EDGE_WEIGHT`` (strong first signal). A DPO pair is written
        to disk for future fine-tuning.

        Args:
            dtc_code: DTC code.
            wrong_part_uid: Part the system incorrectly diagnosed.
            correct_part_uid: Part the technician identified as the real cause.
            trace_id: DecisionTrace node ID for audit linkage.

        Returns:
            (wrong_weight, correct_weight) after update.
        """
        wrong_weight = await self.update_on_denial(dtc_code, wrong_part_uid, trace_id)

        edge = await self._fetch_edge(dtc_code, correct_part_uid)
        if edge is None:
            await self._create_edge_with_strong_prior(dtc_code, correct_part_uid)
            correct_weight = _NEW_EDGE_WEIGHT
        else:
            correct_weight = await self.update_on_confirmation(
                dtc_code, correct_part_uid, trace_id
            )

        self._write_dpo_pair(dtc_code, wrong_part_uid, correct_part_uid, trace_id)

        logger.info(
            "correction %s: wrong=%s→%.4f correct=%s→%.4f trace=%s",
            dtc_code, wrong_part_uid, wrong_weight,
            correct_part_uid, correct_weight, trace_id,
        )
        return wrong_weight, correct_weight
