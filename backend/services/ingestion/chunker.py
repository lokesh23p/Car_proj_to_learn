"""Header-aware recursive text splitter for PDF manual ingestion.

Produces two tiers of chunks:
- Parent chunks (1024 tokens, 128-token overlap) – stored for broad context retrieval
- Child chunks  (512 tokens,  64-token overlap) – indexed in Qdrant for dense search

Each chunk carries: text, page_number, section_path, parent_chunk_id, token_count.
Section detection handles:
- Markdown-style headers (# Introduction)
- Numbered headings (1.2 Ignition System)
- ALL CAPS headings (ENGINE SPECIFICATIONS)
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Optional

import tiktoken


# ── section heading patterns ──────────────────────────────────────────────────
_MARKDOWN_HEADER = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)
_NUMBERED_SECTION = re.compile(
    r"^(\d{1,2}(?:\.\d{1,2}){0,3})\s+([A-Z][^\n]{3,60})$",
    re.MULTILINE,
)
_ALLCAPS_HEADING = re.compile(r"^([A-Z][A-Z\s\-/]{4,60})$", re.MULTILINE)


@dataclass
class TextChunk:
    """A single text chunk produced by the splitter."""

    chunk_id: str
    text: str
    page_number: int           # 1-indexed
    section_path: list[str]    # breadcrumb, e.g. ["Engine", "1.2 Ignition System"]
    parent_chunk_id: Optional[str]   # None for parent chunks
    token_count: int
    chunk_type: str            # "parent" | "child"


class HeaderAwareChunker:
    """Split extracted PDF pages into hierarchical parent/child TextChunks.

    Args:
        parent_size: Maximum tokens per parent chunk (default 1024).
        child_size: Maximum tokens per child chunk (default 512).
        parent_overlap: Overlap tokens between consecutive parent chunks (default 128).
        child_overlap: Overlap tokens between consecutive child chunks (default 64).
        encoding_name: tiktoken encoding used for token counting (default cl100k_base).
    """

    def __init__(
        self,
        parent_size: int = 1024,
        child_size: int = 512,
        parent_overlap: int = 128,
        child_overlap: int = 64,
        encoding_name: str = "cl100k_base",
    ) -> None:
        self._enc = tiktoken.get_encoding(encoding_name)
        self.parent_size = parent_size
        self.child_size = child_size
        self.parent_overlap = parent_overlap
        self.child_overlap = child_overlap

    # ── public API ────────────────────────────────────────────────────────────

    def chunk_pages(self, pages: list[dict]) -> list[TextChunk]:
        """Split a list of page dicts into hierarchical TextChunks.

        Args:
            pages: List of dicts with keys ``text`` (str) and
                   ``page_number`` (int).

        Returns:
            Flat list alternating parent then its children, in document order.
        """
        segments = self._build_segments(pages)
        parents = self._split_to_chunks(
            segments,
            max_tokens=self.parent_size,
            overlap_tokens=self.parent_overlap,
            chunk_type="parent",
            parent_id=None,
        )

        all_chunks: list[TextChunk] = []
        for parent in parents:
            all_chunks.append(parent)
            all_chunks.extend(self._split_from_chunk(parent))

        return all_chunks

    # ── internals ─────────────────────────────────────────────────────────────

    def _count_tokens(self, text: str) -> int:
        return len(self._enc.encode(text, disallowed_special=()))

    @staticmethod
    def _detect_heading(line: str) -> Optional[str]:
        """Return the cleaned heading text if *line* is a section header, else None."""
        s = line.strip()
        if not s:
            return None
        m = _MARKDOWN_HEADER.match(s)
        if m:
            return m.group(2).strip()
        m = _NUMBERED_SECTION.match(s)
        if m:
            return f"{m.group(1)} {m.group(2)}".strip()
        m = _ALLCAPS_HEADING.match(s)
        if m and len(s) > 4:
            return s
        return None

    @dataclass
    class _Segment:
        """Internal: a run of non-heading text sharing a section context."""

        text: str
        page_number: int
        section_path: list[str] = field(default_factory=list)

    def _build_segments(self, pages: list[dict]) -> list[_Segment]:
        """Convert pages to a flat list of _Segments, updating section_path on headings."""
        segments: list[HeaderAwareChunker._Segment] = []
        section_stack: list[str] = []

        for page in pages:
            page_num = int(page.get("page_number", 1))
            text = page.get("text", "") or ""
            lines = text.split("\n")
            buffer: list[str] = []

            for line in lines:
                heading = self._detect_heading(line)
                if heading:
                    if buffer:
                        segments.append(
                            self._Segment(
                                text="\n".join(buffer).strip(),
                                page_number=page_num,
                                section_path=list(section_stack),
                            )
                        )
                        buffer = []
                    # Update stack: top-level resets, sub-sections append
                    if _ALLCAPS_HEADING.match(heading):
                        section_stack = [heading]
                    else:
                        section_stack = (section_stack[:2] + [heading])[-3:]
                else:
                    buffer.append(line)

            if buffer:
                segments.append(
                    self._Segment(
                        text="\n".join(buffer).strip(),
                        page_number=page_num,
                        section_path=list(section_stack),
                    )
                )

        return [s for s in segments if s.text.strip()]

    def _split_to_chunks(
        self,
        segments: list[_Segment],
        max_tokens: int,
        overlap_tokens: int,
        chunk_type: str,
        parent_id: Optional[str],
    ) -> list[TextChunk]:
        """Greedily pack segments into chunks, rolling back by overlap on overflow."""
        chunks: list[TextChunk] = []
        buf: list[HeaderAwareChunker._Segment] = []
        buf_tok = 0

        def _flush() -> None:
            if not buf:
                return
            text = "\n\n".join(s.text for s in buf)
            chunks.append(
                TextChunk(
                    chunk_id=str(uuid.uuid4()),
                    text=text,
                    page_number=buf[0].page_number,
                    section_path=buf[0].section_path,
                    parent_chunk_id=parent_id,
                    token_count=self._count_tokens(text),
                    chunk_type=chunk_type,
                )
            )

        for seg in segments:
            seg_tok = self._count_tokens(seg.text)

            if seg_tok > max_tokens:
                # Segment alone exceeds limit: flush buffer, word-split segment
                _flush()
                buf, buf_tok = [], 0
                chunks.extend(
                    self._word_split(seg, max_tokens, overlap_tokens, chunk_type, parent_id)
                )
                continue

            if buf_tok + seg_tok > max_tokens:
                _flush()
                # Keep the tail of buf as overlap for the next chunk
                overlap_buf: list[HeaderAwareChunker._Segment] = []
                overlap_tok = 0
                for prev in reversed(buf):
                    t = self._count_tokens(prev.text)
                    if overlap_tok + t > overlap_tokens:
                        break
                    overlap_buf.insert(0, prev)
                    overlap_tok += t
                buf, buf_tok = overlap_buf, overlap_tok

            buf.append(seg)
            buf_tok += seg_tok

        _flush()
        return chunks

    def _word_split(
        self,
        seg: _Segment,
        max_tokens: int,
        overlap_tokens: int,
        chunk_type: str,
        parent_id: Optional[str],
    ) -> list[TextChunk]:
        """Split a single oversized segment at word boundaries with overlap."""
        words = seg.text.split()
        if not words:
            return []

        chunks: list[TextChunk] = []
        start = 0

        while start < len(words):
            end = start
            tok = 0
            while end < len(words):
                t = self._count_tokens(words[end])
                # Always include at least one word to avoid infinite loop
                if tok + t > max_tokens and end > start:
                    break
                tok += t
                end += 1

            text = " ".join(words[start:end])
            chunks.append(
                TextChunk(
                    chunk_id=str(uuid.uuid4()),
                    text=text,
                    page_number=seg.page_number,
                    section_path=seg.section_path,
                    parent_chunk_id=parent_id,
                    token_count=self._count_tokens(text),
                    chunk_type=chunk_type,
                )
            )

            if end >= len(words):
                break

            # Determine next start: step back by overlap_tokens
            overlap_words = 0
            overlap_tok = 0
            for wi in range(end - 1, start, -1):
                wt = self._count_tokens(words[wi])
                if overlap_tok + wt > overlap_tokens:
                    break
                overlap_tok += wt
                overlap_words += 1

            next_start = end - overlap_words
            # Guarantee forward progress
            start = max(next_start, start + 1)

        return chunks

    def _split_from_chunk(self, parent: TextChunk) -> list[TextChunk]:
        """Derive child chunks from a parent TextChunk."""
        seg = self._Segment(
            text=parent.text,
            page_number=parent.page_number,
            section_path=parent.section_path,
        )
        return self._split_to_chunks(
            [seg],
            max_tokens=self.child_size,
            overlap_tokens=self.child_overlap,
            chunk_type="child",
            parent_id=parent.chunk_id,
        )
