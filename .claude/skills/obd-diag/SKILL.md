---
name: obd-diag
description: >
  OBD-II and UDS protocol patterns for the AutoDiag connector layer. Load this
  skill when working on backend/services/connector/, backend/mcp_servers/obd_server.py,
  ELM327 wrappers, DTC parsing, PID reading, VIN decoding, or any code that
  touches the CAN bus. Includes the CAN safety rules — READ-ONLY by default,
  Mode 04 (clear DTCs) requires explicit confirmation + audit.
---

# obd-diag — OBD-II / UDS / CAN Patterns

## When to use this skill

- Anything under `backend/services/connector/`
- `backend/mcp_servers/obd_server.py` (read_dtcs, read_sensor, read_vin)
- `backend/core/interfaces/vehicle_interface.py`
- ELM327 / CANable adapter code
- Anywhere a `python-can` import appears (must remain dynamic)

## CAN safety rules — non-negotiable

> CLAUDE.md §8. These are the rules. Code that violates them is a BLOCKER.

| Operation                          | Default | Allowed when                                           |
|------------------------------------|---------|--------------------------------------------------------|
| Mode 03 — read stored DTCs         | ✅       | Always                                                 |
| Mode 07 — read pending DTCs        | ✅       | Always                                                 |
| Mode 09 — read VIN / calibration   | ✅       | Always                                                 |
| Mode 01 — read live PIDs           | ✅       | Always                                                 |
| Mode 04 — clear DTCs               | ❌       | Technician explicit confirmation + audit log           |
| UDS WriteDataByIdentifier (0x2E)   | ❌       | Safety override flag enabled by technician + audit log |
| UDS RoutineControl (0x31)          | ❌       | Same as above                                          |
| UDS SecurityAccess (0x27)          | ❌       | Never auto-invoked. Manual key flow only.              |

Every CAN frame **must** be logged: timestamp, source ECU, arbitration ID,
direction, requested by (agent / user). No exceptions.

`python-can` is **LGPL-3.0**. It can be used only via dynamic import in an
isolated subprocess. Never put `import can` at module top level. Never declare
it in `pyproject.toml`.

```python
# correct
def _load_can():
    import importlib
    return importlib.import_module("can")

# wrong — license contamination
import can
```

## ELM327 essentials

The ELM327 talks ASCII over a serial line (USB-CDC or BT-SPP). It accepts
**AT commands** for adapter control and **OBD requests** as hex bytes.

| AT command   | Meaning                                  |
|--------------|------------------------------------------|
| `ATZ`        | Reset                                    |
| `ATE0`       | Echo off (do this first, always)         |
| `ATL0`       | Linefeeds off                            |
| `ATS0`       | Spaces off                               |
| `ATH1`       | Headers on (needed for multi-ECU parse)  |
| `ATSP0`      | Auto-detect protocol                     |
| `ATDPN`      | Describe protocol number                 |
| `ATRV`       | Battery voltage                          |
| `ATST 32`    | Set timeout to 0x32 × 4 ms = 200 ms      |
| `ATCAF1`     | CAN auto-formatting on (default)         |

### Standard init sequence

```
ATZ   → wait 1s
ATE0
ATL0
ATS0
ATH1
ATSP0
0100  → triggers protocol negotiation, returns supported PIDs
```

Every reply ends with `\r>` (the prompt). Read until `>` and strip.

## Mode 01 — Live PIDs

Request format: `01 <PID>` as ASCII hex.
Response: `41 <PID> <data...>` (the request mode + 0x40).

| PID  | Name                  | Formula                          | Unit  |
|------|-----------------------|----------------------------------|-------|
| 0x04 | Engine load           | `A * 100 / 255`                  | %     |
| 0x05 | Coolant temp          | `A - 40`                         | °C    |
| 0x0B | Intake MAP            | `A`                              | kPa   |
| 0x0C | Engine RPM            | `((A * 256) + B) / 4`            | rpm   |
| 0x0D | Vehicle speed         | `A`                              | km/h  |
| 0x0F | Intake air temp       | `A - 40`                         | °C    |
| 0x10 | MAF rate              | `((A * 256) + B) / 100`          | g/s   |
| 0x11 | Throttle position     | `A * 100 / 255`                  | %     |
| 0x2F | Fuel level            | `A * 100 / 255`                  | %     |
| 0x33 | Barometric pressure   | `A`                              | kPa   |
| 0x42 | Control module voltage| `((A * 256) + B) / 1000`         | V     |
| 0x46 | Ambient air temp      | `A - 40`                         | °C    |

A, B, C, D are successive data bytes from the response.

```python
def parse_rpm(data: bytes) -> float:
    a, b = data[0], data[1]
    return ((a * 256) + b) / 4
```

## Mode 03 / 07 — DTCs

- Mode `03` = stored (confirmed) DTCs — what triggered the MIL.
- Mode `07` = pending DTCs — failed once, not yet confirmed.
- Mode `0A` = permanent DTCs — survive a battery disconnect.

DTC encoding: 2 bytes per DTC.

```
byte1 high nibble → letter
  00 = P (powertrain)   01 = C (chassis)
  10 = B (body)         11 = U (network)

byte1 next 2 bits → first digit (0..3)
byte1 low nibble  → second digit (0..F)
byte2 high nibble → third digit
byte2 low nibble  → fourth digit
```

```python
LETTERS = "PCBU"

def parse_dtc(b1: int, b2: int) -> str:
    letter = LETTERS[(b1 >> 6) & 0b11]
    d1 = (b1 >> 4) & 0b11
    d2 = b1 & 0x0F
    d3 = (b2 >> 4) & 0x0F
    d4 = b2 & 0x0F
    return f"{letter}{d1}{d2:X}{d3:X}{d4:X}"

# 01 43  →  P0143  (O2 sensor low voltage, bank 1 sensor 3)
```

## Mode 09 — VIN

Request `09 02`. The ECU returns up to 5 frames; concatenate the data bytes,
drop the first byte (message count), and ASCII-decode the remaining 17.

```python
def parse_vin(frames: list[bytes]) -> str:
    payload = b"".join(f[1:] for f in frames)  # strip count
    return payload[-17:].decode("ascii")
```

VIN structure (ISO 3779):

```
positions 1-3   WMI (world manufacturer)
positions 4-9   VDS (vehicle descriptor)
position 10     model year (A=1980 ... 9=2009, A=2010, B=2011, ... Y=2030)
position 11     plant code
positions 12-17 serial
```

Use the WMI to look up the make in `vehicle_profiles/`, then load the
matching `vehicle_profile.yaml` for thresholds and PID definitions.

## UDS / ISO-14229 (via udsoncan)

Use UDS only over CAN — never over ISO-9141 / KWP2000. Service IDs:

| SID    | Name                              | Risk |
|--------|-----------------------------------|------|
| `0x10` | DiagnosticSessionControl          | low  |
| `0x11` | ECUReset                          | HIGH |
| `0x14` | ClearDiagnosticInformation        | HIGH |
| `0x19` | ReadDTCInformation                | low  |
| `0x22` | ReadDataByIdentifier              | low  |
| `0x23` | ReadMemoryByAddress               | med  |
| `0x27` | SecurityAccess                    | HIGH |
| `0x2E` | WriteDataByIdentifier             | HIGH |
| `0x2F` | InputOutputControlByIdentifier    | HIGH |
| `0x31` | RoutineControl                    | HIGH |
| `0x34` | RequestDownload                   | HIGH |
| `0x36` | TransferData                      | HIGH |
| `0x3E` | TesterPresent                     | low  |

`HIGH` services require the safety override flag + audit log. The
`vehicle_interface.write_*` methods must be guarded:

```python
def write_data_by_id(self, did: int, value: bytes) -> None:
    if not self.safety_override_enabled:
        raise CANSafetyViolation(
            f"WriteDataByIdentifier(0x{did:04X}) blocked: safety override off"
        )
    self.audit.log(action="UDS_2E", did=did, value=value, requested_by=...)
    ...
```

## DBC decoding (cantools)

For raw CAN frames (CANable, not OBD), use a DBC file per vehicle:

```python
import cantools
db = cantools.database.load_file("vehicle_profiles/toyota_corolla_2020.dbc")
msg = db.get_message_by_name("ENGINE_RPM")
decoded = msg.decode(data=frame_bytes)   # → {"rpm": 1453.0}
```

DBC files live next to `vehicle_profile.yaml`. Never hardcode signal offsets
in Python — always go through cantools.

## Async I/O pattern

The connector is I/O-bound and shares the FastAPI event loop. Wrap pyserial
in a thread executor:

```python
async def read_line(self) -> bytes:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, self._serial.read_until, b">")
```

Never call blocking pyserial from the main coroutine.

## Don't

- Don't use bare `import can` — always dynamic.
- Don't write to the CAN bus without an audit log entry.
- Don't auto-clear DTCs even if "the user clearly meant it" — confirmation gate.
- Don't trust the ECU response length — ELM327 may return `NO DATA`,
  `BUS INIT: ERROR`, `STOPPED`, `?`. Handle every short reply.
- Don't hardcode PID formulas — load from `vehicle_profile.yaml`.
- Don't keep the serial port open between requests in production — it
  conflicts with other tools and starves on Windows COM ports.

## References

- DTC code tables and severity: `references/dtc_codes.md` (planned)
- PID formulas: `references/pid_formulas.md` (planned)
- CLAUDE.md §8 — full safety rules
