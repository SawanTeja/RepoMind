"""Phase 3 tests: RRF fusion, FTS query builder, reranking, hybrid search, repo isolation, API."""

import os
import subprocess
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.models import IndexingJob, Repository
from app.db.session import get_db
from app.ingestion.embeddings import HashEmbeddingService
from app.ingestion.pipeline import IndexingPipeline
from app.main import create_app
from app.retrieval import HybridRetriever, RetrievedChunk, get_hybrid_retriever
from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.keyword import KeywordRetriever, build_or_tsquery_expression, extract_fts_terms
from app.retrieval.reranker import LexicalOverlapReranker
from app.retrieval.semantic import SemanticRetriever


def _make_chunk(
    *,
    file_path: str,
    symbol_name: str | None,
    content: str,
    semantic_score: float | None = None,
    semantic_rank: int | None = None,
    keyword_score: float | None = None,
    keyword_rank: int | None = None,
    chunk_id: uuid.UUID | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id or uuid.uuid4(),
        repository_id=uuid.uuid4(),
        file_path=file_path,
        language="python",
        symbol_name=symbol_name,
        symbol_type="function",
        parent_symbol=None,
        start_line=1,
        end_line=10,
        content=content,
        semantic_score=semantic_score,
        semantic_rank=semantic_rank,
        keyword_score=keyword_score,
        keyword_rank=keyword_rank,
    )


# ---------------------------------------------------------------------------
# 1. RRF fusion, FTS tokenization, and reranker unit tests
# ---------------------------------------------------------------------------


def test_reciprocal_rank_fusion_deduplicates_and_boosts_dual_matches() -> None:
    shared_id = uuid.uuid4()
    sem_only_id = uuid.uuid4()
    kw_only_id = uuid.uuid4()

    sem_list = [
        _make_chunk(
            chunk_id=sem_only_id,
            file_path="a.py",
            symbol_name="alpha",
            content="def alpha(): pass",
            semantic_score=0.91,
            semantic_rank=1,
        ),
        _make_chunk(
            chunk_id=shared_id,
            file_path="b.py",
            symbol_name="beta",
            content="def beta(): pass",
            semantic_score=0.82,
            semantic_rank=2,
        ),
    ]
    kw_list = [
        _make_chunk(
            chunk_id=shared_id,
            file_path="b.py",
            symbol_name="beta",
            content="def beta(): pass",
            keyword_score=0.75,
            keyword_rank=1,
        ),
        _make_chunk(
            chunk_id=kw_only_id,
            file_path="c.py",
            symbol_name="gamma",
            content="def gamma(): pass",
            keyword_score=0.40,
            keyword_rank=2,
        ),
    ]

    fused = reciprocal_rank_fusion(sem_list, kw_list, k=60, limit=10)
    assert len(fused) == 3
    # Dual-matched chunk ranks #1 with combined score 1/(60+2) + 1/(60+1).
    assert fused[0].chunk_id == shared_id
    assert fused[0].semantic_rank == 2
    assert fused[0].keyword_rank == 1
    expected_rrf = (1.0 / 62) + (1.0 / 61)
    assert fused[0].rrf_score == pytest.approx(expected_rrf, rel=1e-6)


def test_extract_fts_terms_strips_stopwords_expands_identifiers_and_sanitizes() -> None:
    terms = extract_fts_terms("How does verifyJwtToken & (auth_middleware) handle 'expiry'?!:")
    assert "how" not in terms
    assert "does" not in terms
    assert "verifyjwttoken" in terms
    assert "verify" in terms
    assert "jwt" in terms
    assert "token" in terms
    assert "auth_middleware" in terms
    assert "expiry" in terms

    expr = build_or_tsquery_expression(terms)
    for unsafe_char in ("&", "!", "'", "(", ")", ":"):
        assert unsafe_char not in expr


def test_reranker_promotes_relevant_chunk_and_applies_min_score() -> None:
    reranker = LexicalOverlapReranker()
    noisy = _make_chunk(
        file_path="ui/colors.py",
        symbol_name="get_palette",
        content="return ['#fff', '#000']",
    )
    target = _make_chunk(
        file_path="auth/jwt_validator.py",
        symbol_name="validate_jwt_expiry",
        content="def validate_jwt_expiry(token): return check_expiration(token)",
    )

    ranked = reranker.rerank(
        "validate jwt expiry token",
        [noisy, target],
        top_k=2,
        min_score=0.25,
    )
    assert len(ranked) == 1
    assert ranked[0].chunk_id == target.chunk_id
    assert ranked[0].rerank_score is not None and ranked[0].rerank_score >= 0.75


# ---------------------------------------------------------------------------
# 2. Live PostgreSQL + Qdrant hybrid retrieval, repo isolation & search API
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


def _init_repo(repo_dir: Path, files: dict[str, str]) -> None:
    repo_dir.mkdir(parents=True)
    _git(repo_dir, "init", "-b", "main")
    for rel_path, content in files.items():
        full = repo_dir / rel_path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content, encoding="utf-8")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "init")


@pytest.fixture
def indexed_two_repos(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Index two isolated fixture repos into real PostgreSQL and an isolated Qdrant collection."""
    db_url = os.environ.get(
        "TEST_DATABASE_URL",
        os.environ.get(
            "DATABASE_URL",
            "postgresql+psycopg://repomind:repomind_dev_password@localhost:5433/repomind",
        ),
    )
    qdrant_url = os.environ.get("QDRANT_URL", "http://localhost:6333")
    test_collection = f"repomind_retrieval_test_{uuid.uuid4().hex[:8]}"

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
        pytest.skip("PostgreSQL or Qdrant not reachable for retrieval integration test")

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
    embedder = HashEmbeddingService(dimension=settings.embedding_dimension)
    pipeline = IndexingPipeline(
        settings=settings,
        embedding_service=embedder,
        qdrant_client=qdrant,
        allow_local_origin=True,
    )

    repo_a_dir = tmp_path / "origin_a"
    _init_repo(
        repo_a_dir,
        {
            "src/auth/hmac_signer.py": (
                "import hmac\n\n"
                "def verify_hmac_signature("
                "payload: bytes, signature: str, secret: bytes) -> bool:\n"
                "    expected = hmac.new(secret, payload, 'sha256').hexdigest()\n"
                "    return hmac.compare_digest(expected, signature)\n"
            ),
            "src/billing/invoice.py": (
                "def calculate_invoice_tax(subtotal_cents: int, rate: float) -> int:\n"
                "    return round(subtotal_cents * rate)\n"
            ),
            "docs/architecture.md": (
                "# Auth Architecture\n\n"
                "Requests are signed with HMAC SHA-256 and verified before reaching handlers.\n"
            ),
        },
    )

    repo_b_dir = tmp_path / "origin_b"
    _init_repo(
        repo_b_dir,
        {
            "src/auth/hmac_signer.py": (
                "def verify_hmac_signature_repo_b() -> str:\n"
                "    return 'repo_b_secret_marker'\n"
            ),
        },
    )

    repo_a_id = uuid.uuid4()
    repo_b_id = uuid.uuid4()
    with SessionLocal() as db:
        for rid, path, name in (
            (repo_a_id, repo_a_dir, "test/repo-a"),
            (repo_b_id, repo_b_dir, "test/repo-b"),
        ):
            repo = Repository(id=rid, url=str(path), name=name, status="pending")
            job = IndexingJob(id=uuid.uuid4(), repository_id=rid, job_type="full", status="queued")
            db.add_all([repo, job])
            db.commit()
            res = pipeline.run_indexing_job(db, rid, job.id, force_full=True)
            assert res.status == "completed"

    retriever = HybridRetriever(
        semantic_retriever=SemanticRetriever(
            settings=settings,
            embedding_service=embedder,
            qdrant_client=qdrant,
        ),
        keyword_retriever=KeywordRetriever(),
        reranker=LexicalOverlapReranker(),
    )

    try:
        yield SessionLocal, retriever, repo_a_id, repo_b_id
    finally:
        with SessionLocal() as cleanup_db:
            for rid in (repo_a_id, repo_b_id):
                repo = cleanup_db.get(Repository, rid)
                if repo is not None:
                    cleanup_db.delete(repo)
            cleanup_db.commit()
        if qdrant.collection_exists(test_collection):
            qdrant.delete_collection(test_collection)
        engine.dispose()


def test_hybrid_retrieval_repo_isolation_exact_symbol_and_filters(indexed_two_repos) -> None:
    SessionLocal, retriever, repo_a_id, _repo_b_id = indexed_two_repos

    with SessionLocal() as db:
        # Hybrid query targeting exact function identifier in repo_a
        result = retriever.retrieve(
            db,
            repo_a_id,
            "How does verify_hmac_signature check the SHA-256 digest?",
            mode="hybrid",
            top_k=5,
            use_reranker=True,
        )
        assert result.reranked is True
        assert result.semantic_candidates > 0
        assert result.keyword_candidates > 0
        assert len(result.chunks) >= 1
        assert result.chunks[0].file_path == "src/auth/hmac_signer.py"
        assert result.chunks[0].symbol_name == "verify_hmac_signature"

        # Strict tenant/repository isolation: no repo_b chunks ever leak
        assert all(c.repository_id == repo_a_id for c in result.chunks)
        assert all("repo_b_secret_marker" not in c.content for c in result.chunks)

        # Language & file_path_prefix filtering
        md_only = retriever.retrieve(
            db,
            repo_a_id,
            "HMAC architecture",
            mode="hybrid",
            language="markdown",
            top_k=5,
        )
        assert len(md_only.chunks) == 1
        assert md_only.chunks[0].file_path == "docs/architecture.md"

        billing_only = retriever.retrieve(
            db,
            repo_a_id,
            "tax invoice",
            mode="hybrid",
            file_path_prefix="src/billing/",
            top_k=5,
        )
        assert len(billing_only.chunks) == 1
        assert billing_only.chunks[0].symbol_name == "calculate_invoice_tax"


def test_search_api_endpoint_returns_ranked_results_and_404_for_missing_repo(
    indexed_two_repos,
) -> None:
    SessionLocal, retriever, repo_a_id, _repo_b_id = indexed_two_repos

    app = create_app()

    def override_db():
        with SessionLocal() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_hybrid_retriever] = lambda: retriever

    with TestClient(app) as client:
        missing = client.post(
            f"/api/repos/{uuid.uuid4()}/search",
            json={"query": "anything"},
        )
        assert missing.status_code == 404

        resp = client.post(
            f"/api/repos/{repo_a_id}/search",
            json={
                "query": "verify_hmac_signature compare_digest",
                "mode": "hybrid",
                "top_k": 3,
                "use_reranker": True,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["mode"] == "hybrid"
        assert body["reranked"] is True
        assert body["results"][0]["file_path"] == "src/auth/hmac_signer.py"
        assert body["results"][0]["symbol_name"] == "verify_hmac_signature"
        assert body["results"][0]["rerank_score"] is not None
