import argparse
import json
import secrets

from sqlalchemy import text
from pathlib import Path

from app.services.diff_impact import impact_for_diff
from app.api.security import hash_key
from app.db import session_scope
from app.services.graph import impact_for_symbol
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


def ask(email: str, repository_id: int, commit_sha: str, question: str) -> None:
    from app.services.workflow import run_copilot  # heavy imports yahin, taaki baaki commands tez rahein

    with session_scope() as s:
        user_id = s.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar_one()
        result = run_copilot(s, user_id, repository_id, commit_sha, question)
    print("\n" + result["answer"] + "\n")
    print("intent:", result["intent"], "| citations_valid:", result["citations_valid"],
          "| abstained:", result["abstained"], "| latency_ms:", result["latency_ms"])
    for c in result["citations"]:
        print("  cited:", f'{c["path"]}:L{c["start_line"]}-L{c["end_line"]}')


def impact(email: str, repository_id: int, commit_sha: str, symbol: str) -> None:
    with session_scope() as s:
        user_id = s.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar_one()
        from app.services.access import check_access

        if not check_access(s, user_id, repository_id):
            raise SystemExit("No access to this repository")
        commit_id = s.execute(
            text("SELECT id FROM repository_commits WHERE repository_id = :r "
                 "AND commit_sha = :s AND status = 'ready'"),
            {"r": repository_id, "s": commit_sha},
        ).scalar_one()
        print(json.dumps(impact_for_symbol(s, commit_id, symbol), indent=2, default=str))



def impact_diff(email: str, repository_id: int, commit_sha: str, diff_file: str) -> None:
    diff_text = Path(diff_file).read_text(encoding="utf-8-sig", errors="replace")
    with session_scope() as s:
        user_id = s.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar_one()
        from app.services.access import check_access

        if not check_access(s, user_id, repository_id):
            raise SystemExit("No access to this repository")
        commit_id = s.execute(
            text("SELECT id FROM repository_commits WHERE repository_id = :r "
                 "AND commit_sha = :s AND status = 'ready'"),
            {"r": repository_id, "s": commit_sha},
        ).scalar_one()
        print(json.dumps(impact_for_diff(s, commit_id, diff_text), indent=2, default=str))

def check_reproducible(email: str, repository_id: int, commit_sha: str) -> None:
    """Same commit ko dobara index karke dekhta hai ki result same aata hai ya nahi."""
    from app.services.access import check_access
    from app.services.fingerprint import index_fingerprint

    with session_scope() as s:
        user_id = s.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar_one()
        if not check_access(s, user_id, repository_id):
            raise SystemExit("No access to this repository")
        commit_id = s.execute(
            text("SELECT id FROM repository_commits WHERE repository_id = :r "
                 "AND commit_sha = :s AND status = 'ready'"),
            {"r": repository_id, "s": commit_sha},
        ).scalar_one()
        before = index_fingerprint(s, commit_id)
        job_id = s.execute(text("INSERT INTO jobs (repository_id) VALUES (:r) RETURNING id"),
                           {"r": repository_id}).scalar_one()
    print("Before:", before)
    print("Re-indexing the same commit (a few minutes)...")
    run_index_job(repository_id, job_id, commit_sha)
    with session_scope() as s:
        after = index_fingerprint(s, commit_id)
    print("After: ", after)
    print("structure identical:", before["structure_hash"] == after["structure_hash"])
    print("embeddings identical:", before["embedding_hash"] == after["embedding_hash"])



def new_key(email: str) -> None:
    key = "cp_" + secrets.token_urlsafe(32)
    with session_scope() as s:
        updated = s.execute(text("UPDATE users SET api_key_hash = :h WHERE email = :e"),
                            {"h": hash_key(key), "e": email}).rowcount
    if not updated:
        raise SystemExit("No such user")
    print(f"New API key for {email} (old key stops working; shown only now, do not share):")
    print(key)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    cu = sub.add_parser("create-user")
    cu.add_argument("email")
    nk = sub.add_parser("new-key")
    nk.add_argument("email")
    ir = sub.add_parser("index-repo")
    ir.add_argument("email")
    ir.add_argument("url")
    ir.add_argument("--branch", default="main")
    aq = sub.add_parser("ask")
    aq.add_argument("email")
    aq.add_argument("repository_id", type=int)
    aq.add_argument("commit_sha")
    aq.add_argument("question")
    im = sub.add_parser("impact")
    im.add_argument("email")
    im.add_argument("repository_id", type=int)
    im.add_argument("commit_sha")
    im.add_argument("symbol")
    idf = sub.add_parser("impact-diff")
    idf.add_argument("email")
    idf.add_argument("repository_id", type=int)
    idf.add_argument("commit_sha")
    idf.add_argument("diff_file")
    cr = sub.add_parser("check-reproducible")
    cr.add_argument("email")
    cr.add_argument("repository_id", type=int)
    cr.add_argument("commit_sha")
    args = parser.parse_args()
    if args.cmd == "create-user":
        create_user(args.email)
    elif args.cmd == "new-key":
        new_key(args.email)
    elif args.cmd == "index-repo":
        index_repo(args.email, args.url, args.branch)
    elif args.cmd == "ask":
        ask(args.email, args.repository_id, args.commit_sha, args.question)
    elif args.cmd == "impact":
        impact(args.email, args.repository_id, args.commit_sha, args.symbol)
    elif args.cmd == "impact-diff":
        impact_diff(args.email, args.repository_id, args.commit_sha, args.diff_file)
    else:
        check_reproducible(args.email, args.repository_id, args.commit_sha)