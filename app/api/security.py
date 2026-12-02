import hashlib

from fastapi import Depends, HTTPException
from fastapi.security import APIKeyHeader
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_session
from app.services.access import check_access

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def get_current_user(key: str | None = Depends(api_key_header),
                     session: Session = Depends(get_session)) -> dict:
    if not key:
        raise HTTPException(401, "Missing X-API-Key header")
    row = session.execute(text("SELECT id, email FROM users WHERE api_key_hash = :h"),
                          {"h": hash_key(key)}).mappings().first()
    if not row:
        raise HTTPException(401, "Invalid API key")
    return dict(row)


def require_repo(session: Session, user: dict, repository_id: int, owner_only: bool = False) -> None:
    # 404 (403 nahi) taaki doosre ki repo ka existence leak na ho
    if not check_access(session, user["id"], repository_id, owner_only):
        raise HTTPException(404, "Repository not found")