import pytest
from unittest.mock import AsyncMock


def test_next_version_minor_bump():
    from backend.knowledge_graph.skill_version_manager import next_version
    assert next_version("0.1.0") == "0.2.0"


def test_next_version_two_digit():
    from backend.knowledge_graph.skill_version_manager import next_version
    assert next_version("0.9.0") == "0.10.0"


def test_next_version_invalid_falls_back():
    from backend.knowledge_graph.skill_version_manager import next_version
    assert next_version("") == "0.1.0"
    assert next_version("not-semver") == "0.1.0"


@pytest.mark.asyncio
async def test_calculate_success_rate_from_outcomes():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = [
        {"total": 5, "confirmed": 4}
    ]
    from backend.knowledge_graph.skill_version_manager import calculate_success_rate
    rate = await calculate_success_rate(mock_client, "P0301", "Toyota/Corolla")
    assert rate == pytest.approx(0.8)


@pytest.mark.asyncio
async def test_calculate_success_rate_no_outcomes_defaults_to_zero():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = [{"total": 0, "confirmed": 0}]
    from backend.knowledge_graph.skill_version_manager import calculate_success_rate
    rate = await calculate_success_rate(mock_client, "P0301", "Toyota/Corolla")
    assert rate == 0.0


@pytest.mark.asyncio
async def test_promote_proposal_creates_skill_version():
    mock_client = AsyncMock()
    # Calls in order:
    # 1. fetch proposal
    # 2. fetch current SkillVersion
    # 3. calculate_success_rate (outcome query)
    # 4. create new SkillVersion node
    # 5. SUPERSEDES edge
    # 6. mark proposal promoted
    mock_client.execute_cypher.side_effect = [
        [{"id": "prop-abc", "dtc_pattern": "P0301", "vehicle_class": "Toyota/Corolla",
          "proposed_change": "Increase weight", "supporting_trace_ids": '["t1","t2","t3"]'}],
        [{"skill_name": "dtc-pattern-analysis", "version": "0.1.0", "version_id": "sv-001"}],
        [{"total": 5, "confirmed": 4}],  # success_rate query
        [],  # CREATE new SkillVersion
        [],  # SUPERSEDES edge
        [],  # mark proposal promoted
    ]
    from backend.knowledge_graph.skill_version_manager import promote_proposal
    result = await promote_proposal(mock_client, "prop-abc")
    assert result["new_version"] == "0.2.0"
    assert result["skill_name"] == "dtc-pattern-analysis"
    assert result["success_rate"] == pytest.approx(0.8)
    assert mock_client.execute_cypher.call_count == 6


@pytest.mark.asyncio
async def test_promote_proposal_missing_returns_error():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = []  # proposal not found
    from backend.knowledge_graph.skill_version_manager import promote_proposal
    result = await promote_proposal(mock_client, "prop-missing")
    assert result.get("error") is not None


@pytest.mark.asyncio
async def test_promote_proposal_requires_human_approved_status():
    """promote_proposal returns error when proposal exists but status != human_approved.

    The MATCH in promote_proposal filters by status='human_approved', so a
    curator_approved (or any other) proposal returns empty rows, triggering
    the not-found guard.
    """
    mock_client = AsyncMock()
    # Simulate a proposal that exists in the graph but with status='curator_approved'
    # The query filters on status='human_approved', so it returns no rows.
    mock_client.execute_cypher.return_value = []
    from backend.knowledge_graph.skill_version_manager import promote_proposal
    result = await promote_proposal(mock_client, "prop-curator-only")
    assert "error" in result
    assert "not human_approved" in result["error"]
    # Only one execute_cypher call should occur (the failed fetch — no further writes)
    assert mock_client.execute_cypher.call_count == 1


@pytest.mark.asyncio
async def test_promote_proposal_no_supersedes_when_no_prior_version():
    """When no existing SkillVersion exists, the SUPERSEDES edge step is skipped."""
    mock_client = AsyncMock()
    mock_client.execute_cypher.side_effect = [
        # 1. fetch proposal (human_approved)
        [{"id": "prop-new", "dtc_pattern": "P0420", "vehicle_class": "Honda/Civic",
          "proposed_change": "Increase weight for cat converter", "supporting_trace_ids": '["t1"]'}],
        # 2. find current SkillVersion — none exists
        [],
        # 3. calculate_success_rate
        [{"total": 3, "confirmed": 3}],
        # 4. create new SkillVersion
        [],
        # 5. mark proposal promoted (no SUPERSEDES step because current_sv_id is None)
        [],
    ]
    from backend.knowledge_graph.skill_version_manager import promote_proposal
    result = await promote_proposal(mock_client, "prop-new")
    assert "error" not in result
    assert result["new_version"] == "0.1.0"
    # 5 calls total: fetch + find_sv + success_rate + create + mark_promoted
    assert mock_client.execute_cypher.call_count == 5
