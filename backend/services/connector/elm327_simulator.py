"""In-memory ELM327 simulator for unit tests and offline development.

Returns deterministic canned responses for a 2020 Toyota Corolla with
three stored DTCs and a small set of live PIDs. No serial port and no
hardware required. The simulator subclasses ``ELM327Client`` so that the
parser code paths in ``read_vin`` / ``read_dtcs`` / ``read_pid`` are
exercised end-to-end during tests.
"""
from __future__ import annotations

import logging

from .elm327_client import ELM327Client

log = logging.getLogger(__name__)


SIM_VIN: str = "JTDKN3DU5A0000001"

# Mode 01 PID → raw response data bytes. Decoded values:
#   0C → ((0x0B*256)+0xB8)/4 = 750.0 rpm
#   05 → 0x84 - 40           = 92 °C coolant temp
#   0F → 0x4B - 40           = 35 °C intake air temp
#   11 → 0x27 * 100 / 255    ≈ 15.29 % throttle position
SIM_PIDS: dict[str, list[int]] = {
    "0C": [0x0B, 0xB8],
    "05": [0x84],
    "0F": [0x4B],
    "11": [0x27],
}

# Mode 03 stored: P0301, P0303, P0171
#   P0301 → 0x03 0x01
#   P0303 → 0x03 0x03
#   P0171 → 0x01 0x71
SIM_DTCS_STORED: str = "43 03 01 03 03 01 71"

# Mode 07 pending: P0303 only
SIM_DTCS_PENDING: str = "47 03 03"

# Adapter status replies
SIM_VOLTAGE: str = "12.4V"
SIM_PROTOCOL: str = "ISO 15765-4 (CAN 11/500)"

# Freeze-frame DTC (Mode 02 PID 02). The first stored DTC, P0301.
SIM_FREEZE_DTC: tuple[int, int] = (0x03, 0x01)


def _vin_response() -> str:
    """Build the Mode 09 PID 02 reply for ``SIM_VIN``.

    Format: ``49 02 <count> <17 ASCII bytes>``. The count byte is 0x01
    (single message) which the parser strips before ASCII-decoding.
    """
    payload = " ".join(f"{ord(c):02X}" for c in SIM_VIN)
    return f"49 02 01 {payload}"


class ELM327Simulator(ELM327Client):
    """ELM327Client that bypasses serial I/O and serves canned replies.

    All public methods (``read_vin``, ``read_dtcs``, ``read_pending_dtcs``,
    ``read_pid``, ``disconnect``) are inherited unchanged — only ``_open``
    and ``_cmd`` are overridden, so the inherited parsers run for real.
    """

    def __init__(self, port: str = "SIM", baud: int = 38400) -> None:
        self.port = port
        self.baud = baud
        self.timeout = 0.0
        self._serial = None
        self.command_log: list[str] = []
        self._initialized = False

    def _open(self) -> None:  # pragma: no cover - intentionally a no-op
        pass

    def _init_adapter(self) -> None:
        for cmd in ("ATZ", "ATE0", "ATL0", "ATS0", "ATH1", "ATSP0"):
            self._cmd(cmd)
        self._initialized = True

    def _cmd(self, cmd: str) -> str:
        self.command_log.append(cmd)
        cmd_u = cmd.strip().upper()
        if cmd_u == "ATZ":
            return "ELM327 v1.5"
        if cmd_u == "ATRV":
            return SIM_VOLTAGE
        if cmd_u == "ATDP":
            return SIM_PROTOCOL
        if cmd_u.startswith("AT"):
            return "OK"
        if cmd_u == "03":
            return SIM_DTCS_STORED
        if cmd_u == "07":
            return SIM_DTCS_PENDING
        if cmd_u == "0902":
            return _vin_response()
        if cmd_u.startswith("01") and len(cmd_u) == 4:
            pid = cmd_u[2:]
            if pid in SIM_PIDS:
                data_hex = " ".join(f"{b:02X}" for b in SIM_PIDS[pid])
                return f"41 {pid} {data_hex}"
            return "NO DATA"
        # Mode 02 freeze frame: 02 <PID> <FRAME>
        if cmd_u.startswith("02") and len(cmd_u) == 6:
            pid = cmd_u[2:4]
            frame = cmd_u[4:6]
            if pid == "02":
                b1, b2 = SIM_FREEZE_DTC
                return f"42 02 {frame} {b1:02X} {b2:02X}"
            if pid in SIM_PIDS:
                data_hex = " ".join(f"{b:02X}" for b in SIM_PIDS[pid])
                return f"42 {pid} {frame} {data_hex}"
            return "NO DATA"
        return "NO DATA"

    def disconnect(self) -> None:
        self._serial = None
