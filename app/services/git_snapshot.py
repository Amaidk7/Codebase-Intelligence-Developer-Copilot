import os
import re
import subprocess
from pathlib import Path


def clone_snapshot(remote_url: str, branch: str, commit_sha: str | None, dest: Path) -> str:
    """Repo ka ek snapshot dest me laata hai aur exact commit SHA return karta hai.

    Safety: sirf https URL, strict branch/sha format, koi shell nahi, hooks band.
    """
    if not remote_url.startswith("https://"):
        raise ValueError("Only https:// URLs are allowed")
    if commit_sha and not re.fullmatch(r"[0-9a-fA-F]{40}", commit_sha):
        raise ValueError("commit_sha must be a full 40-character SHA")
    if branch.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._/\-]+", branch):
        raise ValueError("Invalid branch name")

    dest.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}

    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", "-C", str(dest), *args],
            check=True, capture_output=True, text=True, timeout=180, env=env,
        )
        return result.stdout.strip()

    git("init", "-q")
    git("remote", "add", "origin", remote_url)
    git("-c", "core.hooksPath=/dev/null", "fetch", "--depth", "1", "origin", commit_sha or branch)
    git("checkout", "-q", "FETCH_HEAD")
    return git("rev-parse", "HEAD")