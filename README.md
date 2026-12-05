# Codebase Intelligence & Developer Copilot

A backend that indexes a Git repository at a **pinned commit** and answers questions about it
with **file/line citations that are checked against the indexed code**. It also produces a
static-analysis **impact view** (direct callers, inferred callers, tests) for a symbol or a diff.

**Status:** working backend for **Python and JavaScript/TypeScript** repositories plus a small React
web UI, run and evaluated locally. Not deployed.

## What it does

- Clones a public Git repo, pins the exact commit SHA, scans files safely (skips binaries,
  dependency folders, oversized files; redacts obvious secrets).
- Parses Python with `ast` and JavaScript/TypeScript with Tree-sitter into symbols (modules,
  classes, functions, methods, interfaces, types), imports, calls and inheritance. A file that
  fails to parse gets a bounded raw-text fallback marked `parse_error`.
- Chunks by syntax unit (function / class header / module header), storing path, symbol,
  line range, commit and content hash. Embeds chunks locally and stores them in PostgreSQL
  with pgvector.
- Retrieves with **symbol lookup + dense vectors + keyword search**, fused with
  Reciprocal Rank Fusion. The commit filter is applied inside the SQL query.
- Runs a LangGraph workflow: `authorize -> route -> retrieve -> expand -> synthesize -> verify -> respond`.
  The verifier checks that every `[path:Lstart-Lend]` citation lies inside an evidence chunk and flags
  path-like brackets that are not valid citations; one retry, then the answer is returned with a warning
  and unverified citations removed.
- Abstains when no symbol matches and the best dense similarity is below a threshold.
- Maps a unified diff (made against the indexed commit) to the symbols it changes, then lists their
  callers, related tests, and changed symbols that have callers but no known tests.
- Per-user rate limits on the expensive endpoints; a citation endpoint (`GET /v1/chunks/{id}`) that
  checks repository access before returning code.
- Works without any LLM (extractive mode), with a local Ollama model, or with the Anthropic API.

## Architecture

```mermaid
flowchart LR
  subgraph Ingestion
    A["Git snapshot at pinned SHA"] --> B["Safe file scan and secret redaction"]
    B --> C["Parsers: Python ast, Tree-sitter JS and TS"]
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
React 19 + TypeScript + Vite (web UI, `web/`),
Alembic, sentence-transformers `all-MiniLM-L6-v2` (CPU), Tree-sitter, LangGraph, optional Ollama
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
commit SHA and row counts when it finishes. Use the printed SHA in the commands below.

```powershell
python -m app.cli ask you@example.com 1 <commit_sha> "Where is resolve_redirects defined?"
python -m app.cli impact you@example.com 1 <commit_sha> resolve_redirects
python -m app.cli check-reproducible you@example.com 1 <commit_sha>
```

For a diff, make it against the indexed commit in a separate clone checked out at that SHA.
Use `--output` so the file is UTF-8 (the PowerShell `>` operator writes UTF-16):

```powershell
git diff --output=change.diff
python -m app.cli impact-diff you@example.com 1 <commit_sha> change.diff
```

Or run the API and use Swagger UI at http://127.0.0.1:8000/docs (click Authorize and paste the API key):

```powershell
uvicorn app.api.main:app --reload --reload-dir app
```

Optional local LLM: install Ollama, run `ollama pull llama3.2:3b`, and set
`LLM_PROVIDER=ollama` in `.env`. On a CPU-only laptop an answer took roughly 2.5 to 4.5 minutes
in the runs I observed.


## Web UI

A small React + TypeScript (Vite) app in `web/`: pick a repository and indexed commit, ask questions,
click a citation to open the cited code with the lines highlighted, and run symbol or diff impact.

```powershell
# terminal 1 (project root, virtual environment active)
uvicorn app.api.main:app --reload --reload-dir app
# terminal 2
cd web
npm install
npm run dev        # http://localhost:5173
```

Paste the API key from `python -m app.cli create-user` (or `python -m app.cli new-key <email>` if you lost
it). The key is kept in the browser tab's session storage. The API allows the dev origin through the
`CORS_ORIGINS` setting (default `http://localhost:5173,http://127.0.0.1:5173`). Answer text is rendered as
plain text, never as HTML. `npm test` runs 9 component and integration tests against a mocked API (jsdom);
there are no real-browser end-to-end tests yet. CI runs the Python tests and the web tests and build.



## API

| Method and path | Purpose |
|---|---|
| `GET /v1/repos` | Repositories the caller is a member of |
| `POST /v1/repos` | Register a repo and start indexing (returns `repository_id`, `job_id`) |
| `POST /v1/repos/{id}/index` | Index a specific commit |
| `GET /v1/jobs/{id}` | Indexing status |
| `GET /v1/repos/{id}/commits` | Indexed commits and status |
| `GET /v1/repos/{id}/symbols` | Browse symbols (filter by path, name, kind, language) |
| `POST /v1/chat` | Ask a question: answer, citations (with chunk ids), trace id |
| `GET /v1/chunks/{chunk_id}` | Code behind a citation (404 unless the caller can access the repo) |
| `POST /v1/impact` | Callers, tests and callees for a symbol |
| `POST /v1/impact/diff` | Changed symbols, callers, suggested tests and risk areas for a unified diff |
| `DELETE /v1/repos/{id}` | Owner-only deletion |
| `GET /health` | Health check |

Rate limits (per user, in memory, per process): chat 10 per minute, indexing 5 per 5 minutes,
impact 60 per minute. They are covered by unit tests, not load-tested.

## Data model

`users`, `repositories`, `repository_members`, `repository_commits`, `files`, `symbols`,
`relationships` (typed edges with a confidence score), `code_chunks` (text, metadata,
`vector(384)`, generated `tsvector`), `jobs`, `query_traces`, `answer_citations`.
Schema is in `migrations/versions/0001_init.py`. Embeddings store the model name.

## Evaluation

Retrieval is evaluated on two repositories, each at a pinned commit:

- `psf/requests` (Python) at `3c7baaa05ab4aa49cc819ce3a819d260de19c157`: 37 files, 844 symbols, 810 chunks, 2023 relationships.
- `sindresorhus/ky` (TypeScript) at `3541888878c4d303a8bc2ad61815f4e048f55a5d`: 98 files, 1112 symbols, 1036 chunks, 1372 relationships;
  all 98 files parsed, none fell back to `parse_error`.

Question sets:

| Set | Repo | Questions | Role |
|---|---|---|---|
| `golden_requests.json` | requests | 25 answerable + 5 unanswerable | development (where the test-demotion experiment was tried) |
| `golden_holdout.json` | requests | 14 answerable + 6 unanswerable | used to check experiments and to choose the abstention threshold and evidence size |
| `golden_test.json` | requests | 18 answerable + 5 unanswerable | written before it was first run, not used for tuning |
| `golden_ky.json` | ky | 15 answerable + 4 unanswerable | written before any retrieval change was made for ky (after one exploratory ky query) |

Metric: for each question the expected symbols are labelled; Recall@k is the fraction of expected
symbols found in the top-k distinct symbols; MRR@8 uses the first expected symbol. `pipeline_actual` is
the evidence that is actually sent to the LLM (up to 12 chunks). Labels were drafted with AI assistance
and checked only to exist in the index (the ky labels were also checked against the parsed source);
they were not independently audited.

Recall@12 / MRR@8:

| Mode | requests dev (25) | requests holdout (14) | requests frozen test (18) | ky (15) |
|---|---|---|---|---|
| dense only | 0.71 / 0.58 | 0.75 / 0.52 | 0.83 / 0.56 | 0.67 / 0.45 |
| keyword only | 0.89 / 0.51 | 0.89 / 0.68 | 0.94 / 0.36 | 0.90 / 0.39 |
| hybrid (symbol + dense + keyword, RRF) | 0.95 / 0.82 | 0.93 / 0.71 | 0.94 / 0.60 | 0.87 / 0.56 |
| pipeline_actual | 0.91 / 0.82 | 0.86 / 0.70 | 0.94 / 0.59 | 0.83 / 0.57 |

Abstention (unanswerable abstained / answerable wrongly abstained): dev 5/5 and 0/25, holdout 5/6 and 0/14,
frozen test 5/5 and 0/18, ky 3/4 and 0/15. Retrieval latency (embed + search + graph) on a CPU laptop:
p50 roughly 400 to 600 ms.

What the numbers support: hybrid retrieval beat dense-only on Recall@12 and MRR@8 on all four sets, and beat
keyword-only on MRR@8 on all four. On Recall@12, keyword-only matched or exceeded hybrid on ky (0.90 vs 0.87),
so hybrid's advantage is mostly in ranking. Each set is small and from one repository; one question moves
the ky numbers by several percentage points. Results on one language do not carry over to the other.

Reproducibility: `python -m app.cli check-reproducible ...` re-indexes a commit and compares a hash of
chunks, symbols and relationships, and a hash of the embeddings. For `requests` at the commit above,
both hashes were identical (checked twice on one machine).

Reproduce:

```powershell
python -m evaluation.run_eval <commit_sha> --golden evaluation/golden_test.json
python -m evaluation.run_eval <ky_commit_sha> --repo-id 2 --golden evaluation/golden_ky.json
```

Result files are in `evaluation/results_*.json`.

### Experiments that were not adopted

- **Plural/singular query terms** (query "timeouts" also searches "timeout"): tried after a weak ky result.
  It raised ky Recall@12 slightly (hybrid 0.87 to 0.90) but lowered ky MRR@8, and lowered the holdout set by
  about 0.07 (Recall@12) and 0.09 (MRR@8). Rejected using a threshold written down before the run; the
  results are kept in `evaluation/experiments/`.
- **Test-file demotion** (score x0.5 when the question does not mention tests): improved or matched hybrid
  on all four sets (for example ky Recall@12 0.93 vs 0.87), including the fresh ky set. It is **not enabled**
  in the pipeline yet.

## Limitations

- **Static analysis is approximate.** Calls are matched by name. Unique plain calls are treated as direct
  (confidence 0.9); attribute calls (`obj.method()`) are marked inferred (0.7); ambiguous names get 0.4; names
  with more than 5 candidates are skipped. Python and JS/TS symbols are never linked to each other.
  Dynamic dispatch, reflection and callbacks are invisible.
- **JS/TS support is partial.** Anonymous functions are not symbols, routes are not detected, and
  test discovery for JS/TS was not evaluated. Other languages are stored as raw text.
- **Citation checks verify the line range, not the claim.** A citation can be valid while the sentence it
  supports is wrong. A 3B local model made incorrect statements about call relationships in my runs, so treat
  generated prose as a lead, not as proof.
- Impact-type questions are weak for retrieval alone (callers often do not appear in the evidence); the
  `/v1/impact` endpoint is the more reliable path for callers.
- Graph expansion did not improve retrieval recall in my experiments.
- The abstention threshold (0.35) and evidence size (12 chunks, 5 per file) were chosen using the requests
  dev and holdout sets; one unanswerable question per repository was not caught.
- Diff impact was checked by hand on a small, comment-only change; multi-file diffs, renames and deletions
  are covered only by unit tests.
- Indexing uses FastAPI background tasks, not a durable queue. Rate limits are per process.
- No Docker image, no row-level security, no deployment, no real-browser end-to-end tests.

## Security decisions

- API keys are stored as SHA-256 hashes; the key is shown once.
- Every repository endpoint checks membership; non-members get 404, including when reading a citation chunk.
  The workflow checks access again before any retrieval and fails closed.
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
7. Index `sindresorhus/ky` and run the impact command for `raceWithTimeout` (TypeScript).
8. Open the web UI, ask a question and click a citation to show the cited code.

## Roadmap

- Enable and re-evaluate test-file demotion.
- A cross-encoder reranker for multi-function questions.
- Browser end-to-end tests, a tested container image, row-level security, deployment.