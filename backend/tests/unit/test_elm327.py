"""Unit tests for the custom ELM327 wrapper, exercised via the simulator."""
from __future__ import annotations

import math
import json

import pytest

from backend.services.connector.elm327_client import (
    PID_DECODERS,
    SYSTEM_MAP,
    ELM327Client,
)
from backend.services.connector.elm327_simulator import (
    SIM_VIN,
    ELM327Simulator,
    _load_dtc_catalog,
)


@pytest.fixture
def sim() -> ELM327Simulator:
    s = ELM327Simulator()
    s._init_adapter()
    return s


# ---------------------------------------------------------------- init


def test_init_adapter_sends_full_sequence() -> None:
    s = ELM327Simulator()
    s._init_adapter()
    assert s.command_log == ["ATZ", "ATE0", "ATL0", "ATS0", "ATH1", "ATSP0"]
    assert s._initialized is True


def test_constructor_does_not_open_serial_in_simulator() -> None:
    # Should not raise even though pyserial is never touched.
    s = ELM327Simulator(port="SIM", baud=38400)
    assert s.port == "SIM"
    assert s.baud == 38400
    assert s._serial is None


# ---------------------------------------------------------------- VIN


def test_read_vin_returns_full_17_chars(sim: ELM327Simulator) -> None:
    vin = sim.read_vin()
    assert vin == SIM_VIN
    assert len(vin) == 17


def test_read_vin_logs_mode_09_command(sim: ELM327Simulator) -> None:
    sim.command_log.clear()
    sim.read_vin()
    assert "0902" in sim.command_log


# ---------------------------------------------------------------- DTCs


def test_read_dtcs_returns_three_powertrain_codes(sim: ELM327Simulator) -> None:
    assert sim.read_dtcs() == ["P0101", "P0230", "P0520"]


def test_read_pending_dtcs_returns_one_code(sim: ELM327Simulator) -> None:
    assert sim.read_pending_dtcs() == ["P0230"]


def test_replace_active_dtcs_updates_mode03_mode07_output(sim: ELM327Simulator) -> None:
    sim.replace_active_dtcs(["P0171", "P0300"], ["P0301"])
    assert sim.read_dtcs() == ["P0171", "P0300"]
    assert sim.read_pending_dtcs() == ["P0301"]


def test_replace_active_dtcs_rejects_unknown_code(sim: ELM327Simulator) -> None:
    with pytest.raises(ValueError, match="not present in simulator catalog"):
        sim.replace_active_dtcs(["P0401"], [])


def test_toggle_dtc_supports_on_off_for_each_status(sim: ELM327Simulator) -> None:
    sim.replace_active_dtcs([], [])
    sim.toggle_dtc("P0171", "stored", True)
    sim.toggle_dtc("P0300", "pending", True)
    assert sim.read_dtcs() == ["P0171"]
    assert sim.read_pending_dtcs() == ["P0300"]

    sim.toggle_dtc("P0171", "stored", False)
    sim.toggle_dtc("P0300", "pending", False)
    assert sim.read_dtcs() == []
    assert sim.read_pending_dtcs() == []


def test_catalog_with_active_flags_contains_default_codes(sim: ELM327Simulator) -> None:
    catalog = sim.get_dtc_catalog_with_active()
    p0101 = next((row for row in catalog if row["code"] == "P0101"), None)
    p0230 = next((row for row in catalog if row["code"] == "P0230"), None)
    assert p0101 is not None
    assert p0230 is not None
    assert p0101["active_statuses"] == ["stored"]
    assert p0230["active_statuses"] == ["stored", "pending"]


def test_catalog_exposes_presets_and_default_active_preset(sim: ELM327Simulator) -> None:
    presets = sim.get_dtc_presets()
    default = next((row for row in presets if row["id"] == "default_confidence"), None)

    assert default is not None
    assert default["label"] == "Default Confidence"
    assert default["selection"] == [
        {"code": "P0101", "statuses": ["stored"]},
        {"code": "P0230", "statuses": ["stored", "pending"]},
        {"code": "P0520", "statuses": ["stored"]},
    ]
    assert sim.get_active_preset_id() == "default_confidence"


def test_active_preset_id_tracks_preset_selection(sim: ELM327Simulator) -> None:
    sim.replace_active_dtcs(["P0300"], ["P0301", "P0171"])
    assert sim.get_active_preset_id() == "misfire_lean"

    sim.replace_active_dtcs(["P0171"], ["P0300"])
    assert sim.get_active_preset_id() is None


def test_catalog_loader_rejects_preset_unknown_code(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = json.dumps(
        {
            "version": 1,
            "dtcs": [
                {
                    "code": "P0101",
                    "description": "Mass Air Flow Sensor Range/Performance",
                    "severity": "medium",
                    "default_status": "stored",
                    "tags": [],
                }
            ],
            "presets": [
                {
                    "id": "bad",
                    "label": "Bad",
                    "description": "Bad preset",
                    "confidence_hint": "Invalid",
                    "selection": [{"code": "P0123", "statuses": ["stored"]}],
                }
            ],
        }
    )
    monkeypatch.setattr(
        "pathlib.Path.read_text",
        lambda self, encoding=None: payload,
    )

    with pytest.raises(ValueError, match="unknown DTC"):
        _load_dtc_catalog()


def test_catalog_loader_rejects_preset_invalid_status(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = json.dumps(
        {
            "version": 1,
            "dtcs": [
                {
                    "code": "P0101",
                    "description": "Mass Air Flow Sensor Range/Performance",
                    "severity": "medium",
                    "default_status": "stored",
                    "tags": [],
                }
            ],
            "presets": [
                {
                    "id": "bad",
                    "label": "Bad",
                    "description": "Bad preset",
                    "confidence_hint": "Invalid",
                    "selection": [{"code": "P0101", "statuses": ["permanent"]}],
                }
            ],
        }
    )
    monkeypatch.setattr(
        "pathlib.Path.read_text",
        lambda self, encoding=None: payload,
    )

    with pytest.raises(ValueError, match="invalid status"):
        _load_dtc_catalog()


def test_read_dtcs_handles_no_data(
    sim: ELM327Simulator, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim, "_cmd", lambda c: "NO DATA")
    assert sim.read_dtcs() == []
    assert sim.read_pending_dtcs() == []


def test_decode_dtc_powertrain() -> None:
    assert ELM327Client._decode_dtc(0x01, 0x01) == "P0101"
    assert ELM327Client._decode_dtc(0x02, 0x30) == "P0230"
    assert ELM327Client._decode_dtc(0x05, 0x20) == "P0520"


def test_decode_dtc_chassis() -> None:
    # C1234: high nibble = 0101 (C + first digit 1), low nibble = 2
    assert ELM327Client._decode_dtc(0x52, 0x34) == "C1234"


def test_decode_dtc_body() -> None:
    # B2345: high nibble = 1010 (B + first digit 2), low nibble = 3
    assert ELM327Client._decode_dtc(0xA3, 0x45) == "B2345"


def test_decode_dtc_network() -> None:
    # U0100: high nibble = 1100 (U + first digit 0), low nibble = 1
    assert ELM327Client._decode_dtc(0xC1, 0x00) == "U0100"


def test_system_map_covers_all_nibbles() -> None:
    assert set(SYSTEM_MAP.keys()) == set(range(16))
    assert {SYSTEM_MAP[i] for i in range(0, 4)} == {"P"}
    assert {SYSTEM_MAP[i] for i in range(4, 8)} == {"C"}
    assert {SYSTEM_MAP[i] for i in range(8, 12)} == {"B"}
    assert {SYSTEM_MAP[i] for i in range(12, 16)} == {"U"}


# ---------------------------------------------------------------- PIDs


def test_read_pid_rpm(sim: ELM327Simulator) -> None:
    assert sim.read_pid("0C") == pytest.approx(750.0)


def test_read_pid_coolant_temp(sim: ELM327Simulator) -> None:
    assert sim.read_pid("05") == pytest.approx(92.0)


def test_read_pid_intake_air_temp(sim: ELM327Simulator) -> None:
    assert sim.read_pid("0F") == pytest.approx(35.0)


def test_read_pid_throttle(sim: ELM327Simulator) -> None:
    assert sim.read_pid("11") == pytest.approx(15.3, abs=0.05)


def test_read_pid_unknown_returns_nan(sim: ELM327Simulator) -> None:
    assert math.isnan(sim.read_pid("99"))


def test_read_pid_no_data_returns_nan(
    sim: ELM327Simulator, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim, "_cmd", lambda c: "NO DATA")
    assert math.isnan(sim.read_pid("0C"))


def test_pid_decoder_table_has_required_pids() -> None:
    for pid in ("04", "05", "0C", "0F", "11"):
        assert pid in PID_DECODERS


# ---------------------------------------------------------------- helpers


def test_hex_bytes_handles_spaced_response() -> None:
    out = ELM327Client._hex_bytes("43 03 01 03 03")
    assert out == [0x43, 0x03, 0x01, 0x03, 0x03]


def test_hex_bytes_handles_unspaced_response() -> None:
    out = ELM327Client._hex_bytes("4303010303")
    assert out == [0x43, 0x03, 0x01, 0x03, 0x03]


def test_hex_bytes_drops_can_header_tokens() -> None:
    # 7E8 is a 3-char token and must not be parsed as a byte.
    out = ELM327Client._hex_bytes("7E8 06 43 03 01")
    assert 0x43 in out
    assert 0x06 in out
    # 7E8 itself never enters the byte stream.
    assert all(b < 0x100 for b in out)


# ---------------------------------------------------------------- disconnect


def test_disconnect_is_idempotent(sim: ELM327Simulator) -> None:
    sim.disconnect()
    sim.disconnect()
    assert sim._serial is None
