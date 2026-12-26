"""Grounded context assembly for Study Mode features from indexed files, AST symbols, and chunks."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.db.models import CodeChunk, RepoFile, Repository
from app.retrieval.hybrid import HybridRetriever

_MANIFEST_FILENAMES: frozenset[str] = frozenset(
    {
        "readme.md",
        "readme.rst",
        "readme.txt",
        "pyproject.toml",
        "package.json",
        "cargo.toml",
        "go.mod",
        "pom.xml",
        "build.gradle",
        "dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",
        "makefile",
    }
)

_ENTRYPOINT_HINTS: tuple[str, ...] = (
    "main.py",
    "app.py",
    "server.py",
    "cli.py",
    "__init__.py",
    "index.ts",
    "index.tsx",
    "index.js",
    "app.tsx",
    "main.ts",
    "main.go",
    "main.rs",
    "lib.rs",
    "program.cs",
)

_CODE_LANGUAGES: frozenset[str] = frozenset(
    {
        "python",
        "typescript",
        "tsx",
        "javascript",
        "go",
        "rust",
        "java",
        "c",
        "cpp",
        "csharp",
        "ruby",
        "php",
        "swift",
        "kotlin",
        "scala",
        "sql",
    }
)


@dataclass(frozen=True)
class EvidenceChunk:
    """Normalized code snippet fed into Study Mode prompts and used to verify citations."""

    chunk_id: str
    file_path: str
    language: str
    symbol_name: str | None
    symbol_type: str
    parent_symbol: str | None
    start_line: int
    end_line: int
    content: str

    def to_citation_dict(self) -> dict[str, Any]:
        lines = self.content.splitlines()[:6]
        snippet = "\n".join(lines)
        if len(snippet) > 360:
            snippet = snippet[:357].rstrip() + "..."
        return {
            "chunk_id": self.chunk_id,
            "file_path": self.file_path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "symbol_name": self.symbol_name,
            "snippet": snippet,
        }


@dataclass(frozen=True)
class StudyContextBundle:
    """Grounded repository context passed into Study Mode LLM generators."""

    repository_name: str
    commit_sha: str
    directory_summary: str
    symbol_map: str
    evidence_chunks: list[EvidenceChunk]
    target_label: str


def _db_chunk_to_evidence(chunk: CodeChunk) -> EvidenceChunk:
    return EvidenceChunk(
        chunk_id=str(chunk.id),
        file_path=chunk.file_path,
        language=chunk.language,
        symbol_name=chunk.symbol_name,
        symbol_type=chunk.symbol_type,
        parent_symbol=chunk.parent_symbol,
        start_line=chunk.start_line,
        end_line=chunk.end_line,
        content=chunk.content,
    )


def ensure_repo_indexed(repo: Repository) -> str:
    """Validate that a repository has indexed content and return its commit SHA key."""
    if repo.chunk_count <= 0 and repo.status != "ready":
        raise ValidationError(
            f"Repository '{repo.name}' is not indexed yet (status: {repo.status})."
        )
    return repo.last_commit_sha or "uncommitted"


def format_evidence_blocks(
    chunks: list[EvidenceChunk],
    *,
    max_total_chars: int = 18_000,
    max_chunk_chars: int = 2400,
) -> str:
    """Render evidence chunks with explicit [file_path:start-end] headers within a char budget."""
    if not chunks:
        return "No repository code snippets available."

    blocks: list[str] = []
    used = 0
    for idx, chunk in enumerate(chunks, start=1):
        header = f"### Snippet {idx}: [{chunk.file_path}:{chunk.start_line}-{chunk.end_line}]"
        if chunk.symbol_name:
            qualified = (
                f"{chunk.parent_symbol}.{chunk.symbol_name}"
                if chunk.parent_symbol
                else chunk.symbol_name
            )
            header += f" ({chunk.symbol_type}: {qualified})"
        body = chunk.content[:max_chunk_chars]
        block = f"{header}\n```{chunk.language}\n{body}\n```"
        if used + len(block) > max_total_chars and blocks:
            break
        blocks.append(block)
        used += len(block)
    return "\n\n".join(blocks)


class StudyContextBuilder:
    """Assembles bounded, high-signal repository evidence for Study Mode generators."""

    def __init__(self, *, retriever: HybridRetriever | None = None) -> None:
        self.retriever = retriever

    def _build_directory_and_symbol_summary(
        self,
        db: Session,
        repo: Repository,
        *,
        max_files: int = 120,
    ) -> tuple[str, str, list[RepoFile]]:
        files = list(
            db.scalars(
                select(RepoFile)
                .where(RepoFile.repository_id == repo.id)
                .order_by(asc(RepoFile.file_path))
            )
        )
        langs = ", ".join(
            f"{lang}: {cnt}" for lang, cnt in list((repo.languages or {}).items())[:10]
        )
        dir_lines = [
            f"Repository: {repo.name}",
            f"Files: {len(files)} | Chunks: {repo.chunk_count} | Languages: {langs or 'unknown'}",
            "File Tree:",
        ]
        for f in files[:max_files]:
            dir_lines.append(f"- {f.file_path} ({f.language}, {f.line_count} lines)")
        if len(files) > max_files:
            dir_lines.append(f"... (+{len(files) - max_files} additional files)")

        # Collect concise top-level AST symbol map for architectural visibility.
        symbol_rows = db.execute(
            select(
                CodeChunk.file_path,
                CodeChunk.symbol_type,
                CodeChunk.parent_symbol,
                CodeChunk.symbol_name,
                CodeChunk.start_line,
                CodeChunk.end_line,
            )
            .where(
                CodeChunk.repository_id == repo.id,
                CodeChunk.symbol_name.is_not(None),
                CodeChunk.symbol_type.in_(["class", "function", "interface", "method"]),
            )
            .order_by(asc(CodeChunk.file_path), asc(CodeChunk.start_line))
            .limit(160)
        ).all()

        sym_lines: list[str] = []
        seen: set[tuple[str, str | None, str]] = set()
        for fpath, stype, parent, sname, sline, eline in symbol_rows:
            if not sname:
                continue
            key = (fpath, parent, sname)
            if key in seen:
                continue
            seen.add(key)
            qualified = f"{parent}.{sname}" if parent else sname
            sym_lines.append(f"- [{fpath}:{sline}-{eline}] {stype} {qualified}")

        return "\n".join(dir_lines), "\n".join(sym_lines[:100]) or "(no AST symbols)", files

    def build_architecture_context(
        self,
        db: Session,
        repo: Repository,
        *,
        max_chunks: int = 16,
    ) -> StudyContextBundle:
        """Assemble repo tree, manifests/README, entrypoints, and key symbol chunks."""
        commit_sha = ensure_repo_indexed(repo)
        dir_summary, symbol_map, files = self._build_directory_and_symbol_summary(db, repo)

        manifest_ids = [
            f.id for f in files if f.file_path.rsplit("/", 1)[-1].lower() in _MANIFEST_FILENAMES
        ]
        entrypoint_ids = [
            f.id
            for f in files
            if f.id not in manifest_ids
            and f.file_path.rsplit("/", 1)[-1].lower() in _ENTRYPOINT_HINTS
        ]
        core_code_ids = [
            f.id
            for f in files
            if f.id not in manifest_ids
            and f.id not in entrypoint_ids
            and f.language in _CODE_LANGUAGES
            and not f.file_path.lower().startswith(("tests/", "test/"))
        ]

        selected_file_ids = (manifest_ids[:5] + entrypoint_ids[:6] + core_code_ids[:10])[:18]
        evidence: list[EvidenceChunk] = []
        if selected_file_ids:
            chunks = list(
                db.scalars(
                    select(CodeChunk)
                    .where(
                        CodeChunk.repository_id == repo.id,
                        CodeChunk.file_id.in_(selected_file_ids),
                    )
                    .order_by(asc(CodeChunk.file_path), asc(CodeChunk.start_line))
                )
            )
            # Pick up to 2 chunks per prioritized file for broad architectural coverage.
            per_file_counts: dict[str, int] = {}
            for chunk in chunks:
                cnt = per_file_counts.get(chunk.file_path, 0)
                if cnt >= 2:
                    continue
                evidence.append(_db_chunk_to_evidence(chunk))
                per_file_counts[chunk.file_path] = cnt + 1
                if len(evidence) >= max_chunks:
                    break

        return StudyContextBundle(
            repository_name=repo.name,
            commit_sha=commit_sha,
            directory_summary=dir_summary,
            symbol_map=symbol_map,
            evidence_chunks=evidence,
            target_label="Repository Architecture",
        )

    def build_file_or_symbol_context(
        self,
        db: Session,
        repo: Repository,
        *,
        file_path: str,
        symbol_name: str | None = None,
    ) -> StudyContextBundle:
        """Load target file or specific AST symbol chunks plus related cross-references."""
        commit_sha = ensure_repo_indexed(repo)
        repo_file = db.scalar(
            select(RepoFile).where(
                RepoFile.repository_id == repo.id,
                RepoFile.file_path == file_path,
            )
        )
        if repo_file is None:
            raise NotFoundError(f"File '{file_path}' not found in repository '{repo.name}'.")

        file_chunks = list(
            db.scalars(
                select(CodeChunk)
                .where(CodeChunk.file_id == repo_file.id)
                .order_by(asc(CodeChunk.start_line), asc(CodeChunk.end_line))
            )
        )
        if not file_chunks:
            raise NotFoundError(f"No indexed chunks found for file '{file_path}'.")

        target_chunks = file_chunks
        target_label = file_path
        if symbol_name:
            cleaned_sym = symbol_name.strip()
            matched = [
                c
                for c in file_chunks
                if c.symbol_name == cleaned_sym
                or c.parent_symbol == cleaned_sym
                or (
                    c.parent_symbol
                    and c.symbol_name
                    and f"{c.parent_symbol}.{c.symbol_name}" == cleaned_sym
                )
            ]
            if not matched:
                raise NotFoundError(
                    f"Symbol '{cleaned_sym}' not found in '{file_path}'."
                )
            target_chunks = matched
            target_label = f"{file_path}::{cleaned_sym}"

        evidence = [_db_chunk_to_evidence(c) for c in target_chunks[:10]]
        seen_ids = {e.chunk_id for e in evidence}

        # Pull up to 3 cross-file references via HybridRetriever for richer context.
        if self.retriever is not None:
            query = f"{symbol_name} {file_path}" if symbol_name else file_path
            try:
                related = self.retriever.retrieve(
                    db,
                    repo.id,
                    query,
                    mode="hybrid",
                    top_k=5,
                    candidate_k=12,
                    use_reranker=False,
                )
                added_refs = 0
                for r in related.chunks:
                    cid = str(r.chunk_id)
                    if cid in seen_ids or r.file_path == file_path:
                        continue
                    evidence.append(
                        EvidenceChunk(
                            chunk_id=cid,
                            file_path=r.file_path,
                            language=r.language,
                            symbol_name=r.symbol_name,
                            symbol_type=r.symbol_type,
                            parent_symbol=r.parent_symbol,
                            start_line=r.start_line,
                            end_line=r.end_line,
                            content=r.content,
                        )
                    )
                    seen_ids.add(cid)
                    added_refs += 1
                    if added_refs >= 3:
                        break
            except Exception:
                pass

        dir_summary, symbol_map, _ = self._build_directory_and_symbol_summary(
            db, repo, max_files=60
        )
        return StudyContextBundle(
            repository_name=repo.name,
            commit_sha=commit_sha,
            directory_summary=dir_summary,
            symbol_map=symbol_map,
            evidence_chunks=evidence,
            target_label=target_label,
        )

    def build_topic_context(
        self,
        db: Session,
        repo: Repository,
        *,
        topic: str | None = None,
        file_path: str | None = None,
        max_chunks: int = 12,
    ) -> StudyContextBundle:
        """Assemble grounded chunks for a topic, specific file, or whole-repo study generation."""
        if file_path:
            return self.build_file_or_symbol_context(db, repo, file_path=file_path)

        commit_sha = ensure_repo_indexed(repo)
        dir_summary, symbol_map, _ = self._build_directory_and_symbol_summary(
            db, repo, max_files=80
        )

        evidence: list[EvidenceChunk] = []
        if topic and topic.strip() and self.retriever is not None:
            retrieved = self.retriever.retrieve(
                db,
                repo.id,
                topic.strip(),
                mode="hybrid",
                top_k=max_chunks,
                candidate_k=20,
                use_reranker=True,
            )
            evidence = [
                EvidenceChunk(
                    chunk_id=str(c.chunk_id),
                    file_path=c.file_path,
                    language=c.language,
                    symbol_name=c.symbol_name,
                    symbol_type=c.symbol_type,
                    parent_symbol=c.parent_symbol,
                    start_line=c.start_line,
                    end_line=c.end_line,
                    content=c.content,
                )
                for c in retrieved.chunks
            ]

        if not evidence:
            # Sample diverse non-test code chunks across distinct files for repo-wide study items.
            all_chunks = list(
                db.scalars(
                    select(CodeChunk)
                    .where(CodeChunk.repository_id == repo.id)
                    .order_by(asc(CodeChunk.file_path), asc(CodeChunk.start_line))
                )
            )
            prioritized = [
                c
                for c in all_chunks
                if c.language in _CODE_LANGUAGES
                and not c.file_path.lower().startswith(("tests/", "test/"))
            ] or all_chunks

            per_file: dict[str, int] = {}
            for chunk in prioritized:
                if per_file.get(chunk.file_path, 0) >= 2:
                    continue
                evidence.append(_db_chunk_to_evidence(chunk))
                per_file[chunk.file_path] = per_file.get(chunk.file_path, 0) + 1
                if len(evidence) >= max_chunks:
                    break

        return StudyContextBundle(
            repository_name=repo.name,
            commit_sha=commit_sha,
            directory_summary=dir_summary,
            symbol_map=symbol_map,
            evidence_chunks=evidence,
            target_label=(topic or "").strip() or "Full Repository",
        )
