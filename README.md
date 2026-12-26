# RepoMind — AI-Powered Codebase Assistant & Study Tool

RepoMind is a full-stack AI codebase intelligence and learning platform built with **FastAPI**, **React + TypeScript**, **LangGraph**, **Qdrant**, **PostgreSQL**, **Tree-sitter**, and **BGE embeddings & reranking**.

Connect any public GitHub repository to index its source code, ask grounded technical questions with exact file-and-line citations, and actively study the codebase through AI-generated architecture walkthroughs, file/symbol explainers, quizzes, flashcards, technical interview prep, and context-aware follow-up sessions.

---

## Core Capabilities

- **Safe GitHub Repository Integration & Incremental Indexing**
  - Strict HTTPS `github.com/<owner>/<repo>` URL validation and path-traversal / symlink protections.
  - Hardened shallow Git cloning (`--depth 1`, `core.hooksPath=/dev/null`, `core.symlinks=false`, `protocol.file.allow=never`, no shell invocation, never executes repository code).
  - Automatic exclusion of `.git`, `node_modules`, build/cache directories, lockfiles, binaries, and oversized files.
  - **Tree-sitter AST chunking** (Python, JavaScript, TypeScript, TSX, Go, Rust, Java, C, C++) + Markdown heading and overlapping fallback chunkers preserving exact 1-based line numbers and symbol hierarchies.
  - **SHA-256 incremental re-indexing**: skips unchanged files, re-indexes modified/added files, removes deleted chunks from both PostgreSQL and Qdrant, and short-circuits when `HEAD` commit SHA is unchanged.

- **Hybrid RAG Retrieval & BGE Reranking**
  - **Dense Semantic Search** via Qdrant + `BAAI/bge-small-en-v1.5` (configurable to `BAAI/bge-base-en-v1.5`) with BGE v1.5 retrieval query prefixes.
  - **Keyword Full-Text Search** via PostgreSQL `TSVECTOR` + `GIN` index (`'simple'` config + camelCase/snake_case identifier expansion + `ts_rank_cd`).
  - **Reciprocal Rank Fusion (RRF, `k=60`)** merging both candidate lists.
  - **Cross-Encoder Reranking** via `BAAI/bge-reranker-base` (ONNX Runtime via `fastembed`).

- **LangGraph Grounded Q&A Workflow**
  - Single, cleanly structured `StateGraph`: `classify_query` → `retrieve` → `evaluate_relevance` → conditional `rewrite_query` retry loop (max 2 retries) → `generate_answer` → `validate_grounding`.
  - Deterministic `[file_path:start-end]` citation bounds checking + LLM grounding verification with single corrective retry or safe invalid-citation stripping.
  - Explicit non-hallucinating abstention when the repository lacks relevant evidence, plus out-of-scope short-circuiting.
  - Durable multi-turn conversation memory via LangGraph's `PostgresSaver` checkpointer keyed by `conversation_id`.

- **Study Mode**
  - **Architecture Walkthrough:** Grounded summary, tech stack, directory guide, core components, data flow, entrypoints, and implementation highlights—cached per `(repository_id, commit_sha)`.
  - **Code Explorer & Explainers:** Browse indexed files and extracted AST symbols to inspect source lines and generate grounded overviews or implementation deep-dives.
  - **Quizzes:** Repository-grounded multiple-choice quizzes with difficulty controls, submission grading, explanations, and code citations.
  - **Flashcards:** Interactive flip-cards with code citations and persistent mastery tracking (`new`, `learning`, `mastered`).
  - **Technical Interview Prep:** Project-specific interview questions categorized by architecture, implementation, debugging, and tradeoffs with talking points and follow-up probes.
  - **Interactive Follow-Up Tutor:** Ask follow-up questions anchored to any architecture section, file, symbol, quiz question, flashcard, or interview prompt using the same LangGraph RAG workflow.

---

## System Architecture

```mermaid
flowchart TD
    UI["React + TypeScript + Tailwind UI (Nginx)"] -->|"/api/*"| API["FastAPI Backend"]

    subgraph Backend["FastAPI Modular Monolith"]
        API --> Ingest["Ingestion Pipeline (Safe Git + Tree-sitter + BGE Embedder)"]
        API --> Retrieval["Hybrid Retrieval (Qdrant + Postgres FTS + RRF + BGE Reranker)"]
        API --> Agent["LangGraph RAG Workflow (PostgresSaver)"]
        API --> Study["Study Mode Service (Architecture, Explainers, Quizzes, Flashcards, Interviews)"]
        Agent --> Retrieval
        Study --> Retrieval
        Study --> Agent
        Agent --> LLM["Configurable LLM Provider (Gemini / OpenAI / Mock)"]
        Study --> LLM
    end

    Ingest --> Qdrant["Qdrant Vector DB"]
    Retrieval --> Qdrant
    Ingest --> PG["PostgreSQL 16 (Metadata, FTS GIN, Study Data, Checkpoints)"]
    Retrieval --> PG
    Agent --> PG
    Study --> PG
```

### LangGraph Workflow

```mermaid
flowchart TD
    Start(["User Question"]) --> Classify["classify_query"]
    Classify -->|out_of_scope| OOS["handle_out_of_scope"]
    Classify -->|repo question| Retrieve["retrieve (Hybrid + BGE Reranker)"]
    Retrieve --> Eval["evaluate_relevance"]
    Eval -->|relevant| Generate["generate_answer"]
    Eval -->|insufficient & retries < 2| Rewrite["rewrite_query"]
    Rewrite --> Retrieve
    Eval -->|insufficient & retries >= 2| Insufficient["generate_insufficient (Safe Abstention)"]
    Generate --> Validate["validate_grounding"]
    Validate -->|valid or max grounding retries| Done(["Answer + Verified Citations + Trace"])
    Validate -->|invalid citations / unsupported claims| Generate
    OOS --> Done
    Insufficient --> Done
```

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 19, TypeScript, Vite, Tailwind CSS v4, Lucide Icons, `react-markdown`, Nginx |
| **Backend** | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, `psycopg` v3 |
| **AI & RAG** | LangGraph, `langgraph-checkpoint-postgres`, `fastembed` ONNX (`BAAI/bge-small-en-v1.5`, `BAAI/bge-reranker-base`), Qdrant, PostgreSQL FTS (`TSVECTOR` + `GIN`), configurable Gemini (`google-genai`) / OpenAI (`openai`) provider |
| **Code Parsing** | `tree-sitter` + `tree-sitter-language-pack` |
| **Infrastructure** | Docker, Docker Compose, PostgreSQL 16, Qdrant v1.13 |

---

## Quick Start (Docker Compose)

### 1. Configure Environment Variables

Copy `.env.example` to `.env` and add your **Gemini** or **OpenAI** API key:

```bash
cp .env.example .env
```

Edit `.env`:

```dotenv
# Choose "gemini" or "openai"
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_real_gemini_api_key
GEMINI_MODEL=gemini-2.5-flash

# Or for OpenAI:
# LLM_PROVIDER=openai
# OPENAI_API_KEY=your_real_openai_api_key
# OPENAI_MODEL=gpt-4o-mini
```

> **Port conflict tip:** If ports `5432` or `8000` are already in use on your machine, override `POSTGRES_HOST_PORT` or `BACKEND_HOST_PORT` in `.env` (for example `POSTGRES_HOST_PORT=5433`, `BACKEND_HOST_PORT=8001`). The Nginx frontend container proxies `/api/*` directly to `backend:8000` inside the Docker network automatically.

### 2. Build and Launch

```bash
docker compose up -d --build
```

- **Dashboard UI:** http://localhost:5173
- **Backend API Docs (Swagger):** http://localhost:8000/docs (or your configured `BACKEND_HOST_PORT`)
- **Health Check:** `GET http://localhost:5173/api/health`

> **Note:** On the first indexing/search run, the backend downloads the ONNX `BAAI/bge-small-en-v1.5` (~67 MB) and `BAAI/bge-reranker-base` (~1.1 GB) weights into the persistent `model_cache` Docker volume. Subsequent runs reuse the cached weights immediately.

---

## Local Development Setup

### Prerequisites
- Python 3.12 + [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+ & npm
- Docker (for PostgreSQL and Qdrant)

### 1. Start Databases

```bash
docker compose up -d postgres qdrant
```

### 2. Run Backend

```bash
cd backend
uv sync --python 3.12
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

### 3. Run Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 (Vite proxies `/api` requests to `http://localhost:8000`).

---

## Key Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `LLM_PROVIDER` | `gemini` | Active LLM adapter (`gemini`, `openai`, or `mock`) |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | `gemini-2.5-flash` | Google Gemini credentials & model |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | `gpt-4o-mini` | OpenAI credentials & model |
| `DATABASE_URL` | `postgresql+psycopg://...` | PostgreSQL connection URI |
| `QDRANT_URL` / `QDRANT_COLLECTION` | `http://localhost:6333` / `repomind_chunks` | Qdrant endpoint & collection name |
| `EMBEDDING_MODEL` / `EMBEDDING_DIMENSION` | `BAAI/bge-small-en-v1.5` / `384` | BGE embedding model (`BAAI/bge-base-en-v1.5` uses `768`) |
| `RERANKER_MODEL` | `BAAI/bge-reranker-base` | BGE cross-encoder reranker model |
| `MAX_FILE_SIZE_BYTES` / `MAX_REPO_FILES` | `524288` / `5000` | Safety guardrails during repository ingestion |

---

## API Overview

| Group | Endpoints |
| :--- | :--- |
| **System** | `GET /api/health` |
| **Repositories** | `POST /api/repos`, `GET /api/repos`, `GET /api/repos/{id}`, `GET /api/repos/{id}/status`, `POST /api/repos/{id}/reindex`, `DELETE /api/repos/{id}`, `GET /api/repos/{id}/files`, `GET /api/repos/{id}/files/content` |
| **Retrieval** | `POST /api/repos/{id}/search` (`hybrid`, `semantic`, `keyword` + optional reranker) |
| **Chat & Agent** | `POST / GET /api/repos/{id}/conversations`, `GET / DELETE /api/conversations/{id}`, `POST /api/conversations/{id}/messages` |
| **Study Mode** | `POST /api/repos/{id}/study/architecture`, `POST /api/repos/{id}/study/explain`, `POST / GET /api/repos/{id}/study/quizzes`, `POST /api/study/quizzes/{id}/submit`, `POST / GET /api/repos/{id}/study/flashcards`, `PATCH / DELETE /api/study/flashcards/{id}`, `POST / GET /api/repos/{id}/study/interviews`, `POST /api/repos/{id}/study/follow-up` |

---

## Testing & Quality Checks

### Backend Tests & Linting

```bash
cd backend
uv run ruff check app alembic tests
uv run pytest -v
```

Test coverage includes:
- `tests/test_health_and_config.py` — Settings, LLM provider factory, missing/placeholder key rejection, structured JSON repair retry, health endpoint.
- `tests/test_ingestion.py` — GitHub URL security/injection defenses, path-traversal/symlink checks, file filtering, Tree-sitter Python/TypeScript/Markdown parsing, real PostgreSQL + Qdrant incremental re-indexing (full → no-op → add/modify/delete), and Repository CRUD API.
- `tests/test_retrieval.py` — RRF math & deduplication, FTS identifier tokenization & query sanitization, reranker score floors, strict cross-repo isolation, language/path filters, and `/search` API.
- `tests/test_agent.py` — Deterministic citation bounds verification, all LangGraph workflow branches (direct match, query-rewrite retry, reranker-floor & max-retry abstention, out-of-scope short-circuit, grounding-validator regeneration), and real `PostgresSaver` multi-turn checkpointing.
- `tests/test_study.py` — Context bounding, commit-SHA architecture caching & invalidation, file/symbol/implementation explainers + 404 guards, quiz malformed-JSON repair & grading, flashcard mastery lifecycle, technical interview generation, and Study Mode follow-up Q&A.

### Frontend Typecheck & Build

```bash
cd frontend
npm run typecheck
npm run build
```

---

## Key Engineering Decisions

1. **ONNX Runtime (`fastembed`) for BGE Models:** Runs genuine `BAAI/bge-small-en-v1.5` and `BAAI/bge-reranker-base` weights without shipping multi-gigabyte PyTorch/CUDA Docker images.
2. **Code-Aware PostgreSQL FTS:** Uses PostgreSQL's `'simple'` text search config (avoiding English stemming corruption of code symbols) combined with camelCase/snake_case token expansion (`searchable_text`) and weight `A` boosts on `file_path` and `symbol_name`.
3. **1:1 Chunk ID Parity:** PostgreSQL `code_chunks.id` and Qdrant point IDs share the exact same UUID, making incremental updates and deletes deterministic with no separate mapping table.
4. **Content-Hash Incremental Indexing:** Comparing per-file SHA-256 digests against `repo_files` works reliably across `--depth 1` shallow clones and force-pushed branches.
5. **Post-Generation Grounding Before Delivery:** Chat responses are returned synchronously after deterministic citation bounds verification and LLM grounding validation complete, preventing unverified/hallucinated text from streaming to the UI.
6. **Pragmatic Single-User Portfolio Architecture:** Uses FastAPI `BackgroundTasks` + Postgres `indexing_jobs` tracking + per-repo locking instead of Celery/Redis or microservices, keeping deployment to four clean Docker Compose services.
