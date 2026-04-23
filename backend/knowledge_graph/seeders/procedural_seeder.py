"""Seed ``autodiag_procedural`` with initial DiagnosticSkill and SkillVersion nodes.

Seeds three skills representing the core diagnostic capabilities. Each skill
starts with ``executions=0`` and no ``success_rate`` (the property is absent
until the first outcome is recorded — AGE agtype does not store explicit null).

Usage::

    from backend.knowledge_graph.age_client import AsyncAGEClient
    from backend.knowledge_graph.seeders.procedural_seeder import run

    async with AsyncAGEClient(dsn) as client:
        stats = await run(client)
"""
from __future__ import annotations

import logging
import time
from typing import Any

from backend.knowledge_graph.age_client import AsyncAGEClient

logger = logging.getLogger("autodiag.knowledge_graph.seeders.procedural")

GRAPH = "autodiag_procedural"

_SKILLS: list[dict[str, str]] = [
    {
        "name": "dtc-pattern-analysis",
        "description": (
            "Root-cause analysis: maps DTC codes to causal components via "
            "CAUSED_BY edges weighted by Bayesian evidence."
        ),
        "version": "0.1.0",
    },
    {
        "name": "sensor-anomaly-correlation",
        "description": (
            "Correlates sensor anomalies (threshold, z-score, IsolationForest) "
            "with DTC patterns to narrow fault hypotheses."
        ),
        "version": "0.1.0",
    },
    {
        "name": "precedent-retrieval",
        "description": (
            "Hybrid GraphRAG retrieval over episodic DecisionTrace nodes, "
            "combining semantic similarity with entity overlap and recency."
        ),
        "version": "0.1.0",
    },
]


async def run(client: AsyncAGEClient) -> dict[str, Any]:
    """Seed the ``autodiag_procedural`` graph.

    Args:
        client: Open :class:`AsyncAGEClient` instance.

    Returns:
        Stats dict with keys ``skills_seeded``, ``versions_seeded``.
    """
    now = time.time()
    skills_seeded = 0
    versions_seeded = 0

    for skill in _SKILLS:
        name = skill["name"]
        versions: list[str] = [skill["version"]]

        # Upsert DiagnosticSkill node
        await client.execute_cypher(
            GRAPH,
            """
            MERGE (s:DiagnosticSkill {name: $name})
            SET s.description = $description
            """,
            params={"name": name, "description": skill["description"]},
        )
        skills_seeded += 1

        for version in versions:
            # Upsert SkillVersion node (keyed by name + version)
            await client.execute_cypher(
                GRAPH,
                """
                MERGE (v:SkillVersion {name: $name, version: $version})
                SET v.executions = COALESCE(v.executions, 0),
                    v.created_at = CASE WHEN v.created_at IS NULL THEN $created_at ELSE v.created_at END
                """,
                params={"name": name, "version": version, "created_at": now},
            )

            # Link skill → version
            await client.execute_cypher(
                GRAPH,
                """
                MATCH (s:DiagnosticSkill {name: $name})
                MATCH (v:SkillVersion {name: $name, version: $version})
                MERGE (s)-[:HAS_VERSION]->(v)
                """,
                params={"name": name, "version": version},
            )
            versions_seeded += 1

        logger.info("Seeded procedural skill: %s v%s", name, versions[0])

    stats: dict[str, Any] = {
        "skills_seeded": skills_seeded,
        "versions_seeded": versions_seeded,
    }
    logger.info("Procedural seeder complete: %s", stats)
    return stats
