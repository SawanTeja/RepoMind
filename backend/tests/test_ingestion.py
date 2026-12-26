"""Phase 2 tests: URL security, filtering, Tree-sitter AST, incremental indexing, and API."""

import os
import subprocess
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.api.repositories import get_indexing_dispatcher
from app.core.config import Settings
from app.core.exceptions import ValidationError
from app.db.models import CodeChunk, IndexingJob, RepoFile, Repository
from app.db.session import get_db
from app.ingestion.embeddings import HashEmbeddingService
from app.ingestion.filters import discover_repository_files
from app.ingestion.parser import parse_file_to_chunks, split_code_identifiers
from app.ingestion.pipeline import IndexingPipeline
from app.ingestion.validator import ensure_safe_subpath, validate_github_url
from app.main import create_app

# ---------------------------------------------------------------------------
# 1. URL validation & path safety tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_url", "expected_url", "expected_name"),
    [
        (
            "https://github.com/fastapi/fastapi",
            "https://github.com/fastapi/fastapi",
            "fastapi/fastapi",
        ),
        (
            "https://github.com/langchain-ai/langgraph.git",
            "https://github.com/langchain-ai/langgraph",
            "langchain-ai/langgraph",
        ),
        (
            "  https://www.github.com/pallets/flask/  ",
            "https://github.com/pallets/flask",
            "pallets/flask",
        ),
    ],
)
def test_validate_github_url_accepts_valid_urls(
    raw_url: str, expected_url: str, expected_name: str
) -> None:
    parsed = validate_github_url(raw_url)
    assert parsed.canonical_url == expected_url
    assert parsed.full_name == expected_name


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://github.com/owner/repo",
        "file:///etc/passwd",
        "ssh://git@github.com/owner/repo.git",
        "git@github.com:owner/repo.git",
        "https://gitlab.com/owner/repo",
        "https://user:token@github.com/owner/repo",
        "https://github.com:443/owner/repo",
        "https://github.com/owner/repo?foo=bar",
        "https://github.com/owner/repo#readme",
        "https://github.com/owner/repo/tree/main",
        "https://github.com/owner/--upload-pack=evil",
        "https://github.com/owner/repo;rm -rf /",
        "https://github.com/owner/$(whoami)",
        "https://github.com/owner/..",
        "https://github.com/-badowner/repo",
    ],
)
def test_validate_github_url_rejects_unsafe_or_invalid_urls(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        validate_github_url(bad_url)


def test_ensure_safe_subpath_blocks_traversal_and_symlinks(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    safe_file = repo_root / "app.py"
    safe_file.write_text("print('ok')\n", encoding="utf-8")

    outside = tmp_path / "secret.txt"
    outside.write_text("top secret", encoding="utf-8")
    symlink = repo_root / "link.py"
    symlink.symlink_to(outside)

    assert ensure_safe_subpath(repo_root, "app.py") == safe_file.resolve()

    with pytest.raises(ValidationError):
        ensure_safe_subpath(repo_root, "../secret.txt")
    with pytest.raises(ValidationError):
        ensure_safe_subpath(repo_root, "/etc/passwd")
    with pytest.raises(ValidationError):
        ensure_safe_subpath(repo_root, "link.py")


# ---------------------------------------------------------------------------
# 2. File discovery & filtering tests
# ---------------------------------------------------------------------------


def test_discover_repository_files_filters_noise_binaries_and_symlinks(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("[core]", encoding="utf-8")
    (tmp_path / "node_modules" / "pkg").mkdir(parents=True)
    (tmp_path / "node_modules" / "pkg" / "index.js").write_text("export {};", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "mod.pyc").write_bytes(b"\x00\x01\x02")
    (tmp_path / "package-lock.json").write_text("{}", encoding="utf-8")
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    (tmp_path / "binary.py").write_bytes(b"def x():\x00\x01\x02")
    (tmp_path / "huge.py").write_text("x = 1\n" * 500, encoding="utf-8")

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("def run():\n    return 42\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Demo\n\nHello.\n", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    (tmp_path / "link.py").symlink_to(tmp_path / "src" / "main.py")

    files = discover_repository_files(tmp_path, max_file_size_bytes=200, max_repo_files=100)
    paths = [f.relative_path for f in files]

    assert paths == ["Dockerfile", "README.md", "src/main.py"]
    by_path = {f.relative_path: f for f in files}
    assert by_path["src/main.py"].language == "python"
    assert by_path["src/main.py"].line_count == 2
    assert len(by_path["src/main.py"].content_hash) == 64
    assert by_path["Dockerfile"].language == "dockerfile"


# ---------------------------------------------------------------------------
# 3. Tree-sitter AST parser & FTS identifier normalizer tests
# ---------------------------------------------------------------------------


def test_split_code_identifiers_handles_camel_snake_and_paths() -> None:
    expanded = split_code_identifiers("app/auth/getUserById_v2.py HTTPRequestHandler")
    for token in ("app", "auth", "get", "user", "by", "id", "v2", "http", "request", "handler"):
        assert token in expanded


def test_parse_python_extracts_decorated_functions_large_class_methods_and_lines() -> None:
    lines = [
        "import os",
        "",
        "@staticmethod",
        "def compute_total(items: list[int]) -> int:",
        "    return sum(items)",
        "",
        "class OrderProcessor:",
        '    """Handles orders."""',
        "",
        "    def validate_order(self, order_id: str) -> bool:",
    ]
    lines.extend([f"        step_{i} = {i}" for i in range(25)])
    lines.append("        return bool(order_id)")
    lines.append("")
    lines.append("    def submit_order(self, order_id: str) -> str:")
    lines.extend([f"        log_{i} = {i}" for i in range(25)])
    lines.append("        return order_id")
    source = "\n".join(lines) + "\n"

    chunks = parse_file_to_chunks("app/orders.py", "python", source)
    by_sym = {(c.symbol_type, c.parent_symbol, c.symbol_name): c for c in chunks}

    assert ("module", None, None) in by_sym
    assert ("function", None, "compute_total") in by_sym
    fn_chunk = by_sym[("function", None, "compute_total")]
    assert fn_chunk.start_line == 3  # Includes @staticmethod decorator
    assert fn_chunk.end_line == 5

    # Large class (>45 lines) is split into class header + method chunks with parent_symbol.
    assert ("class", None, "OrderProcessor") in by_sym
    assert ("method", "OrderProcessor", "validate_order") in by_sym
    assert ("method", "OrderProcessor", "submit_order") in by_sym


def test_parse_typescript_and_markdown_preserve_symbols_and_lines() -> None:
    ts_code = (
        "export interface RepoConfig {\n"
        "  name: string;\n"
        "}\n\n"
        "export function formatName(cfg: RepoConfig): string {\n"
        "  return cfg.name.trim();\n"
        "}\n\n"
        "export const buildUrl = (slug: string) => `https://github.com/${slug}`;\n"
    )
    ts_chunks = parse_file_to_chunks("src/config.ts", "typescript", ts_code)
    names = {(c.symbol_type, c.symbol_name) for c in ts_chunks}
    assert ("interface", "RepoConfig") in names
    assert ("function", "formatName") in names
    assert ("function", "buildUrl") in names

    md_text = "# Overview\nIntro line.\n\n## Setup\nRun docker compose.\n"
    md_chunks = parse_file_to_chunks("README.md", "markdown", md_text)
    assert [(c.symbol_name, c.start_line, c.end_line) for c in md_chunks] == [
        ("Overview", 1, 3),
        ("Setup", 4, 5),
    ]


# ---------------------------------------------------------------------------
# 4. Incremental indexing & API integration tests (PostgreSQL + Qdrant)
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


def _create_fixture_git_repo(origin_dir: Path) -> None:
    origin_dir.mkdir(parents=True)
    _git(origin_dir, "init", "-b", "main")
    (origin_dir / "app.py").write_text(
        "def authenticate_user(token: str) -> bool:\n    return token.startswith('rm_')\n",
        encoding="utf-8",
    )
    (origin_dir / "utils.py").write_text(
        "def format_slug(name: str) -> str:\n    return name.lower().strip()\n",
        encoding="utf-8",
    )
    (origin_dir / "README.md").write_text("# Fixture Repo\n\nInitial docs.\n", encoding="utf-8")
    _git(origin_dir, "add", ".")
    _git(origin_dir, "commit", "-m", "initial commit")


@pytest.fixture
def live_db_and_qdrant(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Provide real Postgres session and isolated Qdrant collection when Docker services run."""
    db_url = os.environ.get(
        "TEST_DATABASE_URL",
        os.environ.get(
            "DATABASE_URL",
            "postgresql+psycopg://repomind:repomind_dev_password@localhost:5433/repomind",
        ),
    )
    qdrant_url = os.environ.get("QDRANT_URL", "http://localhost:6333")
    test_collection = f"repomind_test_{uuid.uuid4().hex[:8]}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("QDRANT_URL", qdrant_url)
    monkeypatch.setenv("QDRANT_COLLECTION", test_collection)
    monkeypatch.setenv("REPOS_STORAGE_DIR", str(tmp_path / "repos"))

    engine = create_engine(db_url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        qdrant = QdrantClient(url=qdrant_url, timeout=5.0)
        qdrant.get_collections()
    except Exception:
        engine.dispose()
        pytest.skip("PostgreSQL or Qdrant not reachable for integration test")

    SessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=db_url,
        qdrant_url=qdrant_url,
        qdrant_collection=test_collection,
        repos_storage_dir=str(tmp_path / "repos"),
    )

    created_repo_ids: list[uuid.UUID] = []
    try:
        yield SessionLocal, qdrant, settings, created_repo_ids
    finally:
        with SessionLocal() as cleanup_db:
            for rid in created_repo_ids:
                repo = cleanup_db.get(Repository, rid)
                if repo is not None:
                    cleanup_db.delete(repo)
            cleanup_db.commit()
        if qdrant.collection_exists(test_collection):
            qdrant.delete_collection(test_collection)
        engine.dispose()


def test_incremental_indexing_pipeline_add_modify_delete_and_noop(
    live_db_and_qdrant, tmp_path: Path
) -> None:
    SessionLocal, qdrant, settings, created_repo_ids = live_db_and_qdrant

    origin_dir = tmp_path / "origin_repo"
    _create_fixture_git_repo(origin_dir)

    pipeline = IndexingPipeline(
        settings=settings,
        embedding_service=HashEmbeddingService(dimension=settings.embedding_dimension),
        qdrant_client=qdrant,
        allow_local_origin=True,
    )

    repo_id = uuid.uuid4()
    created_repo_ids.append(repo_id)

    with SessionLocal() as db:
        repo = Repository(
            id=repo_id,
            url=str(origin_dir),
            name="fixture/demo",
            status="pending",
        )
        job1 = IndexingJob(id=uuid.uuid4(), repository_id=repo_id, job_type="full", status="queued")
        db.add_all([repo, job1])
        db.commit()

        # 1. Initial full index
        result1 = pipeline.run_indexing_job(db, repo_id, job1.id, force_full=True)
        assert result1.status == "completed"
        assert result1.added_files == 3

        db.refresh(repo)
        assert repo.status == "ready"
        assert repo.file_count == 3
        assert repo.chunk_count >= 3
        assert repo.languages["python"] == 2
        assert repo.languages["markdown"] == 1

        app_chunk_ids_before = set(
            db.scalars(
                select(CodeChunk.id).where(
                    CodeChunk.repository_id == repo_id,
                    CodeChunk.file_path == "app.py",
                )
            )
        )
        assert app_chunk_ids_before

        qdrant_count_1 = qdrant.count(
            collection_name=settings.qdrant_collection,
            count_filter=qmodels.Filter(
                must=[
                    qmodels.FieldCondition(
                        key="repository_id", match=qmodels.MatchValue(value=str(repo_id))
                    )
                ]
            ),
            exact=True,
        ).count
        assert qdrant_count_1 == repo.chunk_count

        # 2. Incremental re-index with no changes -> fast no-op
        job2 = IndexingJob(
            id=uuid.uuid4(), repository_id=repo_id, job_type="incremental", status="queued"
        )
        db.add(job2)
        db.commit()
        result2 = pipeline.run_indexing_job(db, repo_id, job2.id, force_full=False)
        assert result2.status == "completed"
        assert result2.added_files == 0
        assert result2.modified_files == 0
        assert result2.deleted_files == 0
        assert result2.chunks_upserted == 0

        # 3. Modify utils.py, add service.py, delete README.md, leave app.py untouched
        (origin_dir / "utils.py").write_text(
            "def format_slug(name: str) -> str:\n    return name.lower().replace(' ', '-')\n",
            encoding="utf-8",
        )
        (origin_dir / "service.py").write_text(
            "class BillingService:\n"
            "    def charge(self, amount: int) -> int:\n"
            "        return amount\n",
            encoding="utf-8",
        )
        (origin_dir / "README.md").unlink()
        _git(origin_dir, "add", "-A")
        _git(origin_dir, "commit", "-m", "update utils, add service, remove readme")

        job3 = IndexingJob(
            id=uuid.uuid4(), repository_id=repo_id, job_type="incremental", status="queued"
        )
        db.add(job3)
        db.commit()
        result3 = pipeline.run_indexing_job(db, repo_id, job3.id, force_full=False)
        assert result3.status == "completed"
        assert result3.added_files == 1
        assert result3.modified_files == 1
        assert result3.deleted_files == 1

        db.refresh(repo)
        assert repo.file_count == 3
        indexed_paths = set(
            db.scalars(select(RepoFile.file_path).where(RepoFile.repository_id == repo_id))
        )
        assert indexed_paths == {"app.py", "utils.py", "service.py"}

        # Unchanged app.py kept its exact original chunk UUIDs (not re-indexed)
        app_chunk_ids_after = set(
            db.scalars(
                select(CodeChunk.id).where(
                    CodeChunk.repository_id == repo_id,
                    CodeChunk.file_path == "app.py",
                )
            )
        )
        assert app_chunk_ids_after == app_chunk_ids_before

        # Qdrant vector count stays in exact 1:1 parity with Postgres code_chunks
        qdrant_count_3 = qdrant.count(
            collection_name=settings.qdrant_collection,
            count_filter=qmodels.Filter(
                must=[
                    qmodels.FieldCondition(
                        key="repository_id", match=qmodels.MatchValue(value=str(repo_id))
                    )
                ]
            ),
            exact=True,
        ).count
        assert qdrant_count_3 == repo.chunk_count


def test_repository_api_crud_files_and_snippet(live_db_and_qdrant, tmp_path: Path) -> None:
    SessionLocal, qdrant, settings, created_repo_ids = live_db_and_qdrant

    origin_dir = tmp_path / "api_origin"
    _create_fixture_git_repo(origin_dir)

    dispatched: list[tuple[uuid.UUID, uuid.UUID, bool]] = []

    def fake_dispatcher(repo_id: uuid.UUID, job_id: uuid.UUID, *, force_full: bool = False) -> None:
        dispatched.append((repo_id, job_id, force_full))

    app = create_app()

    def override_get_db():
        with SessionLocal() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_indexing_dispatcher] = lambda: fake_dispatcher

    unique_slug = f"demo-{uuid.uuid4().hex[:8]}"
    repo_url = f"https://github.com/repomind-test/{unique_slug}"

    with TestClient(app) as client:
        # Invalid URL rejected with 422
        bad = client.post("/api/repos", json={"url": "file:///etc/passwd"})
        assert bad.status_code == 422

        # Connect valid GitHub URL -> 201 + queued background task
        created = client.post("/api/repos", json={"url": f"{repo_url}.git"})
        assert created.status_code == 201
        body = created.json()
        repo_id = uuid.UUID(body["id"])
        created_repo_ids.append(repo_id)
        assert body["url"] == repo_url
        assert body["name"] == f"repomind-test/{unique_slug}"
        assert body["status"] == "pending"
        assert len(dispatched) == 1

        # Duplicate URL rejected with 409
        dup = client.post("/api/repos", json={"url": repo_url})
        assert dup.status_code == 409

        # Populate files/chunks via pipeline against local fixture to test files & content endpoints
        with SessionLocal() as db:
            repo = db.get(Repository, repo_id)
            assert repo is not None
            repo.url = str(origin_dir)
            db.commit()
            pipeline = IndexingPipeline(
                settings=settings,
                embedding_service=HashEmbeddingService(dimension=settings.embedding_dimension),
                qdrant_client=qdrant,
                allow_local_origin=True,
            )
            pipeline.run_indexing_job(db, repo_id, dispatched[0][1], force_full=True)

        # Status endpoint reflects ready state
        status_resp = client.get(f"/api/repos/{repo_id}/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["status"] == "ready"
        assert status_resp.json()["file_count"] == 3

        # Files endpoint returns extracted Tree-sitter symbols
        files_resp = client.get(f"/api/repos/{repo_id}/files?language=python")
        assert files_resp.status_code == 200
        files_data = files_resp.json()
        assert files_data["total_files"] == 2
        app_entry = next(f for f in files_data["files"] if f["file_path"] == "app.py")
        assert any(s["symbol_name"] == "authenticate_user" for s in app_entry["symbols"])

        # Snippet endpoint returns exact line slice
        snippet_resp = client.get(
            f"/api/repos/{repo_id}/files/content",
            params={"path": "app.py", "start_line": 1, "end_line": 1},
        )
        assert snippet_resp.status_code == 200
        assert snippet_resp.json()["content"] == "def authenticate_user(token: str) -> bool:"

        # Trigger incremental reindex -> 202
        reindex_resp = client.post(f"/api/repos/{repo_id}/reindex")
        assert reindex_resp.status_code == 202
        assert reindex_resp.json()["job_type"] == "incremental"
        assert len(dispatched) == 2

        # Delete repository -> 204 and gone
        del_resp = client.delete(f"/api/repos/{repo_id}")
        assert del_resp.status_code == 204
        assert client.get(f"/api/repos/{repo_id}").status_code == 404
        created_repo_ids.remove(repo_id)
