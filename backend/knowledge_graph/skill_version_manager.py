"""ACE SkillVersion promotion — creates new SkillVersion nodes after human approval.

Called after handle_submit_skill_review sets status='human_approved'.
Never auto-promotes; always requires explicit call to promote_proposal().
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from backend.knowledge_graph.age_client import AsyncAGEClient

logger = logging.getLogger("autodiag.knowledge_graph.skill_version_manager")

_PROCEDURAL = "autodiag_procedural"
_EPISODIC   = "autodiag_episodic"


def next_version(current: str) -> str:
    """Bump the minor component of a 'MAJOR.MINOR.PATCH' version string.

    Args:
        current: Version string like '0.1.0'. Falls back to '0.1.0' if unparseable.

    Returns:
        Version string with minor incremented, patch reset to 0.
    """
    try:
        parts = current.split(".")
        if len(parts) != 3:
            raise ValueError
        major, minor, _ = int(parts[0]), int(parts[1]), int(parts[2])
        return f"{major}.{minor + 1}.0"
    except (ValueError, AttributeError):
        return "0.1.0"


async def calculate_success_rate(
    age_client: AsyncAGEClient,
    dtc_pattern: str,
    vehicle_class: str,
) -> float:
    """Compute success_rate = confirmed / total outcomes for a (DTC, vehicle_class) pattern.

    Args:
        age_client: Open AsyncAGEClient.
        dtc_pattern: DTC code, e.g. 'P0301'.
        vehicle_class: '{make}/{model}' string.

    Returns:
        Float in [0, 1]. Returns 0.0 if no outcomes found.
    """
    rows = await age_client.execute_cypher(
        graph=_EPISODIC,
        query="""
            MATCH (t:DecisionTrace)-[:RELATED_DTC]->(d:DTC {code: $dtc})
            MATCH (t)-[:HAS_OUTCOME]->(o:Outcome)
            WHERE t.vehicle_class = $vehicle_class
            RETURN count(o)                                           AS total,
                   count(CASE WHEN o.status = 'confirmed' THEN 1 END) AS confirmed
        """,
        params={"dtc": dtc_pattern, "vehicle_class": vehicle_class},
        columns=["total", "confirmed"],
    )
    if not rows:
        return 0.0
    total     = int(rows[0].get("total") or 0)
    confirmed = int(rows[0].get("confirmed") or 0)
    return confirmed / total if total > 0 else 0.0


import json as _json

_DTC_SKILL_MAP: dict[str, str] = {
    "P": "dtc-pattern-analysis",
    "B": "dtc-pattern-analysis",
    "C": "dtc-pattern-analysis",
    "U": "dtc-pattern-analysis",
}


def _skill_for_dtc(dtc_code: str) -> str:
    prefix = dtc_code[0].upper() if dtc_code else "P"
    return _DTC_SKILL_MAP.get(prefix, "dtc-pattern-analysis")


async def promote_proposal(
    age_client: AsyncAGEClient,
    proposal_id: str,
) -> dict[str, Any]:
    """Promote a human_approved PendingProposal to a new SkillVersion.

    Steps:
        1. Fetch the PendingProposal (must have status='human_approved').
        2. Find the current SkillVersion for the matching DiagnosticSkill.
        3. Calculate success_rate from episodic Outcome data.
        4. Create new SkillVersion node with bumped version.
        5. Set SUPERSEDES edge from new -> old version.
        6. Mark proposal status='promoted'.

    Args:
        age_client: Open AsyncAGEClient.
        proposal_id: ID of the human_approved PendingProposal.

    Returns:
        Dict with keys: new_version, skill_name, success_rate, new_version_id.
        Or {"error": str} if the proposal was not found or not approved.
    """
    # 1. Fetch proposal
    rows = await age_client.execute_cypher(
        graph=_PROCEDURAL,
        query="""
            MATCH (p:PendingProposal {id: $id, status: 'human_approved'})
            RETURN p.id AS id, p.dtc_pattern AS dtc_pattern,
                   p.vehicle_class AS vehicle_class,
                   p.proposed_change AS proposed_change,
                   p.supporting_trace_ids AS supporting_trace_ids
        """,
        params={"id": proposal_id},
        columns=["id","dtc_pattern","vehicle_class","proposed_change","supporting_trace_ids"],
    )
    if not rows:
        return {"error": f"Proposal {proposal_id} not found or not human_approved"}

    proposal = rows[0]
    skill_name = _skill_for_dtc(str(proposal["dtc_pattern"]))

    # 2. Find current SkillVersion
    sv_rows = await age_client.execute_cypher(
        graph=_PROCEDURAL,
        query="""
            MATCH (s:DiagnosticSkill {name: $name})-[:HAS_VERSION]->(v:SkillVersion)
            RETURN s.name AS skill_name, v.version AS version, v.id AS version_id
            ORDER BY v.created_at DESC LIMIT 1
        """,
        params={"name": skill_name},
        columns=["skill_name","version","version_id"],
    )
    current_version = sv_rows[0]["version"] if sv_rows else "0.0.0"
    current_sv_id   = sv_rows[0]["version_id"] if sv_rows else None
    new_version_str = next_version(str(current_version))
    new_sv_id       = f"sv-{uuid.uuid4().hex[:12]}"

    # 3. Calculate success_rate
    success_rate = await calculate_success_rate(
        age_client,
        str(proposal["dtc_pattern"]),
        str(proposal.get("vehicle_class") or "unknown"),
    )

    # 4. Create new SkillVersion
    await age_client.execute_cypher(
        graph=_PROCEDURAL,
        query="""
            MATCH (s:DiagnosticSkill {name: $skill_name})
            CREATE (v:SkillVersion {
                id:            $sv_id,
                version:       $version,
                created_at:    $ts,
                success_rate:  $success_rate,
                sample_size:   $sample_size,
                vehicle_class: $vehicle_class,
                prompt_hash:   $proposal_id
            })
            CREATE (s)-[:HAS_VERSION]->(v)
        """,
        params={
            "skill_name":   skill_name,
            "sv_id":        new_sv_id,
            "version":      new_version_str,
            "ts":           time.time(),
            "success_rate": success_rate,
            "sample_size":  len(_json.loads(proposal.get("supporting_trace_ids") or "[]")),
            "vehicle_class": str(proposal.get("vehicle_class") or "unknown"),
            "proposal_id":  proposal_id,
        },
    )

    # 5. SUPERSEDES edge
    if current_sv_id:
        await age_client.execute_cypher(
            graph=_PROCEDURAL,
            query="""
                MATCH (new:SkillVersion {id: $new_id})
                MATCH (old:SkillVersion {id: $old_id})
                CREATE (new)-[:SUPERSEDES]->(old)
            """,
            params={"new_id": new_sv_id, "old_id": current_sv_id},
        )

    # 6. Mark proposal promoted
    await age_client.execute_cypher(
        graph=_PROCEDURAL,
        query="""
            MATCH (p:PendingProposal {id: $id})
            SET p.status = 'promoted', p.promoted_to_version = $version, p.promoted_at = $ts
        """,
        params={"id": proposal_id, "version": new_version_str, "ts": time.time()},
    )

    logger.info(
        "SkillVersion promoted: %s v%s success_rate=%.2f",
        skill_name, new_version_str, success_rate,
    )
    return {
        "new_version":    new_version_str,
        "new_version_id": new_sv_id,
        "skill_name":     skill_name,
        "success_rate":   success_rate,
    }
