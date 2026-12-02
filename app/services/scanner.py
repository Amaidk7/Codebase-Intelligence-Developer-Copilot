import os
import re
from pathlib import Path
from typing import Iterator

EXCLUDE_DIRS = {
    "node_modules", "venv", "env", "__pycache__", "dist", "build",
    "target", "vendor", "site-packages",
}
LANGS = {".py": "python", ".js": "javascript", ".jsx": "javascript",
         ".ts": "typescript", ".tsx": "typescript"}

_SECRET_PATTERNS = [
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"""(?i)((?:api[_-]?key|secret|token|password)\s*[=:]\s*['"])[^'"\n]{8,}(['"])"""),
     r"\1[REDACTED]\2"),
]


def redact_secrets(text: str) -> str:
    """Sirf same line ke andar replace karta hai, taaki line numbers na badlein."""
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def scan_repo(root: Path, max_bytes: int) -> Iterator[tuple[str, str, str]]:
    """Yield (relative_path, language, source_text)."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS and not d.startswith(".")]
        for filename in filenames:
            path = Path(dirpath) / filename
            language = LANGS.get(path.suffix.lower())
            if language is None or path.is_symlink():
                continue
            if path.stat().st_size > max_bytes:
                continue
            data = path.read_bytes()
            if b"\x00" in data:
                continue
            try:
                source = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            yield path.relative_to(root).as_posix(), language, redact_secrets(source)