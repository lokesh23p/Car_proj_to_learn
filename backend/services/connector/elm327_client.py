"""Custom ELM327 wrapper using only pyserial (BSD-3).

Implements the minimum subset of OBD-II services AutoDiag needs in Phase 2:
Mode 01 (live PIDs), Mode 03 (stored DTCs), Mode 07 (pending DTCs), and
Mode 09 (VIN). All operations are synchronous; the higher-level async
``VehicleInterface`` adapter wraps these in a thread executor (CLAUDE.md
section 8, ``obd-diag`` skill).

License note: only ``pyserial`` (BSD-3) is imported. ``python-OBD`` is
GPL-3.0 and forbidden by the AutoDiag license policy.
"""
from __future__ import annotations

import logging
import time
from typing import Callable, Optional

log = logging.getLogger(__name__)


SYSTEM_MAP: dict[int, str] = {
    0x0: "P", 0x1: "P", 0x2: "P", 0x3: "P",
    0x4: "C", 0x5: "C", 0x6: "C", 0x7: "C",
    0x8: "B", 0x9: "B", 0xA: "B", 0xB: "B",
    0xC: "U", 0xD: "U", 0xE: "U", 0xF: "U",
}

PID_DECODERS: dict[str, Callable[[list[int]], float]] = {
    "04": lambda d: d[0] * 100 / 255,
    "05": lambda d: float(d[0] - 40),
    "0B": lambda d: float(d[0]),
    "0C": lambda d: ((d[0] * 256) + d[1]) / 4,
    "0D": lambda d: float(d[0]),
    "0F": lambda d: float(d[0] - 40),
    "10": lambda d: ((d[0] * 256) + d[1]) / 100,
    "11": lambda d: d[0] * 100 / 255,
    "2F": lambda d: d[0] * 100 / 255,
    "33": lambda d: float(d[0]),
    "42": lambda d: ((d[0] * 256) + d[1]) / 1000,
    "46": lambda d: float(d[0] - 40),
}

PROMPT = b">"
ATZ_SETTLE_SECONDS = 1.0


class ELM327Error(RuntimeError):
    """Raised when the ELM327 reports an error or returns no usable data."""


class ELM327Client:
    """Synchronous ELM327 wrapper over a pyserial port.

    The class is intentionally low-level. The public surface mirrors the
    handful of OBD-II services AutoDiag needs; the async
    ``VehicleInterface`` adapter is responsible for thread-pool offload,
    audit logging, and the CAN-write safety gates.
    """

    def __init__(self, port: str, baud: int = 38400, timeout: float = 5.0) -> None:
        """Open the serial port. Does not run the init handshake.

        Args:
            port: Serial device path. ``COM3`` on Windows, ``/dev/ttyUSB0``
                on Linux, ``/dev/cu.usbserial-*`` on macOS.
            baud: Baud rate. ELM327 ships at 38400; some clones ship at
                9600 and require an ``ATBRD`` switch the caller must
                handle separately.
            timeout: Per-read timeout in seconds. The ELM327 is slow on
                the first request after ``ATSP0`` because it negotiates
                the protocol — keep this above 2 s.
        """
        self.port = port
        self.baud = baud
        self.timeout = timeout
        self._serial: Optional["object"] = None
        self._open()

    def _open(self) -> None:
        """Open the underlying pyserial port. Imported lazily so the
        simulator subclass can be used without pyserial installed.
        """
        import serial  # type: ignore[import-not-found]

        self._serial = serial.Serial(
            port=self.port,
            baudrate=self.baud,
            timeout=self.timeout,
            write_timeout=self.timeout,
        )

    def _init_adapter(self) -> None:
        """Run the standard ELM327 init sequence.

        ``ATZ`` (reset) → ``ATE0`` (echo off) → ``ATL0`` (linefeeds off)
        → ``ATS0`` (spaces off) → ``ATH1`` (headers on) → ``ATSP0``
        (auto-detect protocol). Each command's reply is read but not
        validated — call ``_cmd("0100")`` afterwards to force protocol
        negotiation if needed.
        """
        self._cmd("ATZ")
        time.sleep(ATZ_SETTLE_SECONDS)
        for cmd in ("ATE0", "ATL0", "ATS0", "ATH1", "ATSP0"):
            self._cmd(cmd)

    def _cmd(self, cmd: str) -> str:
        """Send a single AT or OBD command and read until the prompt.

        Args:
            cmd: Command string without trailing CR.

        Returns:
            The reply with the trailing ``>`` prompt removed and any
            command echo stripped. Multi-line replies are joined with
            newlines.

        Raises:
            ELM327Error: if the serial port is not open or the adapter
                returns nothing before the timeout.
        """
        if self._serial is None:
            raise ELM327Error("serial port not open")
        payload = (cmd + "\r").encode("ascii")
        self._serial.reset_input_buffer()
        self._serial.write(payload)
        self._serial.flush()
        raw = self._serial.read_until(PROMPT)
        if not raw:
            raise ELM327Error(f"no reply to {cmd!r}")
        text = raw.decode("ascii", errors="replace").replace(">", "")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if lines and lines[0].upper() == cmd.upper():
            lines = lines[1:]
        return "\n".join(lines).strip()

    @staticmethod
    def _hex_bytes(reply: str) -> list[int]:
        """Concatenate every hex byte across all lines of an ELM327 reply.

        Tolerates both ``ATS0`` (no spaces, e.g. ``490201...``) and the
        spaced default. CAN headers (3-char ``7E8`` etc.) are silently
        dropped because they don't match the 2-char hex pair filter.
        """
        out: list[int] = []
        for line in reply.splitlines():
            tokens = line.split()
            if len(tokens) <= 1 and len(line.strip()) % 2 == 0:
                hex_str = line.strip()
                tokens = [hex_str[i : i + 2] for i in range(0, len(hex_str), 2)]
            for tok in tokens:
                if len(tok) == 2 and all(c in "0123456789ABCDEFabcdef" for c in tok):
                    out.append(int(tok, 16))
        return out

    @staticmethod
    def _decode_dtc(b1: int, b2: int) -> str:
        """Decode a 2-byte DTC pair into a P/C/B/U code string.

        First nibble of ``b1`` selects the system letter via SYSTEM_MAP;
        the low 2 bits of that nibble are the first digit (0-3), the low
        nibble of ``b1`` is the second digit, and the two nibbles of
        ``b2`` are digits three and four.
        """
        letter = SYSTEM_MAP[(b1 >> 4) & 0x0F]
        d1 = (b1 >> 4) & 0x03
        d2 = b1 & 0x0F
        d3 = (b2 >> 4) & 0x0F
        d4 = b2 & 0x0F
        return f"{letter}{d1}{d2:X}{d3:X}{d4:X}"

    def _parse_dtcs(self, reply: str, mode_response: int) -> list[str]:
        """Parse a Mode 03 / Mode 07 DTC response.

        Args:
            reply: Raw ELM327 reply string.
            mode_response: ``0x43`` for Mode 03, ``0x47`` for Mode 07.

        Returns:
            Decoded DTC code list. Empty list when the ECU returned
            ``NO DATA`` or no DTCs were present.
        """
        if "NO DATA" in reply.upper():
            return []
        data = self._hex_bytes(reply)
        try:
            idx = data.index(mode_response)
        except ValueError:
            return []
        cursor = idx + 1
        codes: list[str] = []
        while cursor + 2 <= len(data):
            b1, b2 = data[cursor], data[cursor + 1]
            cursor += 2
            if b1 == 0 and b2 == 0:
                continue
            codes.append(self._decode_dtc(b1, b2))
        return codes

    def read_vin(self) -> str:
        """Read the 17-character VIN via Mode 09 PID 02.

        Returns:
            The VIN string. Empty string if the ECU returned no data or
            the response could not be parsed.
        """
        reply = self._cmd("0902")
        if "NO DATA" in reply.upper():
            return ""
        data = self._hex_bytes(reply)
        payload: list[int] = []
        for i in range(len(data) - 1):
            if data[i] == 0x49 and data[i + 1] == 0x02:
                payload = data[i + 2 :]
                break
        if not payload:
            return ""
        if payload[0] <= 0x05:
            payload = payload[1:]
        ascii_bytes = bytes(b for b in payload if 0x20 <= b <= 0x7E)
        if len(ascii_bytes) < 17:
            return ""
        return ascii_bytes[-17:].decode("ascii")

    def read_dtcs(self) -> list[str]:
        """Read stored (confirmed) DTCs via Mode 03."""
        return self._parse_dtcs(self._cmd("03"), 0x43)

    def read_pending_dtcs(self) -> list[str]:
        """Read pending DTCs via Mode 07."""
        return self._parse_dtcs(self._cmd("07"), 0x47)

    def read_pid(self, pid: str) -> float:
        """Read a single Mode 01 live parameter and decode it.

        Args:
            pid: Two-character hex PID, e.g. ``"0C"`` for engine RPM.

        Returns:
            Decoded value in the PID's natural unit. ``float('nan')`` when
            the ECU returns ``NO DATA`` or the PID has no decoder.
        """
        pid_u = pid.upper().zfill(2)
        reply = self._cmd(f"01{pid_u}")
        if "NO DATA" in reply.upper():
            return float("nan")
        data = self._hex_bytes(reply)
        marker_b = int(pid_u, 16)
        payload: list[int] = []
        for i in range(len(data) - 1):
            if data[i] == 0x41 and data[i + 1] == marker_b:
                payload = data[i + 2 :]
                break
        decoder = PID_DECODERS.get(pid_u)
        if decoder is None or not payload:
            return float("nan")
        try:
            return float(decoder(payload))
        except (IndexError, ValueError):
            return float("nan")

    def disconnect(self) -> None:
        """Close the serial port. Idempotent — safe to call twice."""
        if self._serial is None:
            return
        try:
            if getattr(self._serial, "is_open", False):
                self._serial.close()
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("error closing serial port %s: %s", self.port, exc)
        finally:
            self._serial = None
