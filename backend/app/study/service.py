"""Study Mode generation, commit-SHA caching, citation grounding, and quiz grading service."""

import logging
import uuid
from typing import Any, Literal

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.db.models import Repository, StudyArtifact
from app.llm import BaseLLMProvider, create_llm_provider
from app.retrieval import HybridRetriever, get_hybrid_retriever
from app.study.context_builder import EvidenceChunk, StudyContextBuilder, ensure_repo_indexed
from app.study.prompts import (
    ArchitectureOutput,
    CodeExplanationOutput,
    StudyCitationRef,
    build_architecture_messages,
    build_code_explanation_messages,
)

logger = logging.getLogger(__name__)


def verify_study_citations(
    refs: list[StudyCitationRef],
    evidence: list[EvidenceChunk],
    *,
    line_tolerance: int = 2,
) -> list[dict[str, Any]]:
    """Filter and enrich LLM-emitted citations against the actual EvidenceChunk list."""
    by_path: dict[str, list[EvidenceChunk]] = {}
    for chunk in evidence:
        by_path.setdefault(chunk.file_path.lstrip("./"), []).append(chunk)

    verified: list[dict[str, Any]] = []
    seen: set[tuple[str, int, int]] = set()
    for ref in refs:
        norm_path = ref.file_path.lstrip("./")
        start_line = min(ref.start_line, ref.end_line)
        end_line = max(ref.start_line, ref.end_line)
        matched: EvidenceChunk | None = None
        for chunk in by_path.get(norm_path, []):
            overlaps = (
                start_line <= (chunk.end_line + line_tolerance)
                and end_line >= max(1, chunk.start_line - line_tolerance)
            )
            if overlaps:
                matched = chunk
                break
        if matched is None:
            continue

        clamped_start = max(matched.start_line, start_line)
        clamped_end = (
            min(matched.end_line, end_line) if end_line >= matched.start_line else matched.end_line
        )
        key = (norm_path, clamped_start, clamped_end)
        if key in seen:
            continue
        seen.add(key)

        base = matched.to_citation_dict()
        base["start_line"] = clamped_start
        base["end_line"] = clamped_end
        verified.append(base)
    return verified


class StudyService:
    """Orchestrates grounded Study Mode generation and persistence."""

    def __init__(
        self,
        *,
        llm: BaseLLMProvider | None = None,
        retriever: HybridRetriever | None = None,
    ) -> None:
        self._llm = llm
        self._retriever = retriever

    @property
    def llm(self) -> BaseLLMProvider:
        if self._llm is None:
            self._llm = create_llm_provider()
        return self._llm

    @property
    def retriever(self) -> HybridRetriever:
        if self._retriever is None:
            self._retriever = get_hybrid_retriever()
        return self._retriever

    @property
    def context_builder(self) -> StudyContextBuilder:
        return StudyContextBuilder(retriever=self.retriever)

    @staticmethod
    def _find_cached_artifact(
        db: Session,
        *,
        repository_id: uuid.UUID,
        artifact_type: str,
        target_key: str,
        commit_sha: str,
    ) -> StudyArtifact | None:
        return db.scalar(
            select(StudyArtifact)
            .where(
                StudyArtifact.repository_id == repository_id,
                StudyArtifact.artifact_type == artifact_type,
                StudyArtifact.target_key == target_key,
                StudyArtifact.commit_sha == commit_sha,
            )
            .order_by(desc(StudyArtifact.created_at))
            .limit(1)
        )

    def get_or_generate_architecture(
        self,
        db: Session,
        repo: Repository,
        *,
        refresh: bool = False,
    ) -> tuple[StudyArtifact, bool]:
        """Return cached or freshly generated repository architecture overview.

        Returns (artifact, from_cache).
        """
        commit_sha = ensure_repo_indexed(repo)
        if not refresh:
            cached = self._find_cached_artifact(
                db,
                repository_id=repo.id,
                artifact_type="architecture",
                target_key="repo",
                commit_sha=commit_sha,
            )
            if cached is not None:
                return cached, True

        bundle = self.context_builder.build_architecture_context(db, repo)
        messages = build_architecture_messages(bundle)
        output = self.llm.generate_structured(messages, ArchitectureOutput, temperature=0.2)

        verified_citations = verify_study_citations(output.citations, bundle.evidence_chunks)
        if not verified_citations and bundle.evidence_chunks:
            verified_citations = [c.to_citation_dict() for c in bundle.evidence_chunks[:4]]

        payload = {
            "summary": output.summary,
            "tech_stack": output.tech_stack,
            "directory_guide": output.directory_guide,
            "components": [comp.model_dump() for comp in output.components],
            "data_flow": output.data_flow,
            "key_entrypoints": output.key_entrypoints,
            "implementation_highlights": output.implementation_highlights,
            "citations": verified_citations,
        }

        artifact = StudyArtifact(
            id=uuid.uuid4(),
            repository_id=repo.id,
            artifact_type="architecture",
            target_key="repo",
            commit_sha=commit_sha,
            title=f"{repo.name} — Architecture Overview",
            content=payload,
        )
        db.add(artifact)
        db.commit()
        db.refresh(artifact)
        logger.info("Generated architecture overview for %s (commit=%s)", repo.name, commit_sha[:8])
        return artifact, False

    def explain_code(
        self,
        db: Session,
        repo: Repository,
        *,
        file_path: str,
        symbol_name: str | None = None,
        focus: Literal["overview", "implementation_details"] = "overview",
        refresh: bool = False,
    ) -> tuple[StudyArtifact, bool]:
        """Explain an individual file, class, function, or its key implementation details."""
        commit_sha = ensure_repo_indexed(repo)
        cleaned_sym = (symbol_name or "").strip() or None
        if focus == "implementation_details":
            artifact_type = "implementation_details"
        elif cleaned_sym:
            artifact_type = "symbol_explanation"
        else:
            artifact_type = "file_explanation"

        target_key = f"{file_path}::{cleaned_sym}" if cleaned_sym else file_path

        # Validate file/symbol existence upfront even before cache check.
        bundle = self.context_builder.build_file_or_symbol_context(
            db,
            repo,
            file_path=file_path,
            symbol_name=cleaned_sym,
        )

        if not refresh:
            cached = self._find_cached_artifact(
                db,
                repository_id=repo.id,
                artifact_type=artifact_type,
                target_key=target_key,
                commit_sha=commit_sha,
            )
            if cached is not None:
                return cached, True

        messages = build_code_explanation_messages(
            bundle,
            file_path=file_path,
            symbol_name=cleaned_sym,
            focus=focus,
        )
        output = self.llm.generate_structured(messages, CodeExplanationOutput, temperature=0.2)

        verified_citations = verify_study_citations(output.citations, bundle.evidence_chunks)
        if not verified_citations and bundle.evidence_chunks:
            verified_citations = [
                c.to_citation_dict()
                for c in bundle.evidence_chunks
                if c.file_path == file_path
            ][:3]

        details_payload: list[dict[str, Any]] = []
        for item in output.key_implementation_details:
            item_cites = (
                verify_study_citations([item.citation], bundle.evidence_chunks)
                if item.citation is not None
                else []
            )
            details_payload.append(
                {
                    "title": item.title,
                    "explanation": item.explanation,
                    "citation": item_cites[0] if item_cites else None,
                }
            )

        payload = {
            "file_path": file_path,
            "symbol_name": cleaned_sym,
            "focus": focus,
            "overview": output.overview,
            "how_it_works": output.how_it_works,
            "key_implementation_details": details_payload,
            "dependencies_and_interactions": output.dependencies_and_interactions,
            "edge_cases_and_notes": output.edge_cases_and_notes,
            "citations": verified_citations,
        }

        artifact = StudyArtifact(
            id=uuid.uuid4(),
            repository_id=repo.id,
            artifact_type=artifact_type,
            target_key=target_key,
            commit_sha=commit_sha,
            title=output.title or target_key,
            content=payload,
        )
        db.add(artifact)
        db.commit()
        db.refresh(artifact)
        logger.info("Generated %s for %s (%s)", artifact_type, repo.name, target_key)
        return artifact, False
