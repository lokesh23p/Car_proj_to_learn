"""Minimal PDF builder for unit tests — zero external dependencies.

Produces a structurally valid PDF 1.4 file with plain-text page content
that ``pypdf`` and ``pdfplumber`` can parse.  Only stdlib is used so this
works in any CI environment without extra packages.

Usage::

    from backend.tests.fixtures.create_test_pdf import build_test_pdf_bytes, write_test_pdf

    # In-memory bytes (for mocking file I/O in tests)
    pdf_bytes = build_test_pdf_bytes(["Page 1 text", "Page 2 text"])

    # Written to disk
    path = write_test_pdf(tmp_path / "manual.pdf", ["Page one", "Page two"])
"""
from __future__ import annotations

from pathlib import Path


def build_test_pdf_bytes(pages: list[str]) -> bytes:
    """Build a minimal valid PDF 1.4 with one text page per entry.

    Args:
        pages: Plain-text content for each page.  Newlines are supported.
               Parentheses and backslashes are escaped automatically.

    Returns:
        Raw PDF file bytes.
    """
    n = len(pages)
    if n == 0:
        raise ValueError("pages must be non-empty")

    # Object ID layout (1-indexed):
    #   1          — Catalog
    #   2          — Pages
    #   3..3+n-1   — Page objects
    #   3+n..3+2n-1 — Content streams
    #   3+2n       — Font (Helvetica Type1)
    catalog_id = 1
    pages_id = 2
    first_page_id = 3
    first_content_id = 3 + n
    font_id = 3 + 2 * n
    total_objects = font_id

    def _escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    def _build_content(text: str) -> bytes:
        lines = text.split("\n")
        ops = ["BT", "/F1 11 Tf", "50 740 Td"]
        for line in lines:
            ops.append(f"({_escape(line)}) Tj")
            ops.append("0 -15 Td")
        ops.append("ET\n")
        return "\n".join(ops).encode("latin-1")

    content_streams = [_build_content(p) for p in pages]

    # ── assemble raw object bodies ─────────────────────────────────────────
    obj_body: dict[int, bytes] = {}

    obj_body[catalog_id] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()

    kids = " ".join(f"{first_page_id + i} 0 R" for i in range(n))
    obj_body[pages_id] = f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode()

    for i in range(n):
        pid = first_page_id + i
        cid = first_content_id + i
        obj_body[pid] = (
            f"<< /Type /Page /Parent {pages_id} 0 R"
            f" /MediaBox [0 0 612 792]"
            f" /Contents {cid} 0 R"
            f" /Resources << /Font << /F1 {font_id} 0 R >> >> >>"
        ).encode()

    for i, stream in enumerate(content_streams):
        cid = first_content_id + i
        obj_body[cid] = (
            f"<< /Length {len(stream)} >>".encode()
            + b"\nstream\n"
            + stream
            + b"endstream"
        )

    obj_body[font_id] = (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica"
        b" /Encoding /WinAnsiEncoding >>"
    )

    # ── write byte stream, tracking xref offsets ───────────────────────────
    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}

    for oid in range(1, total_objects + 1):
        offsets[oid] = len(out)
        out.extend(f"{oid} 0 obj\n".encode())
        out.extend(obj_body[oid])
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(b"xref\n")
    out.extend(f"0 {total_objects + 1}\n".encode())
    out.extend(b"0000000000 65535 f\r\n")
    for oid in range(1, total_objects + 1):
        out.extend(f"{offsets[oid]:010d} 00000 n\r\n".encode())

    out.extend(b"trailer\n")
    out.extend(f"<< /Size {total_objects + 1} /Root {catalog_id} 0 R >>\n".encode())
    out.extend(f"startxref\n{xref_pos}\n%%EOF\n".encode())

    return bytes(out)


def write_test_pdf(dest: Path, pages: list[str]) -> Path:
    """Write a test PDF to *dest* and return the path.

    Args:
        dest: Target file path (parent must exist).
        pages: Page content strings.

    Returns:
        The resolved path of the written file.
    """
    dest = Path(dest)
    dest.write_bytes(build_test_pdf_bytes(pages))
    return dest


# ── pre-baked 3-page fixture ──────────────────────────────────────────────────

_PAGE_1 = """\
Toyota Corolla 2020 Service Manual
ENGINE OVERVIEW
This section covers engine specifications and maintenance procedures
for the 1.8L 2ZR-FE four-cylinder engine used in the 2020 Corolla.

VIN prefix: JTDBU4EE
Engine code: 2ZR-FE
Displacement: 1798 cc
""".strip()

_PAGE_2 = """\
1.2 Torque Specifications
Component Torque (Nm) Notes
Cylinder Head Bolts 103 Tighten in sequence
Spark Plug 25 Use calibrated torque wrench
Oil Drain Plug 40 Replace copper washer
Wheel Lug Nuts 103 Star pattern
Camshaft Bearing Cap 14 Oil threads before torquing

1.3 Fluid Specifications
Engine Oil: 0W-20 synthetic
Oil capacity: 4.2 litres (with filter)
Coolant type: Toyota Super Long Life Coolant
Coolant capacity: 6.6 litres
""".strip()

_PAGE_3 = """\
2.1 IGNITION SYSTEM

2.1.1 Spark Plugs
Part number: 90919-01253
Gap: 1.0-1.1 mm
Replacement interval: 60000 km

2.1.2 Ignition Coils
Part number: 90919-02250
Each cylinder has a dedicated coil-on-plug unit.
Resistance: Primary 0.4-0.5 ohm, Secondary 10.7-16.0 kohm

2.1.3 Related DTCs
P0300 Random/Multiple Cylinder Misfire Detected
P0301 Cylinder 1 Misfire Detected
P0302 Cylinder 2 Misfire Detected
P0303 Cylinder 3 Misfire Detected
P0304 Cylinder 4 Misfire Detected
""".strip()

FIXTURE_PAGES = [_PAGE_1, _PAGE_2, _PAGE_3]


def write_fixture_pdf(dest: Path) -> Path:
    """Write the standard 3-page Toyota Corolla test fixture to *dest*."""
    return write_test_pdf(dest, FIXTURE_PAGES)
