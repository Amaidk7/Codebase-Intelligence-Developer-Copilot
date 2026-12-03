# Codebase Intelligence & Developer Copilot

A backend that indexes a Git repository at a **pinned commit** and answers questions about it
with **file/line citations that are checked against the indexed code**. It also produces a
static-analysis **impact view** (direct callers, inferred callers, tests) for a symbol.

**Status:** working backend MVP for **Python repositories**, run and evaluated locally.
There is no web UI yet. Not deployed.

## What it does

- Clones a public Git repo, pins the exact commit SHA, scans files safely (skips binaries,
  dependency folders, oversized files; redacts obvious secrets).
- Parses Python with `ast` into symbols (modules, classes, functions, methods), imports,
  calls and HTTP route decorators. A file that fails to parse gets a bounded raw-text
  fallback marked `parse_error`.
- Chunks by syntax unit (function / class header / module header), storing path, symbol,
  line range, commit and content hash. Embeds chunks locally and stores them in PostgreSQL
  with pgvector.
- Retrieves with **symbol lookup + dense vectors + keyword search**, fused with
  Reciprocal Rank Fusion. The commit filter is applied inside the SQL query.
- Runs a LangGraph workflow: `authorize -> route -> retrieve -> expand -> synthesize -> verify -> respond`.
  The verifier checks that every `[path:Lstart-Lend]` citation lies inside an evidence chunk;
  one retry, then the answer is returned with a warning and unverified citations removed.
- Abstains when no symbol matches and the best dense similarity is below a threshold.
- Works without any LLM (extractive mode), with a local Ollama model, or with the Anthropic API.
- Maps a unified diff (made against the indexed commit) to the symbols it changes, then lists their callers,
  related tests, and changed symbols that have callers but no known tests.

## Architecture

```mermaid
flowchart LR
  subgraph Ingestion
    A["Git snapshot at pinned SHA"] --> B["Safe file scan and secret redaction"]
    B --> C["Python ast parser"]
    C --> D["Symbols and relationships"]
    C --> E["Semantic chunks"]
    E --> F["Embeddings (local model)"]
    D --> G[("PostgreSQL and pgvector")]
    F --> G
  end
  subgraph Query
    Q["Question"] --> AU["authorize"] --> R["route"] --> RT["hybrid retrieve and RRF"] --> EX["graph expand and select evidence"] --> SY["synthesize"] --> V["verify citations"] --> RS["respond"]
    V -- "invalid: retry once" --> SY
  end
  G --> RT
```

## Stack

Python 3.13 (3.11+), FastAPI, PostgreSQL + pgvector (Neon free tier works), SQLAlchemy (raw SQL),
Alembic, sentence-transformers `all-MiniLM-L6-v2` (CPU), LangGraph, optional Ollama
(`llama3.2:3b`) or Anthropic.

## Quick start (Windows PowerShell)

Prerequisites: Python 3.11+, Git, a PostgreSQL database with the `vector` extension
(for example a free Neon project; run `CREATE EXTENSION IF NOT EXISTS vector;` once).

```powershell
git clone https://github.com/Amaidk7/Codebase-Intelligence-Developer-Copilot.git
cd Codebase-Intelligence-Developer-Copilot
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -e ".[dev]"
copy .env.example .env        # then edit DATABASE_URL
alembic upgrade head
python -m app.cli create-user you@example.com     # prints an API key once
python -m app.cli index-repo you@example.com https://github.com/psf/requests --branch main
```

macOS/Linux: activate with `source .venv/bin/activate` and use `cp` instead of `copy`.

The first run downloads the embedding model (about 90 MB). Indexing prints the pinned
commit SHA and row counts when it finishes.

Ask a question or inspect impact from the CLI (use the SHA printed by indexing):

```powershell
python -m app.cli ask you@example.com 1 <commit_sha> "Where is resolve_redirects defined?"
python -m app.cli impact you@example.com 1 <commit_sha> resolve_redirects
```

Or run the API and use Swagger UI at http://127.0.0.1:8000/docs (click Authorize and paste the API key):

```powershell
uvicorn app.api.main:app --reload --reload-dir app
```

Optional local LLM: install Ollama, run `ollama pull llama3.2:3b`, and set
`LLM_PROVIDER=ollama` in `.env`. On a CPU-only laptop an answer took roughly 2.5 to 4.5 minutes
in the runs I observed.

## API

| Method and path | Purpose |
|---|---|
| `POST /v1/repos` | Register a repo and start indexing (returns `repository_id`, `job_id`) |
| `POST /v1/repos/{id}/index` | Index a specific commit |
| `GET /v1/jobs/{id}` | Indexing status |
| `GET /v1/repos/{id}/commits` | Indexed commits and status |
| `GET /v1/repos/{id}/symbols` | Browse symbols (filter by path, name, kind, language) |
| `POST /v1/chat` | Ask a question: answer, citations, trace id |
| `POST /v1/impact` | Callers, tests and callees for a symbol |
| `POST /v1/impact/diff` | Changed symbols, callers, suggested tests and risk areas for a unified diff made against the indexed commit |
| `DELETE /v1/repos/{id}` | Owner-only deletion |
| `GET /health` | Health check |

## Data model

`users`, `repositories`, `repository_members`, `repository_commits`, `files`, `symbols`,
`relationships` (typed edges with a confidence score), `code_chunks` (text, metadata,
`vector(384)`, generated `tsvector`), `jobs`, `query_traces`, `answer_citations`.
Schema is in `migrations/versions/0001_init.py`. Embeddings store the model name.

## Evaluation

Indexed commit: `psf/requests` at `3c7baaa05ab4aa49cc819ce3a819d260de19c157`
(37 files, 844 symbols, 810 chunks, 2023 relationships).

Three question sets (all on this one repository):

| Set | Questions | Role |
|---|---|---|
| `golden_requests.json` | 25 answerable + 5 unanswerable | development (also where the test-demotion experiment was tried) |
| `golden_holdout.json` | 14 answerable + 6 unanswerable | used to check the experiments and to choose the abstention threshold and evidence size |
| `golden_test.json` | 18 answerable + 5 unanswerable | written before it was first run and **not used for tuning** |

Metric: for each question the expected symbols are labelled; Recall@k is the fraction of
expected symbols found in the top-k distinct symbols; MRR@8 uses the first expected symbol.
`pipeline_actual` is the evidence that is actually sent to the LLM (up to 12 chunks).

Recall@12 / MRR@8:

| Mode | Dev (25) | Holdout (14) | Frozen test (18) |
|---|---|---|---|
| dense only | 0.71 / 0.58 | 0.75 / 0.52 | 0.83 / 0.56 |
| keyword only | 0.89 / 0.51 | 0.89 / 0.68 | 0.94 / 0.36 |
| hybrid (symbol + dense + keyword, RRF) | 0.95 / 0.82 | 0.93 / 0.71 | 0.94 / 0.60 |
| pipeline_actual | 0.91 / 0.82 | 0.86 / 0.70 | 0.94 / 0.59 |

Abstention (unanswerable abstained / answerable wrongly abstained):
dev 5/5 and 0/25, holdout 5/6 and 0/14, frozen test 5/5 and 0/18.
Retrieval latency (embed + search + graph) on a CPU laptop: p50 about 450 ms, p95 about 550 ms (frozen test).

What the numbers support: hybrid retrieval beat dense-only on Recall@12 and MRR@8 on all three
sets, and beat keyword-only on MRR@8 on all three. What they do not support: large claims.
Each set is small and from one repository, and one question is about 5 percentage points
on the frozen test set.

Reproduce:

```powershell
python -m evaluation.run_eval <commit_sha> --golden evaluation/golden_test.json
python -m evaluation.run_eval <commit_sha> --golden evaluation/golden_test.json --check-labels
```

Result files are in `evaluation/results_*.json`.

## Limitations

- **Python only.** JavaScript/TypeScript files are stored as raw-text chunks, not parsed.
- **Static analysis is approximate.** Calls are matched by name. Unique plain calls are
  treated as direct (confidence 0.9); attribute calls (`obj.method()`) are marked inferred (0.7);
  ambiguous names get 0.4; names with more than 5 candidates are skipped. Dynamic dispatch,
  reflection and callbacks are invisible.
- **Citation checks verify the line range, not the claim.** A citation can be valid while the
  sentence it supports is wrong. A 3B local model made incorrect statements about call
  relationships in my runs, so treat generated prose as a lead, not as proof.
- Impact-type questions are weak for retrieval alone (callers often do not appear in the
  evidence); the `/v1/impact` endpoint is the more reliable path for callers.
- Graph expansion did not improve retrieval recall in my experiments.
- The abstention threshold (0.35) and evidence size (12 chunks, 5 per file) were chosen using the
  dev and holdout sets. One unanswerable question (similarity 0.41) is not caught.
- Labels were drafted with AI assistance from knowledge of the library and verified only to exist
  in the index; they were not independently audited.
- Indexing uses FastAPI background tasks, not a durable queue. Re-indexing a commit replaces its rows;
  I have not tested bit-for-bit determinism.
- No rate limiting, no row-level security, no UI, no deployment.
- Diff impact was checked by hand on a small, comment-only change; multi-file diffs, renames and deletions are
  covered only by unit tests.

## Security decisions

- API keys are stored as SHA-256 hashes; the key is shown once.
- Every repository endpoint checks membership; non-members get 404. The workflow checks
  access again before any retrieval and fails closed.
- Only `https://` clone URLs; branch and SHA formats are validated; git runs without a shell and with hooks disabled.
- Repository code is never executed.
- Basic secret redaction before storing or embedding (same-line replacement so line numbers hold).
- Evidence is delimited and labelled untrusted in the prompt.
- Secrets live in `.env`, which is git-ignored.

## Demo (about 4 minutes)

1. Show the pinned SHA and row counts after indexing.
2. Ask "How are HTTP redirects handled?" and compare each cited range with the source file.
3. Ask "Where is resolve_redirects defined?" (symbol lookup).
4. Run the impact command for `resolve_redirects`; point out direct vs inferred vs tests and the limitations list.
5. Ask "How does the Kubernetes autoscaler decide how many pods to run?" and show the abstention.
6. Call `GET /v1/repos/1/commits` with a second user's key and show the 404.

## Next experiments / roadmap

- Test-file demotion (score x0.5 when the question does not mention tests): improved MRR on the
  dev and frozen sets, neutral on holdout. Not enabled; needs a fresh set.
- Tree-sitter for JS/TS.
- Cross-encoder reranker for multi-function questions.
- React UI, rate limiting, row-level security, container deployment.