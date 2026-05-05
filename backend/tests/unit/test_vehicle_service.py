"""Unit tests for the VIN-based vehicle resolution service."""
from __future__ import annotations

import pytest

from backend.services.vehicle_service import (
    VIN_YEAR_TABLE,
    VehicleProfile,
    decode_vin_year,
    default_manifest_path,
    load_manifest,
    resolve_vehicle_model,
)


# ─────────────────────────────────────────────────────── year decoding


def test_decode_vin_year_2010() -> None:
    assert decode_vin_year("A") == 2010


def test_decode_vin_year_2020() -> None:
    assert decode_vin_year("L") == 2020


def test_decode_vin_year_2024() -> None:
    # A,B,C,D,E,F,G,H,J,K,L,M,N,P,R → R is index 14 → 2010+14 = 2024
    assert decode_vin_year("R") == 2024


def test_decode_vin_year_2030_last_letter() -> None:
    assert decode_vin_year("Y") == 2030


def test_decode_vin_year_digits_2031_2039() -> None:
    assert decode_vin_year("1") == 2031
    assert decode_vin_year("9") == 2039


def test_decode_vin_year_lowercase_accepted() -> None:
    assert decode_vin_year("l") == 2020


def test_decode_vin_year_skips_forbidden_letters() -> None:
    for ch in "IOQUZ":
        with pytest.raises(ValueError):
            decode_vin_year(ch)


def test_decode_vin_year_rejects_zero() -> None:
    with pytest.raises(ValueError):
        decode_vin_year("0")


def test_decode_vin_year_rejects_empty() -> None:
    with pytest.raises(ValueError):
        decode_vin_year("")


def test_year_table_is_complete_and_unique() -> None:
    # 21 letters + 9 digits = 30 distinct year codes covering 2010..2039
    assert len(VIN_YEAR_TABLE) == 30
    assert set(VIN_YEAR_TABLE.values()) == set(range(2010, 2040))


# ───────────────────────────────────────────────────────────── manifest


def test_load_manifest_reads_from_disk() -> None:
    manifest = load_manifest()
    assert "vehicles" in manifest
    ids = {v["asset_id"] for v in manifest["vehicles"]}
    assert "generic_dev_vehicle" in ids
    assert "generic_sedan" in ids


def test_default_manifest_path_resolves_under_project_root() -> None:
    path = default_manifest_path()
    assert path.exists()
    assert path.name == "manifest.json"


# ─────────────────────────────────────────────────────────── resolution


def test_simulator_vin_resolves_to_generic_dev_vehicle() -> None:
    profile = resolve_vehicle_model("GNDEV0000A0000001")
    assert isinstance(profile, VehicleProfile)
    assert profile.id == "generic_dev_vehicle"
    assert profile.make == "Generic"
    assert profile.model == "DevSedan"
    assert profile.year_range == (2020, 2030)
    assert profile.vin == "GNDEV0000A0000001"
    # Year code 'A' = 2010, outside the profile's [2020,2030] — resolver
    # must still return the matched profile (loose year check).
    assert profile.decoded_year == 2010


def test_simulator_vin_loads_sensor_thresholds_from_yaml() -> None:
    profile = resolve_vehicle_model("GNDEV0000A0000001")
    # The generic_dev_vehicle profile has 16 thresholds — confirm a few key ones
    assert "coolant_temp" in profile.sensor_thresholds
    assert "rpm" in profile.sensor_thresholds
    assert profile.sensor_thresholds["coolant_temp"]["warning"] == [55, 115]
    assert profile.sensor_thresholds["coolant_temp"]["critical_high"] == 120
    assert len(profile.sensor_thresholds) == 16


def test_honda_vin_falls_back_to_generic_sedan() -> None:
    # 2HG is the Honda North America WMI; no Honda profile exists yet.
    profile = resolve_vehicle_model("2HGFC2F59MH000001")
    manifest = load_manifest()
    assert profile.id == manifest.get("default_asset")
    assert profile.vin == "2HGFC2F59MH000001"
    # Position 10 = M = 2021
    assert profile.decoded_year == 2021


def test_unknown_vin_falls_back_to_generic_sedan() -> None:
    profile = resolve_vehicle_model("XXXXXXXXXLXXXXXXX")
    manifest = load_manifest()
    assert profile.id == manifest.get("default_asset")
    # Position 10 = L = 2020
    assert profile.decoded_year == 2020


def test_to_client_payload_excludes_thresholds() -> None:
    profile = resolve_vehicle_model("GNDEV0000A0000001")
    payload = profile.to_client_payload()
    assert "sensor_thresholds" not in payload
    assert payload["vehicle_id"] == "generic_dev_vehicle"
    assert payload["make"] == "Generic"
    assert payload["year_range"] == [2020, 2030]
    assert payload["vin"] == "GNDEV0000A0000001"


def test_resolver_priority_prefers_dev_vehicle_over_fallback() -> None:
    # generic_dev_vehicle has priority 50; generic_sedan has 0.
    # Any VIN should resolve to generic_dev_vehicle before generic_sedan.
    profile = resolve_vehicle_model("JTDKN3DU5A0000001")
    assert profile.id == "generic_dev_vehicle"


def test_resolver_handles_short_vin_without_year() -> None:
    profile = resolve_vehicle_model("GEN123")
    # VIN too short to decode year, but fallback profile resolution should still work.
    assert profile.id == "generic_dev_vehicle"
    assert profile.decoded_year is None
