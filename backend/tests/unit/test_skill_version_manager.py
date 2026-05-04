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
