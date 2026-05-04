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
