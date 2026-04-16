"""Unit tests for backend.agents.tools.dtc_resolver."""
from __future__ import annotations

from pathlib import Path

import pytest

from backend.agents.tools.dtc_resolver import DtcResolver, _default_assets_root


@pytest.fixture
def assets_root() -> Path:
    """Real assets directory shipped with the repo (toyota_corolla_2020)."""
    root = _default_assets_root()
    assert (root / "toyota_corolla_2020" / "dtc_mesh_map.json").exists()
    return root


@pytest.fixture
def resolver(assets_root: Path) -> DtcResolver:
    return DtcResolver(assets_root=assets_root)


class TestExactMatch:
    def test_p0301_resolves(self, resolver: DtcResolver) -> None:
        result = resolver.resolve("P0301", "toyota_corolla_2020")
        assert result["ok"] is True
        assert result["match_type"] == "exact"
        assert result["inferred"] is False
        assert "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1" in result["part_uids"]
        assert "PWR.ENG.IGN.CYLHEAD.COIL.CYL1" in result["part_uids"]
        assert result["severity"] == "warning"
        assert "Misfire" in result["description"]

    def test_case_insensitive(self, resolver: DtcResolver) -> None:
        a = resolver.resolve("p0301", "toyota_corolla_2020")
        b = resolver.resolve("P0301", "toyota_corolla_2020")
        assert a["part_uids"] == b["part_uids"]

    def test_co_occurs_with_populated(self, resolver: DtcResolver) -> None:
        result = resolver.resolve("P0301", "toyota_corolla_2020")
        assert "P0300" in result["co_occurs_with"]

    def test_critical_severity(self, resolver: DtcResolver) -> None:
        result = resolver.resolve("C0035", "toyota_corolla_2020")
        assert result["severity"] == "critical"


class TestPrefixFallback:
    def test_unknown_p03xx_falls_back_to_ignition_parts(self, resolver: DtcResolver) -> None:
        result = resolver.resolve("P0307", "toyota_corolla_2020")  # not in map
        assert result["ok"] is True
        assert result["match_type"] == "prefix"
        assert result["inferred"] is True
        assert any("IGN" in p for p in result["part_uids"])
        assert any("SPARKPLUG" in p for p in result["part_uids"])

    def test_unknown_completely_returns_miss(self, resolver: DtcResolver) -> None:
        result = resolver.resolve("Z9999", "toyota_corolla_2020")
        assert result["ok"] is False
        assert result["match_type"] == "none"
        assert result["part_uids"] == []


class TestRunInterface:
    @pytest.mark.asyncio
    async def test_run_dispatches_to_resolve(self, resolver: DtcResolver) -> None:
        result = await resolver.run(
            {"dtc_code": "P0301", "vehicle_profile_id": "toyota_corolla_2020"}
        )
        assert result["ok"] is True
        assert result["code"] == "P0301"

    @pytest.mark.asyncio
    async def test_run_missing_param_returns_error(self, resolver: DtcResolver) -> None:
        result = await resolver.run({"dtc_code": "P0301"})
        assert result["ok"] is False
        assert "missing param" in result["error"]


class TestPreloadedAndMissing:
    def test_preloaded_map_is_used(self) -> None:
        fake = {
            "dtcs": {
                "P9999": {
                    "description": "fake",
                    "severity": "info",
                    "system": "test",
                    "part_uids": ["TEST.PART.ONE"],
                    "primary_part_uid": "TEST.PART.ONE",
                    "co_occurs_with": [],
                }
            }
        }
        r = DtcResolver(preloaded_maps={"fake_vehicle": fake})
        result = r.resolve("P9999", "fake_vehicle")
        assert result["ok"] is True
        assert result["part_uids"] == ["TEST.PART.ONE"]

    def test_missing_vehicle_returns_error(self, tmp_path: Path) -> None:
        r = DtcResolver(assets_root=tmp_path)
        result = r.resolve("P0301", "no_such_vehicle")
        assert result["ok"] is False
        assert "not found" in result["error"]

    def test_caches_loaded_map(self, assets_root: Path) -> None:
        r = DtcResolver(assets_root=assets_root)
        r.resolve("P0301", "toyota_corolla_2020")
        assert "toyota_corolla_2020" in r._cache  # type: ignore[attr-defined]
