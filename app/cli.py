import argparse
import secrets

from sqlalchemy import text

from app.api.security import hash_key
from app.db import session_scope
from app.services.indexer import run_index_job


def create_user(email: str) -> None:
    key = "cp_" + secrets.token_urlsafe(32)
    with session_scope() as s:
        s.execute(text("INSERT INTO users (email, api_key_hash) VALUES (:e, :h)"),
                  {"e": email, "h": hash_key(key)})
    print(f"User created: {email}")
    print("API key (sirf abhi dikhega, apne paas save kar lo, kisi ko share mat karna):")
    print(key)


def index_repo(email: str, url: str, branch: str) -> None:
    with session_scope() as s:
        user_id = s.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar_one()
        repo_id = s.execute(
            text("INSERT INTO repositories (owner_id, remote_url, default_branch) "
                 "VALUES (:u, :url, :b) RETURNING id"),
            {"u": user_id, "url": url, "b": branch},
        ).scalar_one()
        s.execute(text("INSERT INTO repository_members (repository_id, user_id, role) "
                       "VALUES (:r, :u, 'owner')"), {"r": repo_id, "u": user_id})
        job_id = s.execute(text("INSERT INTO jobs (repository_id) VALUES (:r) RETURNING id"),
                           {"r": repo_id}).scalar_one()
    print(f"repository_id={repo_id}, job_id={job_id}. Indexing shuru (kuch minute lag sakte hain)...")
    run_index_job(repo_id, job_id, None)

    with session_scope() as s:
        job = s.execute(text("SELECT status, stage, errors FROM jobs WHERE id = :j"),
                        {"j": job_id}).mappings().one()
        print("Job:", dict(job))
        commit = s.execute(
            text("SELECT id, commit_sha, status FROM repository_commits "
                 "WHERE repository_id = :r ORDER BY id DESC LIMIT 1"), {"r": repo_id}
        ).mappings().first()
        if commit:
            print("Commit:", dict(commit))
            for table in ("files", "symbols", "code_chunks", "relationships"):
                n = s.execute(text(f"SELECT count(*) FROM {table} WHERE commit_id = :c"),
                              {"c": commit["id"]}).scalar_one()
                print(f"  {table}: {n}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    cu = sub.add_parser("create-user")
    cu.add_argument("email")
    ir = sub.add_parser("index-repo")
    ir.add_argument("email")
    ir.add_argument("url")
    ir.add_argument("--branch", default="main")
    args = parser.parse_args()
    if args.cmd == "create-user":
        create_user(args.email)
    else:
        index_repo(args.email, args.url, args.branch)