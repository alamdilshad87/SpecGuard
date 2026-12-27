# SpecGuard

**Intelligent API analysis platform.** Upload an OpenAPI 3.x spec and SpecGuard will:

- **Generate documentation** with parameter tables, request/response examples and ready-to-run `curl` commands
- **Detect breaking changes** between two versions of a spec, classified as *breaking*, *warning* or *info*
- **Generate test cases** (positive, negative and edge cases) straight from the schema
- **Run those tests** against a live API and report pass/fail per case
- **Lint the spec** for structural problems such as undeclared path parameters and duplicate operationIds
- **Detect drift** between your source code and the spec: routes that are undocumented, or documented but not implemented
- **Answer questions** about the API, grounded in the spec and your code's docstrings, with cited sources

![Breaking change report](docs/screenshots/diff.png)

## Why

When an API changes, the question is always the same: *will this break my clients?* Reading a YAML diff doesn't answer it. SpecGuard compares two specs semantically and applies direction-aware rules. For example, a new **required request field** breaks existing clients, while a new **response field** doesn't. It then generates boundary and validation tests so you can check that the implementation actually honours the contract.

## Features

| Area | What it does |
|---|---|
| Parser | OpenAPI 3.0/3.1 in JSON or YAML, local `$ref` resolution (recursion-safe), path-level parameter merging, `allOf` flattening |
| Docs | Markdown grouped by tag, field tables with constraints, example payloads, `curl` snippets, downloadable from the UI |
| Diff | Removed operations/parameters/responses, type changes, new required params or fields, tightened `min`/`max`/`length` constraints, enum changes, content-type changes, deprecations |
| Test generation | Valid requests, missing required params/fields, wrong types, enum violations, min/max and length boundaries |
| Runner | Test runs are queued and executed by background workers (PostgreSQL `SKIP LOCKED` queue, crash recovery, retries); each case is sent over HTTP with timeouts and stored with status, timing and response excerpt |
| Lint | Undeclared or unused path params, path params not marked required, duplicate `operationId`s, missing or non-2xx-only responses, unresolvable `$ref`s, bodies on `GET`/`DELETE` |
| Drift detection | Scans uploaded source (files or a `.zip`) for FastAPI/Flask routes via Python's `ast`, Express-style JS/TS routes via regex, and ASP.NET Core controllers and minimal APIs via Roslyn, then matches them to spec operations by path shape (`/books/{book_id}` = `/books/{bookId}`) |
| C# scanner (.NET) | Separate .NET 10 service using Roslyn syntax trees: `[Route]`/`[Http*]`/`[AcceptVerbs]` attributes, `[controller]`/`[action]` tokens, `~/` overrides, route constraints, `MapGroup` prefixes, XML doc summaries |
| Q&A (RAG) | Operations and route docstrings are chunked and retrieved with BM25 keyword search, pgvector semantic search (local `bge-small` embeddings, HNSW index), or both fused with Reciprocal Rank Fusion; answers come from any OpenAI-compatible LLM with cited chunk ids, or an extractive answer when no LLM is configured |
| CI-friendly | `POST /analyze/diff` and `POST /analyze/lint` take raw specs, so they can gate a pipeline |

## Architecture

```
frontend/  React + TypeScript (Vite)          ──HTTP──▶  backend/  FastAPI  ──HTTP──▶  scanner-dotnet/  .NET 10
                                                                │                        Roslyn route scanner
                                                                │                        (.cs files from drift scans)
                                                     app/core/  parser → schema → docs
                                                                        ├─▶ lint
                                                                        ├─▶ diff
                                                                        ├─▶ testgen → runner
                                                                        └─▶ rag (BM25 + LLM)
                                                     app/core/  codescan ──┘  (routes + docstrings)
                                                                │
                                                        PostgreSQL (SQLAlchemy 2.0)
                                        projects · spec_versions · test_runs · code_scans
```

C# analysis lives in its own .NET service because Roslyn, the C# compiler platform, is the
right tool for reading C# code: it parses real syntax trees rather than guessing with regexes.
The Python backend sends it `.cs` files over HTTP and merges the routes it returns.

Everything downstream works on one normalized model (`app/core/parser.py`), so `$ref` handling and parameter merging live in a single place. The core modules have no web or database dependencies and are unit-tested on their own.

## Quick start

### With Docker

```bash
docker compose up --build
```

UI at http://localhost:5173, API docs (Swagger) at http://localhost:8000/docs.

### Local development

```bash
# Backend (needs PostgreSQL, or point it at SQLite)
cd backend
pip install -r requirements.txt -c constraints.txt
export SPECGUARD_DATABASE_URL=sqlite:///./specguard.db   # optional
python -m app.migrate                                    # create / upgrade the schema
uvicorn app.main:app --reload

# Worker, in a second terminal (runs queued test runs; without it they stay "queued")
cd backend
export SPECGUARD_DATABASE_URL=sqlite:///./specguard.db   # only if you set it for the API
python -m app.worker

# Frontend, in a third terminal
cd frontend
npm install
npm run dev
```

### Try it with the demo API

```bash
cd examples
uvicorn mock_bookstore:app --port 9000
```

Create a project, upload `examples/bookstore-v1.yaml` and `bookstore-v2.yaml`, then work through the tabs.

**Docs**: generated reference for the selected version (shown here for the 34-operation `examples/shop-api.yaml`).

![Generated docs](docs/screenshots/docs.png)

**Lint**: structural problems in a spec. `examples/inventory-draft.yaml` is a deliberately sloppy draft with 6 errors and 5 warnings.

![Lint report](docs/screenshots/lint.png)

**Tests**: run the 25 generated cases for v1 against `http://localhost:9000`. The run is queued and executed by a background worker; the UI polls until it finishes.

![Test run](docs/screenshots/tests.png)

**Breaking changes**: v1 → v2 reports 9 breaking changes (removed `DELETE`, new required `storeId`, `limit` max lowered, `bookId` type change, …).

**Code drift**: scan `examples/mock_bookstore.py` (FastAPI) or `examples/BookstoreApi/BooksController.cs` (ASP.NET Core, via the Roslyn scanner) against v2: the `DELETE` book route is undocumented and `GET /authors` is not implemented.

![Code drift report](docs/screenshots/drift.png)

**Ask**: questions answered from the spec and the latest code scan. A paraphrase with no words in common with the spec ("get rid of a title from the catalogue") still finds `DELETE /books/{bookId}` through semantic search.

![Question answering](docs/screenshots/ask.png)

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/projects` | Create a project |
| `GET` | `/projects` | List projects with their versions |
| `POST` | `/projects/{id}/versions` | Add a spec version (JSON: `label`, `content`) |
| `POST` | `/projects/{id}/versions/upload` | Add a spec version (multipart file) |
| `GET` | `/versions/{id}` | Version details and operations |
| `GET` | `/versions/{id}/docs` | Generated Markdown docs |
| `GET` | `/versions/{id}/tests` | Generated test cases |
| `POST` | `/versions/{id}/runs` | Queue a test run against `base_url`; returns `202` and a `Location` header |
| `GET` | `/runs/{id}` | Run status (`queued` / `running` / `succeeded` / `failed`) and results |
| `GET` | `/versions/{id}/runs` | Past runs |
| `GET` | `/diff?from={id}&to={id}` | Breaking-change report between two stored versions |
| `POST` | `/analyze/diff` | Stateless diff of two raw specs |
| `GET` | `/versions/{id}/lint` | Lint report for a stored version |
| `POST` | `/analyze/lint` | Stateless lint of a raw spec (JSON: `content`) |
| `POST` | `/versions/{id}/scans` | Scan source code for drift (multipart `files`: `.py`/`.js`/`.ts`/`.cs` files or a `.zip`) |
| `GET` | `/versions/{id}/scans` | Past scans |
| `POST` | `/versions/{id}/ask` | Ask a question (JSON: `question`, `k`, `use_llm`, `retrieval`: `bm25` / `vector` / `hybrid`) |

### Retrieval

`/ask` supports three retrieval modes via the `retrieval` field:

- `bm25`: keyword ranking; exact terms like `storeId` or `409` match well
- `vector` (default): semantic search over embeddings stored in PostgreSQL with pgvector (cosine
  distance, HNSW index); catches paraphrases such as "get rid of a title" → `DELETE /books/{bookId}`
- `hybrid`: both lists fused with Reciprocal Rank Fusion

The default was chosen by the evaluation below.

Embeddings come from `BAAI/bge-small-en-v1.5` (384 dims), run locally with fastembed/ONNX: no API
keys, and nothing leaves the machine. The Docker image includes the model. A version is embedded
on its first question and re-embedded only when its spec, latest code scan or the model changes.
Set `SPECGUARD_EMBEDDING_PROVIDER=none` to disable vector search; requests then fall back to BM25
and the response's `note` says so.

### Retrieval evaluation

`backend/evaluation/` holds 42 questions over a 34-operation e-commerce spec
(`examples/shop-api.yaml`). Each question names the operation that answers it; 14 use the spec's
own wording ("refund a payment") and 28 are paraphrases ("give the customer their money back").
The questions were written before any retrieval run.

```bash
cd backend && python -m evaluation.run --misses hybrid
```

Corpus: 34 operations · 42 questions · embedder `BAAI/bge-small-en-v1.5`

| Questions | Mode | Recall@1 | Recall@3 | Recall@5 | MRR |
|---|---|---|---|---|---|
| All (42) | bm25 | 52% | 62% | 62% | 0.58 |
| All (42) | vector | 74% | 90% | 90% | 0.81 |
| All (42) | hybrid | 62% | 83% | 88% | 0.73 |
| Keyword (14) | bm25 | 100% | 100% | 100% | 1.00 |
| Keyword (14) | vector | 93% | 100% | 100% | 0.96 |
| Keyword (14) | hybrid | 100% | 100% | 100% | 1.00 |
| Paraphrase (28) | bm25 | 29% | 43% | 43% | 0.36 |
| Paraphrase (28) | vector | 64% | 86% | 86% | 0.74 |
| Paraphrase (28) | hybrid | 43% | 75% | 82% | 0.60 |

What it shows:

- **Semantic search is what makes paraphrased questions work**: recall@5 goes from 43% (BM25) to
  86% (vector), and overall MRR from 0.58 to 0.81.
- **Plain RRF hybrid did not beat vector-only** (MRR 0.73). When BM25 is confidently wrong on a
  paraphrase, fusing by rank lets it push the right answer down. Hybrid only edges ahead on
  exact-wording questions (100% vs 93% recall@1), so `vector` is the default and `hybrid` stays
  available.
- 42 questions is a small set: differences of a question or two are noise. Weighting the fusion
  could help, but tuning weights on these same questions would overfit them; that needs a
  separate held-out set.

### Optional: LLM answers

`/ask` works offline by returning the best-matching excerpt. To have an LLM write the answer, point it
at any OpenAI-compatible chat completions API (a hosted provider or a local server such as Ollama):

```bash
export SPECGUARD_LLM_BASE_URL=http://localhost:11434/v1   # Ollama example
export SPECGUARD_LLM_MODEL=llama3.1
export SPECGUARD_LLM_API_KEY=...                           # if your provider needs one
```

If the call fails, the endpoint falls back to the extractive answer; `mode` in the response says which was used.

## Tests

```bash
cd backend && pytest                 # Python backend
cd scanner-dotnet && dotnet test     # .NET scanner (unit + WebApplicationFactory API tests)
```

The runner tests use an `httpx.MockTransport` implementation of the bookstore API, so the generated expectations are checked against a server that actually follows the spec. CI runs the backend tests, the .NET scanner tests and the frontend build on every push.

### Background test runs

`POST /versions/{id}/runs` only records a `queued` run and returns `202 Accepted`; a worker
process (`python -m app.worker`, the `worker` service in Compose) executes it. The UI polls
`GET /runs/{id}` until the run finishes.

The queue is the `test_runs` table itself. A worker claims the oldest queued run with
`SELECT … FOR UPDATE SKIP LOCKED`, so several workers can poll the same table without ever
taking the same job (`docker compose up --scale worker=3`), and no separate broker is needed.
If a worker dies mid-run, the job stays `running`; workers requeue jobs that have been running
for longer than `SPECGUARD_WORKER_STALE_AFTER_SECONDS` (default 600) and mark them `failed`
after `SPECGUARD_WORKER_MAX_ATTEMPTS` (default 3).

Trade-off: polling every `SPECGUARD_WORKER_POLL_SECONDS` (default 1) is simple and fine at this
scale; PostgreSQL `LISTEN/NOTIFY` or a dedicated broker would cut latency for high volumes.

### Database migrations

The schema is managed with Alembic (`backend/migrations/`). The Docker image runs
`python -m app.migrate` on start-up; databases created before migrations existed are
detected and stamped automatically. After changing a model:

```bash
cd backend
alembic revision --autogenerate -m "describe the change"   # review the generated file
python -m app.migrate
```

`tests/test_migrations.py` fails if the models and migrations drift apart. It runs on SQLite
locally and also against PostgreSQL when `SPECGUARD_TEST_POSTGRES_URL` is set (CI does this).

### C# scanner service

The scanner runs automatically with `docker compose up`. To run it on its own:

```bash
cd scanner-dotnet
dotnet run --project src/SpecGuard.Scanner.Api --urls http://localhost:8080
export SPECGUARD_CSHARP_SCANNER_URL=http://localhost:8080   # for a locally run backend
```

`POST /scan` takes `{"files": {"path/File.cs": "source"}}` and returns the routes it found; the
OpenAPI document is at `/openapi/v1.json`. If the backend has no scanner configured, `.cs` files in
a mixed upload are skipped with a warning in `report.warnings`.

## Known limitations

- **Stateful APIs**: generated tests run in spec order and some mutate data (e.g. `DELETE /books/1`), so a second run can fail tests that depend on that record. Use a resettable environment, or run only the `positive`/`negative` categories you need.
- Only local `$ref`s (`#/...`) are resolved, and Swagger 2.0 specs must be converted to OpenAPI 3 first.
- Response bodies are not yet validated against the response schema; tests check status codes.
- No authentication support in the runner yet (no auth headers or tokens).
- Drift detection matches routes, not request/response schemas, and only for the frameworks listed above.
- The C# scanner reads syntax only, so routes built from constants or at runtime aren't resolved; only string literals are.
- The retrieval evaluation is small (42 questions, one spec) and written by the project author; treat its numbers as indicative.

## Roadmap

- [ ] Response schema validation in the runner
- [ ] Auth configuration for test runs (API key, bearer token)
- [x] .NET service for C# source analysis (map controllers and minimal APIs to spec operations)
- [x] Q&A grounded in specs and source code (BM25 retrieval, optional LLM)
- [x] Hybrid retrieval with pgvector embeddings
- [x] Retrieval evaluation set (recall@k, MRR per mode)
- [ ] Weighted fusion tuned on a held-out question set
- [ ] GitHub Action that comments the breaking-change report on pull requests

## Tech stack

FastAPI · .NET 10 · Roslyn · SQLAlchemy 2.0 · Alembic · PostgreSQL · pgvector · fastembed (bge-small) · BM25 + RRF hybrid retrieval · OpenAI-compatible LLM API · httpx · Pydantic · pytest · React 18 · TypeScript · Vite · Docker · GitHub Actions
