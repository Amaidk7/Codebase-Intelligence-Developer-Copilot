"""initial schema"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE users (
  id SERIAL PRIMARY KEY,
  email TEXT UNIQUE NOT NULL,
  api_key_hash TEXT UNIQUE NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE repositories (
  id SERIAL PRIMARY KEY,
  owner_id INT NOT NULL REFERENCES users(id),
  remote_url TEXT NOT NULL,
  default_branch TEXT NOT NULL DEFAULT 'main',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE repository_members (
  repository_id INT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
  user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role TEXT NOT NULL DEFAULT 'owner',
  UNIQUE (repository_id, user_id)
);

CREATE TABLE repository_commits (
  id SERIAL PRIMARY KEY,
  repository_id INT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
  commit_sha TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'indexing',
  indexed_at TIMESTAMPTZ,
  embedding_model TEXT,
  UNIQUE (repository_id, commit_sha)
);

CREATE TABLE files (
  id SERIAL PRIMARY KEY,
  commit_id INT NOT NULL REFERENCES repository_commits(id) ON DELETE CASCADE,
  path TEXT NOT NULL,
  language TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  parse_status TEXT NOT NULL,
  UNIQUE (commit_id, path)
);

CREATE TABLE symbols (
  id SERIAL PRIMARY KEY,
  file_id INT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  commit_id INT NOT NULL REFERENCES repository_commits(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  qualified_name TEXT NOT NULL,
  kind TEXT NOT NULL,
  start_line INT NOT NULL,
  end_line INT NOT NULL,
  signature TEXT
);
CREATE INDEX ix_symbols_commit_qname ON symbols(commit_id, qualified_name);
CREATE INDEX ix_symbols_commit_name ON symbols(commit_id, name);

CREATE TABLE relationships (
  id SERIAL PRIMARY KEY,
  commit_id INT NOT NULL REFERENCES repository_commits(id) ON DELETE CASCADE,
  source_symbol_id INT NOT NULL REFERENCES symbols(id) ON DELETE CASCADE,
  target_symbol_id INT REFERENCES symbols(id) ON DELETE CASCADE,
  target_name TEXT NOT NULL,
  relation_type TEXT NOT NULL,
  confidence REAL NOT NULL
);
CREATE INDEX ix_rel_source ON relationships(source_symbol_id);
CREATE INDEX ix_rel_target ON relationships(target_symbol_id);

CREATE TABLE code_chunks (
  id SERIAL PRIMARY KEY,
  commit_id INT NOT NULL REFERENCES repository_commits(id) ON DELETE CASCADE,
  file_id INT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  symbol_id INT REFERENCES symbols(id) ON DELETE SET NULL,
  path TEXT NOT NULL,
  language TEXT NOT NULL,
  symbol TEXT,
  symbol_type TEXT,
  start_line INT NOT NULL,
  end_line INT NOT NULL,
  content_hash TEXT NOT NULL,
  chunk_text TEXT NOT NULL,
  search_text TEXT NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', search_text)) STORED,
  embedding vector(384) NOT NULL,
  embedding_model TEXT NOT NULL
);
CREATE INDEX ix_chunks_commit_path ON code_chunks(commit_id, path);
CREATE INDEX ix_chunks_tsv ON code_chunks USING GIN (tsv);
CREATE INDEX ix_chunks_embedding ON code_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE jobs (
  id SERIAL PRIMARY KEY,
  repository_id INT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
  kind TEXT NOT NULL DEFAULT 'index',
  status TEXT NOT NULL DEFAULT 'queued',
  stage TEXT NOT NULL DEFAULT 'queued',
  progress INT NOT NULL DEFAULT 0,
  errors JSONB NOT NULL DEFAULT '[]',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE query_traces (
  id SERIAL PRIMARY KEY,
  user_id INT NOT NULL REFERENCES users(id),
  repository_id INT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
  commit_sha TEXT NOT NULL,
  model TEXT NOT NULL,
  intent TEXT,
  latency_ms INT,
  citations_valid BOOLEAN,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE answer_citations (
  id SERIAL PRIMARY KEY,
  trace_id INT NOT NULL REFERENCES query_traces(id) ON DELETE CASCADE,
  chunk_id INT,
  start_line INT NOT NULL,
  end_line INT NOT NULL
);
"""


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute(
        "DROP TABLE IF EXISTS answer_citations, query_traces, jobs, code_chunks, "
        "relationships, symbols, files, repository_commits, repository_members, "
        "repositories, users CASCADE"
    )