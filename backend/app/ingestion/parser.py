"""Tree-sitter AST code chunker, Markdown section chunker, fallback chunker, and FTS normalizer."""

import logging
import re
from dataclasses import dataclass

from tree_sitter import Node
from tree_sitter_language_pack import SupportedLanguage, get_parser

logger = logging.getLogger(__name__)

MAX_CHUNK_LINES = 120
MAX_CHUNK_CHARS = 4000
WINDOW_LINES = 80
WINDOW_OVERLAP = 12
CLASS_SPLIT_LINE_THRESHOLD = 45

_CAMEL_BOUNDARY_1 = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_BOUNDARY_2 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_TOKEN_SPLIT_RE = re.compile(r"[^A-Za-z0-9]+")
_MD_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")

# Language-specific AST node classifications for Tree-sitter extraction.
_LANGUAGE_SPECS: dict[str, dict[str, frozenset[str]]] = {
    "python": {
        "wrappers": frozenset({"decorated_definition"}),
        "classes": frozenset({"class_definition"}),
        "functions": frozenset({"function_definition"}),
        "interfaces": frozenset(),
    },
    "javascript": {
        "wrappers": frozenset({"export_statement"}),
        "classes": frozenset({"class_declaration", "class"}),
        "functions": frozenset({"function_declaration", "method_definition"}),
        "interfaces": frozenset(),
    },
    "typescript": {
        "wrappers": frozenset({"export_statement"}),
        "classes": frozenset({"class_declaration", "abstract_class_declaration"}),
        "functions": frozenset({"function_declaration", "method_definition"}),
        "interfaces": frozenset({"interface_declaration", "type_alias_declaration"}),
    },
    "tsx": {
        "wrappers": frozenset({"export_statement"}),
        "classes": frozenset({"class_declaration", "abstract_class_declaration"}),
        "functions": frozenset({"function_declaration", "method_definition"}),
        "interfaces": frozenset({"interface_declaration", "type_alias_declaration"}),
    },
    "go": {
        "wrappers": frozenset(),
        "classes": frozenset({"type_declaration"}),
        "functions": frozenset({"function_declaration", "method_declaration"}),
        "interfaces": frozenset(),
    },
    "rust": {
        "wrappers": frozenset(),
        "classes": frozenset({"struct_item", "enum_item", "impl_item"}),
        "functions": frozenset({"function_item"}),
        "interfaces": frozenset({"trait_item"}),
    },
    "java": {
        "wrappers": frozenset(),
        "classes": frozenset({"class_declaration", "enum_declaration", "record_declaration"}),
        "functions": frozenset({"method_declaration", "constructor_declaration"}),
        "interfaces": frozenset({"interface_declaration"}),
    },
    "c": {
        "wrappers": frozenset(),
        "classes": frozenset({"struct_specifier"}),
        "functions": frozenset({"function_definition"}),
        "interfaces": frozenset(),
    },
    "cpp": {
        "wrappers": frozenset(),
        "classes": frozenset({"class_specifier", "struct_specifier"}),
        "functions": frozenset({"function_definition"}),
        "interfaces": frozenset(),
    },
}


@dataclass(frozen=True)
class ParsedChunk:
    """A single indexed code or documentation chunk with 1-based line metadata."""

    file_path: str
    language: str
    symbol_name: str | None
    symbol_type: str
    parent_symbol: str | None
    start_line: int
    end_line: int
    content: str
    searchable_text: str
    token_estimate: int

    def format_for_embedding(self) -> str:
        """Build a metadata-enriched representation for BGE embedding and reranking."""
        header_parts = [f"File: {self.file_path}", f"Language: {self.language}"]
        if self.symbol_name:
            qualified = (
                f"{self.parent_symbol}.{self.symbol_name}"
                if self.parent_symbol
                else self.symbol_name
            )
            header_parts.append(f"Symbol: {qualified} ({self.symbol_type})")
        header_parts.append(f"Lines: {self.start_line}-{self.end_line}")
        return "\n".join(header_parts) + "\n\n" + self.content


def split_code_identifiers(text: str) -> str:
    """Expand camelCase, PascalCase, snake_case, and path delimiters for PostgreSQL FTS."""
    step1 = _CAMEL_BOUNDARY_1.sub(r"\1 \2", text)
    step2 = _CAMEL_BOUNDARY_2.sub(r"\1 \2", step1)
    tokens = [tok.lower() for tok in _TOKEN_SPLIT_RE.split(step2) if tok]
    return " ".join(tokens)


def build_searchable_text(
    *,
    file_path: str,
    symbol_name: str | None,
    parent_symbol: str | None,
    content: str,
) -> str:
    """Combine raw source with identifier-split tokens for high-recall Postgres FTS."""
    parts = [file_path, split_code_identifiers(file_path)]
    if parent_symbol:
        parts.extend([parent_symbol, split_code_identifiers(parent_symbol)])
    if symbol_name:
        parts.extend([symbol_name, split_code_identifiers(symbol_name)])
    parts.append(content)
    parts.append(split_code_identifiers(content))
    return "\n".join(part for part in parts if part)


def _estimate_tokens(content: str) -> int:
    return max(1, len(content) // 4)


def _make_chunk(
    *,
    file_path: str,
    language: str,
    symbol_name: str | None,
    symbol_type: str,
    parent_symbol: str | None,
    start_line: int,
    end_line: int,
    content: str,
) -> ParsedChunk:
    return ParsedChunk(
        file_path=file_path,
        language=language,
        symbol_name=symbol_name,
        symbol_type=symbol_type,
        parent_symbol=parent_symbol,
        start_line=start_line,
        end_line=end_line,
        content=content,
        searchable_text=build_searchable_text(
            file_path=file_path,
            symbol_name=symbol_name,
            parent_symbol=parent_symbol,
            content=content,
        ),
        token_estimate=_estimate_tokens(content),
    )


def _split_lines_with_overlap(
    lines: list[str],
    *,
    base_start_line: int,
    file_path: str,
    language: str,
    symbol_name: str | None,
    symbol_type: str,
    parent_symbol: str | None,
    window_lines: int = WINDOW_LINES,
    overlap: int = WINDOW_OVERLAP,
) -> list[ParsedChunk]:
    """Split a large span of lines into overlapping chunks with exact 1-based bounds."""
    total = len(lines)
    if total == 0:
        return []

    chunks: list[ParsedChunk] = []
    idx = 0
    step = max(1, window_lines - overlap)
    while idx < total:
        end_idx = min(total, idx + window_lines)
        snippet = "\n".join(lines[idx:end_idx])
        # Shrink slice if line content is unusually wide (e.g., minified lines).
        if len(snippet) > MAX_CHUNK_CHARS and (end_idx - idx) > 10:
            while len(snippet) > MAX_CHUNK_CHARS and (end_idx - idx) > 10:
                end_idx -= 10
                snippet = "\n".join(lines[idx:end_idx])

        if snippet.strip():
            chunks.append(
                _make_chunk(
                    file_path=file_path,
                    language=language,
                    symbol_name=symbol_name,
                    symbol_type=symbol_type,
                    parent_symbol=parent_symbol,
                    start_line=base_start_line + idx,
                    end_line=base_start_line + end_idx - 1,
                    content=snippet,
                )
            )
        if end_idx >= total:
            break
        idx = max(idx + 1, end_idx - overlap) if end_idx - idx < window_lines else idx + step
    return chunks


def _extract_node_name(node: Node, source_bytes: bytes) -> str | None:
    """Extract a readable symbol identifier from a Tree-sitter AST node."""
    name_node = node.child_by_field_name("name")
    if name_node is not None:
        return source_bytes[name_node.start_byte : name_node.end_byte].decode(
            "utf-8", errors="replace"
        )

    # C/C++ function_definition stores identifier inside declarator chain.
    declarator = node.child_by_field_name("declarator")
    if declarator is not None:
        nested = _find_first_identifier(declarator, source_bytes)
        if nested:
            return nested

    # Rust impl_item uses `type` field; Go type_declaration has a type_spec child.
    type_node = node.child_by_field_name("type")
    if type_node is not None:
        return source_bytes[type_node.start_byte : type_node.end_byte].decode(
            "utf-8", errors="replace"
        )

    for child in node.named_children:
        if child.type in {
            "identifier",
            "type_identifier",
            "property_identifier",
            "field_identifier",
            "type_spec",
        }:
            if child.type == "type_spec":
                return _extract_node_name(child, source_bytes)
            return source_bytes[child.start_byte : child.end_byte].decode(
                "utf-8", errors="replace"
            )
    return None


def _find_first_identifier(node: Node, source_bytes: bytes) -> str | None:
    if node.type in {"identifier", "field_identifier", "destructor_name", "qualified_identifier"}:
        return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
    for child in node.named_children:
        found = _find_first_identifier(child, source_bytes)
        if found:
            return found
    return None


def _unwrap_node(node: Node, wrappers: frozenset[str]) -> Node:
    """Unwrap decorator/export wrapper nodes to inspect the underlying declaration."""
    current = node
    while current.type in wrappers:
        target = current.child_by_field_name("definition") or current.child_by_field_name(
            "declaration"
        )
        if target is None:
            named = [c for c in current.named_children if c.type not in {"decorator", "comment"}]
            target = named[0] if named else None
        if target is None:
            break
        current = target
    return current


def _extract_js_arrow_export(node: Node, source_bytes: bytes) -> str | None:
    """Handle `export const foo = () => ...` / `const foo = (...) => ...` in JS/TS."""
    if node.type not in {"lexical_declaration", "variable_declaration"}:
        return None
    for child in node.named_children:
        if child.type == "variable_declarator":
            value = child.child_by_field_name("value")
            if value is not None and value.type in {"arrow_function", "function_expression"}:
                name_node = child.child_by_field_name("name")
                if name_node is not None:
                    return source_bytes[name_node.start_byte : name_node.end_byte].decode(
                        "utf-8", errors="replace"
                    )
    return None


def _emit_span_chunks(
    lines: list[str],
    *,
    start_line: int,
    end_line: int,
    file_path: str,
    language: str,
    symbol_name: str | None,
    symbol_type: str,
    parent_symbol: str | None,
) -> list[ParsedChunk]:
    span_lines = lines[start_line - 1 : end_line]
    snippet = "\n".join(span_lines)
    if not snippet.strip():
        return []
    if len(span_lines) <= MAX_CHUNK_LINES and len(snippet) <= MAX_CHUNK_CHARS:
        return [
            _make_chunk(
                file_path=file_path,
                language=language,
                symbol_name=symbol_name,
                symbol_type=symbol_type,
                parent_symbol=parent_symbol,
                start_line=start_line,
                end_line=end_line,
                content=snippet,
            )
        ]
    return _split_lines_with_overlap(
        span_lines,
        base_start_line=start_line,
        file_path=file_path,
        language=language,
        symbol_name=symbol_name,
        symbol_type=symbol_type,
        parent_symbol=parent_symbol,
    )


def _find_class_methods(
    class_node: Node,
    specs: dict[str, frozenset[str]],
) -> list[tuple[Node, Node]]:
    """Locate method nodes (outer_node, inner_node) inside a class/impl body."""
    body = class_node.child_by_field_name("body")
    if body is None:
        for child in class_node.named_children:
            if child.type in {
                "block",
                "class_body",
                "declaration_list",
                "field_declaration_list",
            }:
                body = child
                break
    if body is None:
        return []

    methods: list[tuple[Node, Node]] = []
    for child in body.named_children:
        inner = _unwrap_node(child, specs["wrappers"])
        if inner.type in specs["functions"]:
            methods.append((child, inner))
    return methods


def _parse_with_tree_sitter(file_path: str, language: str, content: str) -> list[ParsedChunk]:
    specs = _LANGUAGE_SPECS[language]
    parser = get_parser(language)  # type: ignore[arg-type]
    source_bytes = content.encode("utf-8")
    tree = parser.parse(source_bytes)
    lines = content.splitlines()
    if not lines:
        return []

    chunks: list[ParsedChunk] = []
    covered_ranges: list[tuple[int, int]] = []

    for child in tree.root_node.named_children:
        inner = _unwrap_node(child, specs["wrappers"])
        start_line = child.start_point.row + 1
        end_line = child.end_point.row + 1

        if inner.type in specs["classes"]:
            class_name = _extract_node_name(inner, source_bytes)
            methods = _find_class_methods(inner, specs)
            line_span = end_line - start_line + 1

            if methods and line_span > CLASS_SPLIT_LINE_THRESHOLD:
                first_method_start = methods[0][0].start_point.row + 1
                if first_method_start > start_line:
                    chunks.extend(
                        _emit_span_chunks(
                            lines,
                            start_line=start_line,
                            end_line=first_method_start - 1,
                            file_path=file_path,
                            language=language,
                            symbol_name=class_name,
                            symbol_type="class",
                            parent_symbol=None,
                        )
                    )
                for outer_m, inner_m in methods:
                    m_name = _extract_node_name(inner_m, source_bytes)
                    m_start = outer_m.start_point.row + 1
                    m_end = outer_m.end_point.row + 1
                    chunks.extend(
                        _emit_span_chunks(
                            lines,
                            start_line=m_start,
                            end_line=m_end,
                            file_path=file_path,
                            language=language,
                            symbol_name=m_name,
                            symbol_type="method",
                            parent_symbol=class_name,
                        )
                    )
            else:
                chunks.extend(
                    _emit_span_chunks(
                        lines,
                        start_line=start_line,
                        end_line=end_line,
                        file_path=file_path,
                        language=language,
                        symbol_name=class_name,
                        symbol_type="class",
                        parent_symbol=None,
                    )
                )
            covered_ranges.append((start_line, end_line))

        elif inner.type in specs["functions"]:
            fn_name = _extract_node_name(inner, source_bytes)
            chunks.extend(
                _emit_span_chunks(
                    lines,
                    start_line=start_line,
                    end_line=end_line,
                    file_path=file_path,
                    language=language,
                    symbol_name=fn_name,
                    symbol_type="function",
                    parent_symbol=None,
                )
            )
            covered_ranges.append((start_line, end_line))

        elif inner.type in specs["interfaces"]:
            iface_name = _extract_node_name(inner, source_bytes)
            chunks.extend(
                _emit_span_chunks(
                    lines,
                    start_line=start_line,
                    end_line=end_line,
                    file_path=file_path,
                    language=language,
                    symbol_name=iface_name,
                    symbol_type="interface",
                    parent_symbol=None,
                )
            )
            covered_ranges.append((start_line, end_line))

        else:
            arrow_name = _extract_js_arrow_export(inner, source_bytes)
            if arrow_name:
                chunks.extend(
                    _emit_span_chunks(
                        lines,
                        start_line=start_line,
                        end_line=end_line,
                        file_path=file_path,
                        language=language,
                        symbol_name=arrow_name,
                        symbol_type="function",
                        parent_symbol=None,
                    )
                )
                covered_ranges.append((start_line, end_line))

    # Capture remaining uncovered module-level code (imports, constants, router wiring).
    covered_ranges.sort()
    cursor = 1
    total_lines = len(lines)
    for rng_start, rng_end in covered_ranges:
        if cursor < rng_start:
            gap_lines = lines[cursor - 1 : rng_start - 1]
            if any(line.strip() for line in gap_lines):
                chunks.extend(
                    _emit_span_chunks(
                        lines,
                        start_line=cursor,
                        end_line=rng_start - 1,
                        file_path=file_path,
                        language=language,
                        symbol_name=None,
                        symbol_type="module",
                        parent_symbol=None,
                    )
                )
        cursor = max(cursor, rng_end + 1)

    if cursor <= total_lines:
        tail_lines = lines[cursor - 1 : total_lines]
        if any(line.strip() for line in tail_lines):
            chunks.extend(
                _emit_span_chunks(
                    lines,
                    start_line=cursor,
                    end_line=total_lines,
                    file_path=file_path,
                    language=language,
                    symbol_name=None,
                    symbol_type="module",
                    parent_symbol=None,
                )
            )

    chunks.sort(key=lambda c: (c.start_line, c.end_line))
    return chunks


def _parse_markdown(file_path: str, content: str) -> list[ParsedChunk]:
    lines = content.splitlines()
    if not lines:
        return []

    sections: list[tuple[str | None, int, int]] = []
    current_heading: str | None = None
    section_start = 1

    for idx, line in enumerate(lines, start=1):
        match = _MD_HEADING_RE.match(line)
        if match:
            if idx > section_start:
                sections.append((current_heading, section_start, idx - 1))
            current_heading = match.group(2).strip()
            section_start = idx

    sections.append((current_heading, section_start, len(lines)))

    chunks: list[ParsedChunk] = []
    for heading, start_line, end_line in sections:
        chunks.extend(
            _emit_span_chunks(
                lines,
                start_line=start_line,
                end_line=end_line,
                file_path=file_path,
                language="markdown",
                symbol_name=heading,
                symbol_type="section",
                parent_symbol=None,
            )
        )
    return chunks


def parse_file_to_chunks(file_path: str, language: str, content: str) -> list[ParsedChunk]:
    """Parse a source or documentation file into metadata-rich chunks with exact line numbers."""
    if not content.strip():
        return []

    if language in _LANGUAGE_SPECS:
        try:
            chunks = _parse_with_tree_sitter(file_path, language, content)
            if chunks:
                return chunks
        except Exception as exc:
            logger.warning(
                "Tree-sitter parsing failed for %s (%s), falling back to line chunker: %s",
                file_path,
                language,
                exc,
            )

    if language == "markdown":
        chunks = _parse_markdown(file_path, content)
        if chunks:
            return chunks

    lines = content.splitlines()
    return _split_lines_with_overlap(
        lines,
        base_start_line=1,
        file_path=file_path,
        language=language,
        symbol_name=None,
        symbol_type="block",
        parent_symbol=None,
    )


def get_supported_ast_languages() -> tuple[SupportedLanguage, ...]:
    """Return tuple of languages supported by Tree-sitter AST chunking."""
    return tuple(_LANGUAGE_SPECS.keys())  # type: ignore[return-value]
