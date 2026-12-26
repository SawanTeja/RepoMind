"""Deterministic citation extraction and validation against retrieved code chunks."""

import re
from dataclasses import dataclass
from typing import Any

# Matches [path/to/file.py:12-34] or [path/to/file.py:12], allowing optional surrounding backticks.
_CITATION_RE = re.compile(
    r"`?\[([A-Za-z0-9_.\-/]+):(\d+)(?:-(\d+))?\]`?"
)


@dataclass(frozen=True)
class ParsedCitationRef:
    """Raw inline citation parsed from assistant markdown."""

    raw_text: str
    file_path: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class CitationValidationResult:
    """Outcome of deterministically checking inline citations against retrieved chunks."""

    valid_citations: list[dict[str, Any]]
    invalid_refs: list[ParsedCitationRef]

    @property
    def has_invalid(self) -> bool:
        return len(self.invalid_refs) > 0


def extract_inline_citations(text: str) -> list[ParsedCitationRef]:
    """Parse all [file_path:start-end] or [file_path:line] citations from text."""
    refs: list[ParsedCitationRef] = []
    for match in _CITATION_RE.finditer(text):
        file_path = match.group(1).lstrip("./")
        # Skip URL-like matches such as http:8000 where no slash/dot file indicator exists.
        if file_path.lower() in {"http", "https", "ftp", "mailto"}:
            continue
        start_line = int(match.group(2))
        end_line = int(match.group(3)) if match.group(3) else start_line
        if end_line < start_line:
            start_line, end_line = end_line, start_line
        refs.append(
            ParsedCitationRef(
                raw_text=match.group(0),
                file_path=file_path,
                start_line=start_line,
                end_line=end_line,
            )
        )
    return refs


def _make_snippet(content: str, max_lines: int = 8, max_chars: int = 420) -> str:
    lines = content.splitlines()[:max_lines]
    joined = "\n".join(lines)
    if len(joined) > max_chars:
        return joined[: max_chars - 3].rstrip() + "..."
    return joined


def validate_citations_against_chunks(
    answer_text: str,
    retrieved_chunks: list[dict[str, Any]],
    *,
    line_tolerance: int = 2,
) -> CitationValidationResult:
    """Verify each inline citation maps to an actually retrieved chunk and valid line overlap."""
    refs = extract_inline_citations(answer_text)
    if not refs:
        return CitationValidationResult(valid_citations=[], invalid_refs=[])

    chunks_by_path: dict[str, list[dict[str, Any]]] = {}
    for chunk in retrieved_chunks:
        path = str(chunk.get("file_path", "")).lstrip("./")
        chunks_by_path.setdefault(path, []).append(chunk)

    valid_citations: list[dict[str, Any]] = []
    invalid_refs: list[ParsedCitationRef] = []
    seen_keys: set[tuple[str, int, int]] = set()

    for ref in refs:
        candidates = chunks_by_path.get(ref.file_path, [])
        matched_chunk: dict[str, Any] | None = None

        for chunk in candidates:
            c_start = int(chunk["start_line"])
            c_end = int(chunk["end_line"])
            overlaps = (
                ref.start_line <= (c_end + line_tolerance)
                and ref.end_line >= max(1, c_start - line_tolerance)
            )
            if overlaps:
                matched_chunk = chunk
                break

        if matched_chunk is None:
            invalid_refs.append(ref)
            continue

        dedup_key = (ref.file_path, ref.start_line, ref.end_line)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        valid_citations.append(
            {
                "chunk_id": str(matched_chunk["chunk_id"]),
                "file_path": ref.file_path,
                "start_line": max(int(matched_chunk["start_line"]), ref.start_line),
                "end_line": min(int(matched_chunk["end_line"]), ref.end_line)
                if ref.end_line >= int(matched_chunk["start_line"])
                else int(matched_chunk["end_line"]),
                "symbol_name": matched_chunk.get("symbol_name"),
                "snippet": _make_snippet(str(matched_chunk.get("content", ""))),
            }
        )

    return CitationValidationResult(valid_citations=valid_citations, invalid_refs=invalid_refs)


def strip_invalid_citations(answer_text: str, invalid_refs: list[ParsedCitationRef]) -> str:
    """Remove unverified citation markers so no fabricated path/line numbers are displayed."""
    cleaned = answer_text
    for ref in invalid_refs:
        cleaned = cleaned.replace(ref.raw_text, "")
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()
