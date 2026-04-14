"""Unit tests for the custom ELM327 wrapper, exercised via the simulator."""
from __future__ import annotations

import math

import pytest

from backend.services.connector.elm327_client import (
    PID_DECODERS,
    SYSTEM_MAP,
    ELM327Client,
)
from backend.services.connector.elm327_simulator import (
    SIM_VIN,
    ELM327Simulator,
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
    assert sim.read_dtcs() == ["P0301", "P0303", "P0171"]


def test_read_pending_dtcs_returns_one_code(sim: ELM327Simulator) -> None:
    assert sim.read_pending_dtcs() == ["P0303"]


def test_read_dtcs_handles_no_data(
    sim: ELM327Simulator, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim, "_cmd", lambda c: "NO DATA")
    assert sim.read_dtcs() == []
    assert sim.read_pending_dtcs() == []


def test_decode_dtc_powertrain() -> None:
    assert ELM327Client._decode_dtc(0x03, 0x01) == "P0301"
    assert ELM327Client._decode_dtc(0x03, 0x03) == "P0303"
    assert ELM327Client._decode_dtc(0x01, 0x71) == "P0171"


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
