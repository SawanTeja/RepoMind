"""Phase 4 tests: citation verification, LangGraph RAG branches, PostgresSaver, and Chat API."""

import json
import os
import subprocess
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg_pool import ConnectionPool
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agent import ChatService, build_rag_graph, get_chat_service
from app.agent.citations import (
    extract_inline_citations,
    strip_invalid_citations,
    validate_citations_against_chunks,
)
from app.core.config import Settings
from app.db.models import IndexingJob, Repository
from app.db.session import get_db
from app.ingestion.embeddings import HashEmbeddingService
from app.ingestion.pipeline import IndexingPipeline
from app.llm import MockLLMProvider
from app.main import create_app
from app.retrieval import HybridRetriever, RetrievalResult, RetrievedChunk
from app.retrieval.keyword import KeywordRetriever
from app.retrieval.reranker import LexicalOverlapReranker
from app.retrieval.semantic import SemanticRetriever


class _FakeRetriever:
    """Deterministic retriever stub returning scripted chunk lists per call."""

    def __init__(self, batches: list[list[RetrievedChunk]]) -> None:
        self._batches = list(batches)
        self.queries: list[str] = []

    def retrieve(
        self,
        _db: Any,
        _repo_id: uuid.UUID,
        query: str,
        **_kwargs: Any,
    ) -> RetrievalResult:
        self.queries.append(query)
        idx = min(len(self.queries) - 1, len(self._batches) - 1)
        chunks = self._batches[idx] if self._batches else []
        return RetrievalResult(
            query=query,
            mode="hybrid",
            reranked=True,
            semantic_candidates=len(chunks),
            keyword_candidates=len(chunks),
            fused_candidates=len(chunks),
            latency_ms=1.0,
            chunks=chunks,
        )


def _sample_chunk(
    *,
    file_path: str = "src/auth.py",
    symbol_name: str = "verify_token",
    start_line: int = 10,
    end_line: int = 22,
    content: str = "def verify_token(tok: str) -> bool:\n    return tok.startswith('ok_')\n",
    rerank_score: float = 3.5,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        file_path=file_path,
        language="python",
        symbol_name=symbol_name,
        symbol_type="function",
        parent_symbol=None,
        start_line=start_line,
        end_line=end_line,
        content=content,
        semantic_score=0.85,
        semantic_rank=1,
        keyword_score=0.5,
        keyword_rank=1,
        rrf_score=0.032,
        rerank_score=rerank_score,
        final_score=rerank_score,
    )


def _base_turn_state(query: str, *, conv_id: str | None = None) -> dict[str, Any]:
    return {
        "repository_id": str(uuid.uuid4()),
        "repository_name": "demo/auth-service",
        "conversation_id": conv_id or str(uuid.uuid4()),
        "mode": "chat",
        "study_context": None,
        "repo_overview_hint": "Languages: python (4)\n- src/auth.py\n- src/app.py",
        "chat_history": [],
        "original_query": query,
        "current_query": query,
    }


# ---------------------------------------------------------------------------
# 1. Deterministic citation validation unit tests
# ---------------------------------------------------------------------------


def test_citation_extraction_and_validation_catches_invalid_refs() -> None:
    chunks = [
        {
            "chunk_id": "cid-1",
            "file_path": "src/auth.py",
            "start_line": 10,
            "end_line": 22,
            "symbol_name": "verify_token",
            "content": "def verify_token(tok):\n    return True",
        }
    ]
    text = (
        "Token checking happens in [src/auth.py:10-20] and single line `[src/auth.py:15]`, "
        "see also http:8000, plus fabricated [src/fake.py:1-5] and "
        "out-of-range [src/auth.py:90-95]."
    )
    extracted = extract_inline_citations(text)
    assert len(extracted) == 4  # http:8000 ignored

    validation = validate_citations_against_chunks(text, chunks)
    assert len(validation.valid_citations) == 2
    assert validation.valid_citations[0]["chunk_id"] == "cid-1"
    assert len(validation.invalid_refs) == 2

    cleaned = strip_invalid_citations(text, validation.invalid_refs)
    assert "[src/fake.py:1-5]" not in cleaned
    assert "[src/auth.py:90-95]" not in cleaned
    assert "[src/auth.py:10-20]" in cleaned


# ---------------------------------------------------------------------------
# 2. LangGraph state-machine execution path tests
# ---------------------------------------------------------------------------


def test_graph_happy_path_verified_citations_and_memory_checkpoint() -> None:
    chunk = _sample_chunk()
    retriever = _FakeRetriever([[chunk]])
    llm = MockLLMProvider(
        responses=[
            json.dumps({"query_type": "code_lookup", "search_focus": "verify_token"}),
            json.dumps({"verdict": "relevant", "reason": "Directly shows verify_token."}),
            "Tokens are checked with `startswith('ok_')` in [src/auth.py:10-22].",
            json.dumps({"is_grounded": True, "unsupported_claims": [], "feedback": ""}),
        ]
    )
    memory = MemorySaver()
    graph = build_rag_graph(llm=llm, retriever=retriever, db=None, checkpointer=memory)  # type: ignore[arg-type]

    conv_id = str(uuid.uuid4())
    result = graph.invoke(
        _base_turn_state("How does verify_token work?", conv_id=conv_id),
        config={"configurable": {"thread_id": conv_id}},
    )

    assert result["query_type"] == "code_lookup"
    assert result["retry_count"] == 0
    assert result["grounding_status"] == "verified"
    assert len(result["citations"]) == 1
    assert result["citations"][0]["file_path"] == "src/auth.py"
    assert len(result["chat_history"]) == 2
    assert len(retriever.queries) == 1


def test_graph_rewrites_query_and_succeeds_on_retry() -> None:
    weak_chunk = _sample_chunk(
        file_path="src/readme.md",
        symbol_name="Intro",
        start_line=1,
        end_line=5,
        content="# Auth Service",
        rerank_score=0.5,
    )
    target_chunk = _sample_chunk()
    retriever = _FakeRetriever([[weak_chunk], [target_chunk]])
    llm = MockLLMProvider(
        responses=[
            json.dumps({"query_type": "explanation", "search_focus": "login validation"}),
            json.dumps({"verdict": "insufficient", "reason": "Only README returned."}),
            json.dumps({"rewritten_query": "verify_token auth.py", "rationale": "Target auth.py"}),
            json.dumps({"verdict": "relevant", "reason": "Found verify_token implementation."}),
            "`verify_token` checks the `ok_` prefix [src/auth.py:10-22].",
            json.dumps({"is_grounded": True, "unsupported_claims": [], "feedback": ""}),
        ]
    )
    graph = build_rag_graph(llm=llm, retriever=retriever, db=None, checkpointer=MemorySaver())  # type: ignore[arg-type]

    result = graph.invoke(
        _base_turn_state("How is login validation implemented?"),
        config={"configurable": {"thread_id": str(uuid.uuid4())}},
    )

    assert result["retry_count"] == 1
    assert result["rewritten_queries"] == ["verify_token auth.py"]
    assert retriever.queries == ["login validation", "verify_token auth.py"]
    assert result["grounding_status"] == "verified"
    assert result["citations"][0]["symbol_name"] == "verify_token"


def test_graph_abstains_cleanly_after_max_retries_with_reranker_floor() -> None:
    # Top rerank score (-5.4) is below -2.5 floor -> skips LLM relevance call & retries up to 2.
    irrelevant_chunk = _sample_chunk(rerank_score=-5.4)
    retriever = _FakeRetriever([[irrelevant_chunk], [irrelevant_chunk], [irrelevant_chunk]])
    llm = MockLLMProvider(
        responses=[
            json.dumps({"query_type": "code_lookup", "search_focus": "kubernetes autoscaler"}),
            json.dumps({"rewritten_query": "k8s hpa manifest", "rationale": "Try k8s files"}),
            json.dumps({"rewritten_query": "deployment scaling", "rationale": "Try scaling"}),
            "The indexed repository does not contain any Kubernetes autoscaling implementation.",
        ]
    )
    graph = build_rag_graph(
        llm=llm,
        retriever=retriever,
        db=None,  # type: ignore[arg-type]
        checkpointer=MemorySaver(),
        max_retries=2,
    )

    result = graph.invoke(
        _base_turn_state("How does Kubernetes pod autoscaling work here?"),
        config={"configurable": {"thread_id": str(uuid.uuid4())}},
    )

    assert result["retry_count"] == 2
    assert result["grounding_status"] == "insufficient_context"
    assert result["citations"] == []
    assert "does not contain" in result["final_answer"].lower()
    assert len(retriever.queries) == 3


def test_graph_short_circuits_out_of_scope_queries_without_retrieval() -> None:
    retriever = _FakeRetriever([])
    llm = MockLLMProvider(
        responses=[
            json.dumps({"query_type": "out_of_scope", "reasoning": "Cooking recipe request"}),
        ]
    )
    graph = build_rag_graph(llm=llm, retriever=retriever, db=None, checkpointer=MemorySaver())  # type: ignore[arg-type]

    result = graph.invoke(
        _base_turn_state("Give me a pasta carbonara recipe"),
        config={"configurable": {"thread_id": str(uuid.uuid4())}},
    )

    assert result["query_type"] == "out_of_scope"
    assert result["grounding_status"] == "out_of_scope"
    assert retriever.queries == []
    assert "demo/auth-service" in result["final_answer"]


def test_graph_regenerates_once_when_grounding_validator_catches_bad_citation() -> None:
    chunk = _sample_chunk()
    retriever = _FakeRetriever([[chunk]])
    llm = MockLLMProvider(
        responses=[
            json.dumps({"query_type": "code_lookup", "search_focus": "verify_token"}),
            json.dumps({"verdict": "relevant", "reason": "Matches verify_token."}),
            # First draft fabricates a citation path -> caught deterministically
            "Tokens are validated in [src/nonexistent.py:99-120].",
            json.dumps(
                {
                    "is_grounded": False,
                    "unsupported_claims": ["Cited nonexistent file"],
                    "feedback": "Cite [src/auth.py:10-22] instead.",
                }
            ),
            # Corrected draft cites real chunk
            "Tokens are validated by checking the `ok_` prefix in [src/auth.py:10-22].",
            json.dumps({"is_grounded": True, "unsupported_claims": [], "feedback": ""}),
        ]
    )
    graph = build_rag_graph(llm=llm, retriever=retriever, db=None, checkpointer=MemorySaver())  # type: ignore[arg-type]

    result = graph.invoke(
        _base_turn_state("Where are tokens validated?"),
        config={"configurable": {"thread_id": str(uuid.uuid4())}},
    )

    assert result["grounding_retries"] == 1
    assert result["grounding_status"] == "revised"
    assert "[src/auth.py:10-22]" in result["final_answer"]
    assert len(result["citations"]) == 1
    assert result["citations"][0]["file_path"] == "src/auth.py"


# ---------------------------------------------------------------------------
# 3. Live PostgreSQL + PostgresSaver + Qdrant + Chat API integration test
# ---------------------------------------------------------------------------


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "RepoMind Test",
            "GIT_AUTHOR_EMAIL": "test@repomind.local",
            "GIT_COMMITTER_NAME": "RepoMind Test",
            "GIT_COMMITTER_EMAIL": "test@repomind.local",
        },
    )


def test_chat_api_end_to_end_with_postgres_saver_checkpointing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    db_url = os.environ.get(
        "TEST_DATABASE_URL",
        os.environ.get(
            "DATABASE_URL",
            "postgresql+psycopg://repomind:repomind_dev_password@localhost:5433/repomind",
        ),
    )
    qdrant_url = os.environ.get("QDRANT_URL", "http://localhost:6333")
    test_collection = f"repomind_agent_test_{uuid.uuid4().hex[:8]}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("QDRANT_URL", qdrant_url)
    monkeypatch.setenv("QDRANT_COLLECTION", test_collection)

    engine = create_engine(db_url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        qdrant = QdrantClient(url=qdrant_url, timeout=5.0)
        qdrant.get_collections()
    except Exception:
        engine.dispose()
        pytest.skip("PostgreSQL or Qdrant not reachable for chat API integration test")

    SessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=db_url,
        qdrant_url=qdrant_url,
        qdrant_collection=test_collection,
        repos_storage_dir=str(tmp_path / "cloned"),
    )

    origin = tmp_path / "chat_origin"
    origin.mkdir(parents=True)
    _git(origin, "init", "-b", "main")
    (origin / "auth.py").write_text(
        "def verify_api_key(key: str) -> bool:\n"
        "    return key.startswith('rm_live_')\n",
        encoding="utf-8",
    )
    _git(origin, "add", ".")
    _git(origin, "commit", "-m", "init auth")

    embedder = HashEmbeddingService(dimension=settings.embedding_dimension)
    pipeline = IndexingPipeline(
        settings=settings,
        embedding_service=embedder,
        qdrant_client=qdrant,
        allow_local_origin=True,
    )

    repo_id = uuid.uuid4()
    pool = ConnectionPool(
        conninfo=settings.psycopg_database_url,
        max_size=4,
        open=True,
        kwargs={"autocommit": True, "prepare_threshold": 0},
    )
    try:
        saver = PostgresSaver(pool)
        saver.setup()

        with SessionLocal() as db:
            repo = Repository(id=repo_id, url=str(origin), name="test/chat-repo", status="pending")
            job = IndexingJob(
                id=uuid.uuid4(), repository_id=repo_id, job_type="full", status="queued"
            )
            db.add_all([repo, job])
            db.commit()
            res = pipeline.run_indexing_job(db, repo_id, job.id, force_full=True)
            assert res.status == "completed"

        retriever = HybridRetriever(
            semantic_retriever=SemanticRetriever(
                settings=settings, embedding_service=embedder, qdrant_client=qdrant
            ),
            keyword_retriever=KeywordRetriever(),
            reranker=LexicalOverlapReranker(),
        )
        llm = MockLLMProvider(
            responses=[
                # Turn 1
                json.dumps({"query_type": "code_lookup", "search_focus": "verify_api_key"}),
                json.dumps({"verdict": "relevant", "reason": "Shows verify_api_key."}),
                "`verify_api_key` checks for the `rm_live_` prefix in [auth.py:1-2].",
                json.dumps({"is_grounded": True, "unsupported_claims": [], "feedback": ""}),
                # Turn 2 follow-up
                json.dumps({"query_type": "explanation", "search_focus": "verify_api_key return"}),
                json.dumps({"verdict": "relevant", "reason": "Shows return type bool."}),
                "It returns a `bool` indicating whether the prefix matches [auth.py:1-2].",
                json.dumps({"is_grounded": True, "unsupported_claims": [], "feedback": ""}),
            ]
        )
        chat_service = ChatService(llm=llm, retriever=retriever, checkpointer=saver)

        app = create_app()

        def override_db():
            with SessionLocal() as s:
                yield s

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_chat_service] = lambda: chat_service

        with TestClient(app) as client:
            conv_resp = client.post(
                f"/api/repos/{repo_id}/conversations",
                json={"mode": "chat"},
            )
            assert conv_resp.status_code == 201
            conv_id = conv_resp.json()["id"]

            # Turn 1
            turn1 = client.post(
                f"/api/conversations/{conv_id}/messages",
                json={"content": "How does verify_api_key validate keys?"},
            )
            assert turn1.status_code == 200
            body1 = turn1.json()
            assert body1["conversation_title"] == "How does verify_api_key validate keys?"
            assert body1["assistant_message"]["metadata"]["grounding_status"] == "verified"
            assert body1["assistant_message"]["citations"][0]["file_path"] == "auth.py"

            # Turn 2 follow-up leverages PostgresSaver checkpointed history
            turn2 = client.post(
                f"/api/conversations/{conv_id}/messages",
                json={"content": "What type does it return?"},
            )
            assert turn2.status_code == 200
            # Verify Turn 2's classify prompt actually received Turn 1 history from PostgresSaver!
            turn2_classify_prompt = "\n".join(m.content for m in llm.calls[4])
            assert "How does verify_api_key validate keys?" in turn2_classify_prompt

            # Conversation history & list endpoints
            list_resp = client.get(f"/api/repos/{repo_id}/conversations?mode=chat")
            assert list_resp.status_code == 200
            assert list_resp.json()[0]["message_count"] == 4

            detail_resp = client.get(f"/api/conversations/{conv_id}")
            assert detail_resp.status_code == 200
            assert len(detail_resp.json()["messages"]) == 4

            # Delete conversation
            del_resp = client.delete(f"/api/conversations/{conv_id}")
            assert del_resp.status_code == 204
            assert client.get(f"/api/conversations/{conv_id}").status_code == 404
    finally:
        pool.close()
        with SessionLocal() as cleanup_db:
            repo = cleanup_db.get(Repository, repo_id)
            if repo is not None:
                cleanup_db.delete(repo)
            cleanup_db.commit()
        if qdrant.collection_exists(test_collection):
            qdrant.delete_collection(test_collection)
        engine.dispose()
