"""Abstract base class for OBD-II / CAN vehicle adapters.

Concrete implementations include the ELM327 serial adapter, a CANable
SocketCAN adapter (dynamically imported, LGPL-isolated), and the in-memory
simulator used in tests.

CAN safety rules from CLAUDE.md §8 are enforced at the implementation
layer — see ``obd-diag`` skill for the full table. Read paths are open;
write paths require an explicit safety override and an audit entry.
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class VehicleInterface(ABC):
    """Contract every AutoDiag vehicle adapter must honor.

    All methods are async because OBD-II I/O is slow (tens to hundreds of
    milliseconds per request) and shares the FastAPI event loop. Blocking
    calls must be wrapped in a thread executor.
    """

    @abstractmethod
    async def connect(self, port: str) -> bool:
        """Open the adapter on ``port`` and run the init handshake.

        Args:
            port: Serial port (``COM3`` on Windows, ``/dev/ttyUSB0`` on
                Linux) or CAN channel identifier.

        Returns:
            ``True`` if the adapter responded and protocol negotiation
            succeeded, ``False`` otherwise. Implementations should not
            raise on a failed connect — log and return ``False``.
        """
        raise NotImplementedError

    @abstractmethod
    async def read_vin(self) -> str:
        """Read the 17-character Vehicle Identification Number via Mode 09.

        Returns:
            The VIN string. Empty string if the ECU did not respond.
        """
        raise NotImplementedError

    @abstractmethod
    async def read_dtcs(self) -> list[dict]:
        """Read stored diagnostic trouble codes via Mode 03.

        Returns:
            List of DTC dicts shaped like
            ``{"code": "P0301", "description": "...", "severity": "warning", "pending": False}``.
        """
        raise NotImplementedError

    @abstractmethod
    async def read_pid(self, pid: str) -> float:
        """Read a single live parameter via Mode 01.

        Args:
            pid: Two-character hex PID, e.g. ``"0C"`` for engine RPM. The
                formula used to decode the response comes from the active
                ``vehicle_profile.yaml``.

        Returns:
            Decoded numeric value in the PID's natural unit. ``float('nan')``
            if the ECU returned ``NO DATA``.
        """
        raise NotImplementedError

    @abstractmethod
    async def disconnect(self) -> None:
        """Close the adapter cleanly. Idempotent."""
        raise NotImplementedError
