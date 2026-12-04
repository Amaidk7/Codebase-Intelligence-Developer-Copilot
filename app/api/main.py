import logging
import time
import uuid

from contextlib import asynccontextmanager
from app.integrations.embeddings import get_embedder
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.security import get_current_user, require_repo
from app.db import get_session
from app.logging_setup import request_id_var, setup_logging
from app.services.graph import impact_for_symbol
from app.services.indexer import run_index_job
from app.services.workflow import run_copilot
from app.services.diff_impact import impact_for_diff
from app.api.ratelimit import chat_limit, impact_limit, index_limit
from app.services.access import check_access
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings

setup_logging()
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_embedder().warm_up()  # model server start pe hi load, pehle request pe nahi
    yield


app = FastAPI(title="Codebase Intelligence & Developer Copilot", version="0.1.0",
              lifespan=lifespan)


@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex
    token = request_id_var.set(rid)
    started = time.perf_counter()
    try:
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        log.info("request", extra={"ctx": {"path": request.url.path, "status": response.status_code,
                                           "latency_ms": int((time.perf_counter() - started) * 1000)}})
        return response
    finally:
        request_id_var.reset(token)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["X-API-Key", "Content-Type"],
    expose_headers=["Retry-After", "x-request-id"],
)


class RepoCreate(BaseModel):
    remote_url: str
    branch: str = "main"

    @field_validator("remote_url")
    @classmethod
    def https_only(cls, v: str) -> str:
        v = v.strip()
        if not v.startswith("https://"):
            raise ValueError("remote_url must start with https://")
        return v


class IndexRequest(BaseModel):
    commit_sha: str | None = None


class ChatRequest(BaseModel):
    repository_id: int
    commit_sha: str
    question: str = Field(min_length=3, max_length=2000)


class ImpactRequest(BaseModel):
    repository_id: int
    commit_sha: str
    symbol: str = Field(min_length=1, max_length=300)


class DiffImpactRequest(BaseModel):
    repository_id: int
    commit_sha: str
    diff: str = Field(min_length=1, max_length=300_000)


def _create_job(session: Session, repository_id: int) -> int:
    return session.execute(
        text("INSERT INTO jobs (repository_id) VALUES (:r) RETURNING id"), {"r": repository_id}
    ).scalar_one()


def _ready_commit_id(session: Session, repository_id: int, sha: str) -> int:
    row = session.execute(
        text("SELECT id FROM repository_commits "
             "WHERE repository_id = :r AND commit_sha = :s AND status = 'ready'"),
        {"r": repository_id, "s": sha},
    ).first()
    if not row:
        raise HTTPException(409, "Commit is not indexed or not ready")
    return row[0]


@app.get("/health")
def health():
    return {"status": "ok"}



@app.get("/v1/repos")
def list_repos(user: dict = Depends(get_current_user), session: Session = Depends(get_session)):
    rows = session.execute(
        text("SELECT r.id, r.remote_url, r.default_branch, r.created_at "
             "FROM repositories r JOIN repository_members m ON m.repository_id = r.id "
             "WHERE m.user_id = :u ORDER BY r.id"),
        {"u": user["id"]},
    ).mappings().all()
    return [dict(r) for r in rows]




@app.post("/v1/repos", status_code=202)
def register_repo(body: RepoCreate, tasks: BackgroundTasks,
                  user: dict = Depends(index_limit), session: Session = Depends(get_session)):
    repo_id = session.execute(
        text("INSERT INTO repositories (owner_id, remote_url, default_branch) "
             "VALUES (:u, :url, :b) RETURNING id"),
        {"u": user["id"], "url": body.remote_url, "b": body.branch},
    ).scalar_one()
    session.execute(
        text("INSERT INTO repository_members (repository_id, user_id, role) VALUES (:r, :u, 'owner')"),
        {"r": repo_id, "u": user["id"]},
    )
    job_id = _create_job(session, repo_id)
    session.commit()  # background task se pehle data save
    tasks.add_task(run_index_job, repo_id, job_id, None)
    return {"repository_id": repo_id, "job_id": job_id}


@app.post("/v1/repos/{repository_id}/index", status_code=202)
def start_index(repository_id: int, body: IndexRequest, tasks: BackgroundTasks,
                user: dict = Depends(index_limit), session: Session = Depends(get_session)):
    require_repo(session, user, repository_id)
    job_id = _create_job(session, repository_id)
    session.commit()
    tasks.add_task(run_index_job, repository_id, job_id, body.commit_sha)
    return {"job_id": job_id}


@app.get("/v1/jobs/{job_id}")
def job_status(job_id: int, user: dict = Depends(get_current_user),
               session: Session = Depends(get_session)):
    job = session.execute(
        text("SELECT id, repository_id, status, stage, progress, errors FROM jobs WHERE id = :j"),
        {"j": job_id},
    ).mappings().first()
    if not job:
        raise HTTPException(404, "Job not found")
    require_repo(session, user, job["repository_id"])
    return dict(job)


@app.get("/v1/repos/{repository_id}/commits")
def list_commits(repository_id: int, user: dict = Depends(get_current_user),
                 session: Session = Depends(get_session)):
    require_repo(session, user, repository_id)
    rows = session.execute(
        text("SELECT commit_sha, status, indexed_at, embedding_model FROM repository_commits "
             "WHERE repository_id = :r ORDER BY id DESC"),
        {"r": repository_id},
    ).mappings().all()
    return [dict(r) for r in rows]


@app.get("/v1/repos/{repository_id}/symbols")
def list_symbols(repository_id: int, commit_sha: str, path: str | None = None,
                 name: str | None = None, kind: str | None = None, language: str | None = None,
                 limit: int = 100, user: dict = Depends(get_current_user),
                 session: Session = Depends(get_session)):
    require_repo(session, user, repository_id)
    commit_id = _ready_commit_id(session, repository_id, commit_sha)
    where, params = ["s.commit_id = :c"], {"c": commit_id, "lim": min(limit, 500)}
    if path:
        where.append("f.path LIKE :path")
        params["path"] = path + "%"
    if name:
        where.append("s.name ILIKE :name")
        params["name"] = f"%{name}%"
    if kind:
        where.append("s.kind = :kind")
        params["kind"] = kind
    if language:
        where.append("f.language = :lang")
        params["lang"] = language
    rows = session.execute(
        text("SELECT s.qualified_name, s.kind, f.path, f.language, s.start_line, s.end_line, "
             "s.signature FROM symbols s JOIN files f ON f.id = s.file_id "
             f"WHERE {' AND '.join(where)} ORDER BY f.path, s.start_line LIMIT :lim"),
        params,
    ).mappings().all()
    return [dict(r) for r in rows]


@app.post("/v1/chat")
def chat(body: ChatRequest, user: dict = Depends(chat_limit),
         session: Session = Depends(get_session)):
    require_repo(session, user, body.repository_id)
    try:
        return run_copilot(session, user["id"], body.repository_id, body.commit_sha, body.question)
    except PermissionError:
        raise HTTPException(404, "Repository not found")
    except LookupError as exc:
        raise HTTPException(409, str(exc))


@app.post("/v1/impact")
def impact(body: ImpactRequest, user: dict = Depends(impact_limit),
           session: Session = Depends(get_session)):
    require_repo(session, user, body.repository_id)
    commit_id = _ready_commit_id(session, body.repository_id, body.commit_sha)
    return impact_for_symbol(session, commit_id, body.symbol)


@app.post("/v1/impact/diff")
def impact_diff(body: DiffImpactRequest, user: dict = Depends(impact_limit),
                session: Session = Depends(get_session)):
    require_repo(session, user, body.repository_id)
    commit_id = _ready_commit_id(session, body.repository_id, body.commit_sha)
    return impact_for_diff(session, commit_id, body.diff)


@app.get("/v1/chunks/{chunk_id}")
def get_chunk(chunk_id: int, user: dict = Depends(get_current_user),
              session: Session = Depends(get_session)):
    row = session.execute(
        text("SELECT c.id, c.path, c.symbol, c.start_line, c.end_line, c.chunk_text, "
             "rc.commit_sha, rc.repository_id FROM code_chunks c "
             "JOIN repository_commits rc ON rc.id = c.commit_id WHERE c.id = :id"),
        {"id": chunk_id},
    ).mappings().first()
    # Chunk na ho ya access na ho: dono ka jawab ek hi 404 (existence leak nahi hota)
    if not row or not check_access(session, user["id"], row["repository_id"]):
        raise HTTPException(404, "Chunk not found")
    return {"id": row["id"], "path": row["path"], "symbol": row["symbol"],
            "start_line": row["start_line"], "end_line": row["end_line"],
            "commit_sha": row["commit_sha"], "text": row["chunk_text"]}


@app.delete("/v1/repos/{repository_id}")
def delete_repo(repository_id: int, user: dict = Depends(get_current_user),
                session: Session = Depends(get_session)):
    require_repo(session, user, repository_id, owner_only=True)
    session.execute(text("DELETE FROM repositories WHERE id = :r"), {"r": repository_id})
    return {"deleted": True}