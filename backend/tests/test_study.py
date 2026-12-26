"""Phase 5 tests: StudyContextBuilder, architecture caching, explainers, quizzes, flashcards,
technical interview prep, and Study Mode follow-up Q&A.
"""

import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agent import ChatService, get_chat_service
from app.core.config import Settings
from app.db.models import IndexingJob, Repository
from app.db.session import get_db
from app.ingestion.embeddings import HashEmbeddingService
from app.ingestion.pipeline import IndexingPipeline
from app.llm import MockLLMProvider
from app.main import create_app
from app.retrieval import HybridRetriever
from app.retrieval.keyword import KeywordRetriever
from app.retrieval.reranker import LexicalOverlapReranker
from app.retrieval.semantic import SemanticRetriever
from app.study import StudyService, get_study_service
from app.study.context_builder import EvidenceChunk, format_evidence_blocks
from app.study.prompts import StudyCitationRef
from app.study.service import verify_study_citations

# ---------------------------------------------------------------------------
# 1. Citation verification & prompt budget unit tests
# ---------------------------------------------------------------------------


def test_verify_study_citations_filters_fabricated_paths_and_enriches_valid() -> None:
    evidence = [
        EvidenceChunk(
            chunk_id="chunk-1",
            file_path="app/auth.py",
            language="python",
            symbol_name="TokenValidator",
            symbol_type="class",
            parent_symbol=None,
            start_line=1,
            end_line=12,
            content="class TokenValidator:\n    def check(self, tok): return bool(tok)",
        )
    ]
    refs = [
        StudyCitationRef(file_path="app/auth.py", start_line=1, end_line=10),
        StudyCitationRef(file_path="app/does_not_exist.py", start_line=1, end_line=5),
        StudyCitationRef(file_path="app/auth.py", start_line=90, end_line=100),
    ]

    verified = verify_study_citations(refs, evidence)
    assert len(verified) == 1
    assert verified[0]["chunk_id"] == "chunk-1"
    assert verified[0]["file_path"] == "app/auth.py"
    assert verified[0]["symbol_name"] == "TokenValidator"


def test_format_evidence_blocks_respects_character_budget() -> None:
    chunks = [
        EvidenceChunk(
            chunk_id=f"c-{i}",
            file_path=f"app/mod_{i}.py",
            language="python",
            symbol_name=f"fn_{i}",
            symbol_type="function",
            parent_symbol=None,
            start_line=1,
            end_line=20,
            content="x = 1\n" * 100,
        )
        for i in range(6)
    ]
    formatted = format_evidence_blocks(chunks, max_total_chars=1200)
    assert "app/mod_0.py" in formatted
    assert len(formatted) <= 1300


# ---------------------------------------------------------------------------
# 2. Study Mode API integration tests (PostgreSQL + Qdrant)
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


@pytest.fixture
def indexed_study_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Index a realistic multi-file repository into real PostgreSQL and Qdrant."""
    db_url = os.environ.get(
        "TEST_DATABASE_URL",
        os.environ.get(
            "DATABASE_URL",
            "postgresql+psycopg://repomind:repomind_dev_password@localhost:5433/repomind",
        ),
    )
    qdrant_url = os.environ.get("QDRANT_URL", "http://localhost:6333")
    test_collection = f"repomind_study_test_{uuid.uuid4().hex[:8]}"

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
        pytest.skip("PostgreSQL or Qdrant not reachable for Study Mode integration test")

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

    origin = tmp_path / "study_origin"
    origin.mkdir(parents=True)
    _git(origin, "init", "-b", "main")
    (origin / "README.md").write_text(
        "# StudyApp\n\nA small FastAPI service with token validation and billing.\n",
        encoding="utf-8",
    )
    (origin / "app").mkdir()
    (origin / "app" / "main.py").write_text(
        "from app.auth import TokenValidator\n\n"
        "def create_service() -> TokenValidator:\n"
        "    return TokenValidator(prefix='sa_')\n",
        encoding="utf-8",
    )
    (origin / "app" / "auth.py").write_text(
        "class TokenValidator:\n"
        "    def __init__(self, prefix: str = 'sa_') -> None:\n"
        "        self.prefix = prefix\n\n"
        "    def is_valid(self, token: str) -> bool:\n"
        "        return token.startswith(self.prefix) and len(token) > len(self.prefix)\n",
        encoding="utf-8",
    )
    (origin / "app" / "billing.py").write_text(
        "def compute_discount(amount_cents: int, pct: float) -> int:\n"
        "    return max(0, amount_cents - round(amount_cents * pct))\n",
        encoding="utf-8",
    )
    _git(origin, "add", ".")
    _git(origin, "commit", "-m", "initial study fixture")

    embedder = HashEmbeddingService(dimension=settings.embedding_dimension)
    pipeline = IndexingPipeline(
        settings=settings,
        embedding_service=embedder,
        qdrant_client=qdrant,
        allow_local_origin=True,
    )
    retriever = HybridRetriever(
        semantic_retriever=SemanticRetriever(
            settings=settings, embedding_service=embedder, qdrant_client=qdrant
        ),
        keyword_retriever=KeywordRetriever(),
        reranker=LexicalOverlapReranker(),
    )

    repo_id = uuid.uuid4()
    with SessionLocal() as db:
        repo = Repository(id=repo_id, url=str(origin), name="demo/study-app", status="pending")
        job = IndexingJob(id=uuid.uuid4(), repository_id=repo_id, job_type="full", status="queued")
        db.add_all([repo, job])
        db.commit()
        res = pipeline.run_indexing_job(db, repo_id, job.id, force_full=True)
        assert res.status == "completed"

    try:
        yield SessionLocal, retriever, repo_id
    finally:
        with SessionLocal() as cleanup_db:
            repo = cleanup_db.get(Repository, repo_id)
            if repo is not None:
                cleanup_db.delete(repo)
            cleanup_db.commit()
        if qdrant.collection_exists(test_collection):
            qdrant.delete_collection(test_collection)
        engine.dispose()


def test_architecture_caching_invalidation_and_code_explainers(indexed_study_repo) -> None:
    SessionLocal, retriever, repo_id = indexed_study_repo

    arch_json = json.dumps(
        {
            "summary": "StudyApp provides prefix-based token validation and discount calculation.",
            "tech_stack": ["Python"],
            "directory_guide": ["app/ — core application modules", "README.md — project overview"],
            "components": [
                {
                    "name": "TokenValidator",
                    "purpose": "Validates prefixed tokens.",
                    "key_files": ["app/auth.py"],
                }
            ],
            "data_flow": "create_service instantiates TokenValidator from app/auth.py.",
            "key_entrypoints": ["app/main.py"],
            "implementation_highlights": ["Checks both prefix and non-empty token suffix."],
            "citations": [{"file_path": "app/auth.py", "start_line": 1, "end_line": 6}],
        }
    )
    explain_json = json.dumps(
        {
            "title": "TokenValidator",
            "overview": "Validates tokens by checking prefix and length.",
            "how_it_works": "Stores prefix in __init__ and verifies startswith + length.",
            "key_implementation_details": [
                {
                    "title": "Non-empty suffix guard",
                    "explanation": "Ensures a bare prefix without payload is rejected.",
                    "citation": {"file_path": "app/auth.py", "start_line": 5, "end_line": 6},
                }
            ],
            "dependencies_and_interactions": ["Instantiated by create_service in app/main.py."],
            "edge_cases_and_notes": ["Empty strings return False."],
            "citations": [{"file_path": "app/auth.py", "start_line": 1, "end_line": 6}],
        }
    )

    llm = MockLLMProvider(responses=[arch_json, arch_json, explain_json, explain_json])
    study_service = StudyService(llm=llm, retriever=retriever)

    app = create_app()

    def override_db():
        with SessionLocal() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_study_service] = lambda: study_service

    with TestClient(app) as client:
        # 1. First architecture request generates & caches
        r1 = client.post(f"/api/repos/{repo_id}/study/architecture")
        assert r1.status_code == 200
        body1 = r1.json()
        assert body1["cached"] is False
        assert body1["content"]["citations"][0]["file_path"] == "app/auth.py"
        assert len(llm.calls) == 1

        # 2. Second request serves from cache with zero new LLM calls
        r2 = client.post(f"/api/repos/{repo_id}/study/architecture")
        assert r2.status_code == 200
        assert r2.json()["cached"] is True
        assert r2.json()["id"] == body1["id"]
        assert len(llm.calls) == 1

        # 3. Changing repo commit_sha invalidates cache and regenerates
        with SessionLocal() as db:
            repo = db.get(Repository, repo_id)
            assert repo is not None
            repo.last_commit_sha = "newcommitsha1234567890"
            db.commit()

        r3 = client.post(f"/api/repos/{repo_id}/study/architecture")
        assert r3.status_code == 200
        assert r3.json()["cached"] is False
        assert r3.json()["commit_sha"] == "newcommitsha1234567890"
        assert len(llm.calls) == 2

        # 4. File & symbol explainers + implementation details
        exp_sym = client.post(
            f"/api/repos/{repo_id}/study/explain",
            json={"file_path": "app/auth.py", "symbol_name": "TokenValidator"},
        )
        assert exp_sym.status_code == 200
        assert exp_sym.json()["artifact_type"] == "symbol_explanation"
        assert exp_sym.json()["content"]["key_implementation_details"][0]["citation"] is not None

        exp_impl = client.post(
            f"/api/repos/{repo_id}/study/explain",
            json={"file_path": "app/auth.py", "focus": "implementation_details"},
        )
        assert exp_impl.status_code == 200
        assert exp_impl.json()["artifact_type"] == "implementation_details"

        # 5. Missing file or missing symbol returns 404
        assert (
            client.post(
                f"/api/repos/{repo_id}/study/explain",
                json={"file_path": "app/nope.py"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/repos/{repo_id}/study/explain",
                json={"file_path": "app/auth.py", "symbol_name": "MissingSymbol"},
            ).status_code
            == 404
        )


def test_quizzes_flashcards_interviews_and_study_follow_up(indexed_study_repo) -> None:
    SessionLocal, retriever, repo_id = indexed_study_repo

    quiz_json = json.dumps(
        {
            "title": "Auth & Billing Quiz",
            "questions": [
                {
                    "question": "What default prefix does TokenValidator require?",
                    "options": ["sa_", "rm_", "tok_", "api_"],
                    "correct_index": 0,
                    "explanation": "TokenValidator.__init__ defaults prefix to 'sa_'.",
                    "citations": [{"file_path": "app/auth.py", "start_line": 1, "end_line": 6}],
                },
                {
                    "question": "What prevents compute_discount from returning negative cents?",
                    "options": ["abs()", "max(0, ...)", "min(0, ...)", "if amount < 0"],
                    "correct_index": 1,
                    "explanation": "compute_discount clamps results using max(0, ...).",
                    "citations": [{"file_path": "app/billing.py", "start_line": 1, "end_line": 2}],
                },
            ],
        }
    )
    flashcards_json = json.dumps(
        {
            "cards": [
                {
                    "front": "How does TokenValidator.is_valid reject bare prefixes?",
                    "back": (
                        "It requires both token.startswith(self.prefix) "
                        "and len(token) > len(self.prefix)."
                    ),
                    "citations": [{"file_path": "app/auth.py", "start_line": 5, "end_line": 6}],
                },
                {
                    "front": "How does compute_discount round fractional discounts?",
                    "back": (
                        "It uses Python's built-in round(amount_cents * pct) before subtracting."
                    ),
                    "citations": [{"file_path": "app/billing.py", "start_line": 1, "end_line": 2}],
                },
            ]
        }
    )
    interviews_json = json.dumps(
        {
            "title": "StudyApp Technical Interview Prep",
            "questions": [
                {
                    "category": "implementation",
                    "difficulty": "mid",
                    "question": (
                        "Walk through how TokenValidator validates incoming tokens "
                        "and what edge cases remain."
                    ),
                    "why_it_matters": (
                        "Tests understanding of authentication invariants in your repo."
                    ),
                    "talking_points": [
                        "Checks prefix match with startswith(self.prefix).",
                        "Ensures non-empty suffix via len(token) > len(self.prefix).",
                        "Does not yet verify cryptographic signature or constant-time compare.",
                    ],
                    "follow_up_questions": ["How would you add HMAC verification?"],
                    "citations": [{"file_path": "app/auth.py", "start_line": 1, "end_line": 6}],
                },
                {
                    "category": "tradeoffs",
                    "difficulty": "junior",
                    "question": (
                        "Why does compute_discount operate on integer cents instead of floats?"
                    ),
                    "why_it_matters": "Highlights financial precision best practices.",
                    "talking_points": [
                        "Avoids binary floating-point drift when summing monetary amounts.",
                        "Clamps with max(0, ...) to guard against >100% discounts.",
                    ],
                    "follow_up_questions": ["How should banker's rounding behave for refunds?"],
                    "citations": [{"file_path": "app/billing.py", "start_line": 1, "end_line": 2}],
                },
            ],
        }
    )

    # First quiz call intentionally returns malformed JSON to exercise repair retry!
    study_llm = MockLLMProvider(
        responses=["{malformed json", quiz_json, flashcards_json, interviews_json]
    )
    study_service = StudyService(llm=study_llm, retriever=retriever)

    chat_llm = MockLLMProvider(
        responses=[
            json.dumps({"query_type": "explanation", "search_focus": "TokenValidator is_valid"}),
            json.dumps({"verdict": "relevant", "reason": "Shows TokenValidator.is_valid."}),
            (
                "If you pass `'sa_'` alone, `len(token) > len(self.prefix)` "
                "is False [app/auth.py:1-6]."
            ),
            json.dumps({"is_grounded": True, "unsupported_claims": [], "feedback": ""}),
        ]
    )
    chat_service = ChatService(llm=chat_llm, retriever=retriever, checkpointer=MemorySaver())

    app = create_app()

    def override_db():
        with SessionLocal() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_study_service] = lambda: study_service
    app.dependency_overrides[get_chat_service] = lambda: chat_service

    with TestClient(app) as client:
        # 1. Quiz generation (with malformed JSON repair) + listing + grading
        q_resp = client.post(
            f"/api/repos/{repo_id}/study/quizzes",
            json={"difficulty": "intermediate", "num_questions": 2},
        )
        assert q_resp.status_code == 201
        quiz = q_resp.json()
        assert len(quiz["questions"]) == 2
        assert quiz["questions"][0]["citations"][0]["file_path"] == "app/auth.py"

        list_q = client.get(f"/api/repos/{repo_id}/study/quizzes")
        assert list_q.status_code == 200
        assert len(list_q.json()) == 1

        grade_resp = client.post(
            f"/api/study/quizzes/{quiz['id']}/submit",
            json={"answers": {"q1": 0, "q2": 3}},
        )
        assert grade_resp.status_code == 200
        grade = grade_resp.json()
        assert grade["score"] == 1
        assert grade["total"] == 2
        assert grade["percentage"] == 50.0
        assert grade["results"][0]["is_correct"] is True
        assert grade["results"][1]["is_correct"] is False

        # 2. Flashcard generation + status transitions + filter + delete
        fc_resp = client.post(
            f"/api/repos/{repo_id}/study/flashcards",
            json={"count": 2},
        )
        assert fc_resp.status_code == 201
        cards = fc_resp.json()
        assert len(cards) == 2
        assert all(c["status"] == "new" for c in cards)

        patch_resp = client.patch(
            f"/api/study/flashcards/{cards[0]['id']}",
            json={"status": "mastered"},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["status"] == "mastered"

        mastered_list = client.get(f"/api/repos/{repo_id}/study/flashcards?status=mastered")
        assert mastered_list.status_code == 200
        assert len(mastered_list.json()) == 1

        del_fc = client.delete(f"/api/study/flashcards/{cards[1]['id']}")
        assert del_fc.status_code == 204

        # 3. Technical interview questions generation & list
        iv_resp = client.post(
            f"/api/repos/{repo_id}/study/interviews",
            json={"count": 2},
        )
        assert iv_resp.status_code == 201
        iv_data = iv_resp.json()
        assert len(iv_data["content"]["questions"]) == 2
        assert iv_data["content"]["questions"][0]["citations"][0]["file_path"] == "app/auth.py"

        iv_list = client.get(f"/api/repos/{repo_id}/study/interviews")
        assert iv_list.status_code == 200
        assert len(iv_list.json()) == 1

        # 4. Study Mode follow-up Q&A seeded with active study context
        follow_resp = client.post(
            f"/api/repos/{repo_id}/study/follow-up",
            json={
                "question": "What happens if someone passes just the prefix 'sa_'?",
                "study_context": {
                    "artifact_type": "symbol_explanation",
                    "title": "TokenValidator",
                    "file_path": "app/auth.py",
                    "symbol_name": "TokenValidator",
                },
            },
        )
        assert follow_resp.status_code == 200
        follow_body = follow_resp.json()
        assert follow_body["assistant_message"]["metadata"]["grounding_status"] == "verified"
        assert follow_body["assistant_message"]["citations"][0]["file_path"] == "app/auth.py"

        # Verify study conversation appears under mode=study filter
        study_convs = client.get(f"/api/repos/{repo_id}/conversations?mode=study")
        assert study_convs.status_code == 200
        assert len(study_convs.json()) == 1
        assert study_convs.json()[0]["study_context"]["symbol_name"] == "TokenValidator"
