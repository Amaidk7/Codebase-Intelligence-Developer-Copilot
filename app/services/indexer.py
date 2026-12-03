import hashlib
import json
import logging
import shutil
from pathlib import Path

from sqlalchemy import text

from app.config import settings
from app.db import session_scope
from app.integrations.embeddings import get_embedder
from app.services.chunker import build_chunks, embed_text
from app.services.git_snapshot import clone_snapshot
from app.services.parser import parse_python
from app.services.parser_js import parse_js_ts
from app.services.scanner import scan_repo
from app.services.textutil import expand_identifiers

log = logging.getLogger(__name__)
CALLABLE_KINDS = {"function", "method", "class"}
SOURCE_EXTENSIONS = (".py", ".tsx", ".ts", ".jsx", ".js", ".mjs", ".cjs")


def update_job(job_id: int, *, stage=None, progress=None, status=None, error=None) -> None:
    with session_scope() as s:
        s.execute(
            text(
                "UPDATE jobs SET stage = COALESCE(:stage, stage), "
                "progress = COALESCE(:progress, progress), status = COALESCE(:status, status), "
                "errors = errors || CAST(:err AS jsonb), updated_at = now() WHERE id = :id"
            ),
            {"stage": stage, "progress": progress, "status": status,
             "err": json.dumps([error] if error else []), "id": job_id},
        )


def module_name_from_path(path: str) -> str:
    for ext in SOURCE_EXTENSIONS:
        if path.endswith(ext):
            path = path[: -len(ext)]
            break
    name = path.replace("/", ".")
    return name[: -len(".__init__")] if name.endswith(".__init__") else name


def _family(path: str) -> str:
    """Python aur JS/TS ke symbols aapas me link na hon (same naam ke function ka galat edge)."""
    return "py" if path.endswith(".py") else "js"


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def _prepare_commit(s, repository_id: int, sha: str) -> int:
    commit_id = s.execute(
        text(
            "INSERT INTO repository_commits (repository_id, commit_sha, status) "
            "VALUES (:r, :sha, 'indexing') "
            "ON CONFLICT (repository_id, commit_sha) "
            "DO UPDATE SET status = 'indexing', indexed_at = NULL RETURNING id"
        ),
        {"r": repository_id, "sha": sha},
    ).scalar_one()
    # Re-index idempotent rahe: purana data hatao (cascade se symbols/chunks bhi jaate hain)
    s.execute(text("DELETE FROM files WHERE commit_id = :c"), {"c": commit_id})
    return commit_id


def _build_relationships(s, commit_id, all_symbols, module_imports) -> int:
    """all_symbols: (symbol_id, path, ParsedSymbol); module_imports: (module_symbol_id, imports, path)."""
    by_name: dict[tuple[str, str], list] = {}
    for sid, path, sym in all_symbols:
        by_name.setdefault((_family(path), sym.name), []).append((sid, sym))

    seen: set = set()
    rows: list[dict] = []

    def add(src: int, family: str, name: str, rtype: str, kinds: set, conf_unique: float) -> None:
        if name.startswith("__"):
            return
        cands = [(tid, sy) for tid, sy in by_name.get((family, name), [])
                 if sy.kind in kinds and tid != src]
        if not cands or len(cands) > 5:  # bahut ambiguous -> skip (galat edge se behtar)
            return
        conf = conf_unique if len(cands) == 1 else 0.4
        for tid, _ in cands:
            key = (src, tid, rtype)
            if key in seen:
                continue
            seen.add(key)
            rows.append({"c": commit_id, "s": src, "t": tid, "n": name, "r": rtype, "conf": conf})

    for sid, path, sym in all_symbols:
        family = _family(path)
        for name, is_attr in sym.calls:
            add(sid, family, name, "calls", CALLABLE_KINDS, 0.7 if is_attr else 0.9)
        for base in sym.bases:
            add(sid, family, base.split(".")[-1], "inherits", {"class"}, 0.9)
    for module_sid, imports, path in module_imports:
        family = _family(path)
        for imp in imports:
            add(module_sid, family, imp.split(".")[-1], "imports", CALLABLE_KINDS | {"module"}, 0.8)

    if rows:
        s.execute(
            text(
                "INSERT INTO relationships (commit_id, source_symbol_id, target_symbol_id, "
                "target_name, relation_type, confidence) "
                "VALUES (:c, :s, :t, :n, :r, :conf)"
            ),
            rows,
        )
    return len(rows)


def _index_files(s, commit_id: int, workdir: Path, job_id: int) -> dict:
    all_symbols: list = []      # (symbol_id, path, ParsedSymbol)
    module_imports: list = []   # (module_symbol_id, [imports], path)
    pending: list = []          # (file_id, symbol_id|None, Chunk)
    n_files = 0

    for path, language, source in scan_repo(workdir, settings.max_file_bytes):
        parsed, status = None, "unsupported_language"
        if language in ("python", "javascript", "typescript"):
            try:
                module = module_name_from_path(path)
                if language == "python":
                    parsed = parse_python(source, module)
                else:
                    parsed = parse_js_ts(source, module, path)
                status = "parsed"
            except (SyntaxError, ValueError, RecursionError):
                status = "parse_error"

        file_id = s.execute(
            text(
                "INSERT INTO files (commit_id, path, language, content_hash, parse_status) "
                "VALUES (:c, :p, :l, :h, :st) RETURNING id"
            ),
            {"c": commit_id, "p": path, "l": language,
             "h": "sha256:" + hashlib.sha256(source.encode()).hexdigest(), "st": status},
        ).scalar_one()

        qn_to_id: dict[str, int] = {}
        if parsed:
            for sym in parsed.symbols:
                sid = s.execute(
                    text(
                        "INSERT INTO symbols (file_id, commit_id, name, qualified_name, kind, "
                        "start_line, end_line, signature) "
                        "VALUES (:f, :c, :n, :qn, :k, :sl, :el, :sig) RETURNING id"
                    ),
                    {"f": file_id, "c": commit_id, "n": sym.name, "qn": sym.qualified_name,
                     "k": sym.kind, "sl": sym.start_line, "el": sym.end_line, "sig": sym.signature},
                ).scalar_one()
                qn_to_id[sym.qualified_name] = sid
                all_symbols.append((sid, path, sym))
            module_imports.append((qn_to_id[parsed.symbols[0].qualified_name], parsed.imports, path))

        for chunk in build_chunks(path, language, source, parsed):
            pending.append((file_id, qn_to_id.get(chunk.symbol), chunk))
        n_files += 1

    update_job(job_id, stage="embedding", progress=40)
    embedder = get_embedder()
    batch = 64
    for i in range(0, len(pending), batch):
        part = pending[i:i + batch]
        vectors = embedder.embed([embed_text(c) for _, _, c in part])
        rows = [
            {
                "c": commit_id, "f": file_id, "sid": sid, "p": ch.path, "l": ch.language,
                "sym": ch.symbol, "st": ch.symbol_type, "sl": ch.start_line, "el": ch.end_line,
                "h": ch.content_hash, "t": ch.text,
                "search": expand_identifiers(f"{ch.path} {ch.symbol or ''} {ch.text}"),
                "emb": _vec(vec), "model": embedder.model_name,
            }
            for (file_id, sid, ch), vec in zip(part, vectors)
        ]
        s.execute(
            text(
                "INSERT INTO code_chunks (commit_id, file_id, symbol_id, path, language, symbol, "
                "symbol_type, start_line, end_line, content_hash, chunk_text, search_text, "
                "embedding, embedding_model) VALUES (:c, :f, :sid, :p, :l, :sym, :st, :sl, :el, "
                ":h, :t, :search, CAST(:emb AS vector), :model)"
            ),
            rows,
        )
        update_job(job_id, progress=40 + int(45 * min(i + batch, len(pending)) / max(len(pending), 1)))

    update_job(job_id, stage="graph", progress=90)
    n_edges = _build_relationships(s, commit_id, all_symbols, module_imports)
    return {"files": n_files, "symbols": len(all_symbols), "chunks": len(pending), "edges": n_edges}


def run_index_job(repository_id: int, job_id: int, commit_sha: str | None = None) -> None:
    workdir = Path(settings.workspace_dir) / f"job-{job_id}"
    commit_id = None
    try:
        update_job(job_id, status="running", stage="loading model", progress=2)
        get_embedder().warm_up()  # model download pehle, DB transaction se pehle

        update_job(job_id, stage="cloning", progress=5)
        with session_scope() as s:
            repo = s.execute(
                text("SELECT remote_url, default_branch FROM repositories WHERE id = :r"),
                {"r": repository_id},
            ).one()
        sha = clone_snapshot(repo.remote_url, repo.default_branch, commit_sha, workdir)

        with session_scope() as s:
            commit_id = _prepare_commit(s, repository_id, sha)

        update_job(job_id, stage="parsing", progress=15)
        with session_scope() as s:
            stats = _index_files(s, commit_id, workdir, job_id)
            # 'ready' tabhi jab saare stages poore ho gaye
            s.execute(
                text(
                    "UPDATE repository_commits SET status = 'ready', indexed_at = now(), "
                    "embedding_model = :m WHERE id = :c"
                ),
                {"m": settings.embedding_model, "c": commit_id},
            )
        update_job(job_id, stage="done", progress=100, status="succeeded")
        log.info("index complete", extra={"ctx": {"job_id": job_id, "commit_sha": sha, **stats}})
    except Exception as exc:  # noqa: BLE001
        log.exception("index failed", extra={"ctx": {"job_id": job_id}})
        update_job(job_id, status="failed", stage="failed", error=str(exc)[:500])
        if commit_id:
            with session_scope() as s:
                s.execute(
                    text("UPDATE repository_commits SET status = 'failed' WHERE id = :c"),
                    {"c": commit_id},
                )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)