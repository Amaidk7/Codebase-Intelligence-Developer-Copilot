import re
from sqlalchemy import text

from app.config import settings
from app.services.textutil import extract_identifiers, query_terms

COLS = "id, symbol_id, path, symbol, symbol_type, start_line, end_line, chunk_text"


def _vec(v) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def dense_search(session, commit_id: int, qvec, k: int = 30) -> list[dict]:
    rows = session.execute(
        text(
            f"SELECT {COLS}, 1 - (embedding <=> CAST(:q AS vector)) AS dense_sim "
            "FROM code_chunks WHERE commit_id = :c "
            "ORDER BY embedding <=> CAST(:q AS vector) LIMIT :k"
        ),
        {"q": _vec(qvec), "c": commit_id, "k": k},
    ).mappings().all()
    return [dict(r) for r in rows]


def keyword_search(session, commit_id: int, question: str, k: int = 30) -> list[dict]:
    terms = query_terms(question)
    if not terms:
        return []
    rows = session.execute(
        text(
            f"SELECT {COLS}, ts_rank(tsv, to_tsquery('simple', CAST(:tsq AS text))) AS kw_score "
            "FROM code_chunks WHERE commit_id = :c "
            "AND tsv @@ to_tsquery('simple', CAST(:tsq AS text)) "
            "ORDER BY kw_score DESC LIMIT :k"
        ),
        {"tsq": " | ".join(terms), "c": commit_id, "k": k},
    ).mappings().all()
    return [dict(r) for r in rows]


def symbol_search(session, commit_id: int, question: str, k: int = 10) -> list[dict]:
    """Identifier-aware: question me 'create_order' jaisa token ho to exact symbol dhoondo."""
    found: dict[int, dict] = {}
    for ident in extract_identifiers(question):
        rows = session.execute(
            text(
                f"SELECT {COLS}, TRUE AS symbol_hit FROM code_chunks "
                "WHERE commit_id = :c AND (symbol = :i OR "
                "right(symbol, char_length(CAST(:i AS text)) + 1) = '.' || CAST(:i AS text)) "
                "LIMIT :k"
            ),
            {"c": commit_id, "i": ident, "k": k},
        ).mappings().all()
        for r in rows:
            found.setdefault(r["id"], dict(r))
    return list(found.values())[:20]


def reciprocal_rank_fusion(rank_lists: list[list[dict]], k: int = 60) -> list[dict]:
    scores: dict[int, float] = {}
    items: dict[int, dict] = {}
    for lst in rank_lists:
        for rank, row in enumerate(lst, start=1):
            scores[row["id"]] = scores.get(row["id"], 0.0) + 1.0 / (k + rank)
            items.setdefault(row["id"], {}).update(row)
    fused = sorted(items.values(), key=lambda r: scores[r["id"]], reverse=True)
    for r in fused:
        r["score"] = scores[r["id"]]
    return fused


def hybrid_retrieve(session, commit_id: int, question: str, embedder) -> tuple[list[dict], dict]:
    """Commit filter SQL me hi lagta hai (retrieval ke pehle, baad me nahi)."""
    qvec = embedder.embed([question])[0]
    dense = dense_search(session, commit_id, qvec)
    sparse = keyword_search(session, commit_id, question)
    sym = symbol_search(session, commit_id, question)
    fused = reciprocal_rank_fusion([sym, dense, sparse])
    signals = {
        "best_dense": max((r["dense_sim"] for r in dense), default=0.0),
        "has_keyword": bool(sparse),
        "has_symbol": bool(sym),
    }
    return fused, signals


def should_abstain(evidence: list[dict], signals: dict) -> bool:
    """Keyword hit ignore karte hain (common shabdon se hamesha mil jaata hai).
    Symbol hit ho to abstain nahi; warna dense similarity threshold se neeche ho to abstain."""
    if not evidence:
        return True
    return not signals["has_symbol"] and signals["best_dense"] < settings.min_dense_similarity


def select_evidence(primary: list[dict], extra: list[dict], limit: int = 12, per_file: int = 5) -> list[dict]:
    """Halka reranker: RRF score + exact-symbol boost, overlap dedupe, diversity (per-file cap).
    Baad me yahan cross-encoder reranker laga sakte ho."""
    pool = [dict(r) for r in primary[:15]]
    for r in extra:
        r = dict(r)
        r["score"] = 0.012  # graph neighbours: top results ke neeche, par shamil
        pool.append(r)
    for r in pool:
        r["final"] = r.get("score", 0.0) + (0.02 if r.get("symbol_hit") else 0.0)
    pool.sort(key=lambda r: r["final"], reverse=True)

    chosen: list[dict] = []
    per_file_count: dict[str, int] = {}
    for r in pool:
        overlaps = any(
            c["path"] == r["path"] and c["start_line"] <= r["end_line"] and r["start_line"] <= c["end_line"]
            for c in chosen
        )
        if overlaps or per_file_count.get(r["path"], 0) >= per_file:
            continue
        chosen.append(r)
        per_file_count[r["path"]] = per_file_count.get(r["path"], 0) + 1
        if len(chosen) >= limit:
            break
    return chosen



TEST_PATH = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*\.py$|_test\.py$|\.(test|spec)\.[cm]?[jt]sx?$")


def demote_tests(rows: list[dict], question: str, factor: float = 0.5) -> list[dict]:
    """Sawaal me 'test' na ho to test files ka score kam karo (experiment)."""
    if re.search(r"\btests?\b", question, re.IGNORECASE):
        return rows
    out = []
    for r in rows:
        r = dict(r)
        if TEST_PATH.search(r["path"]):
            r["score"] = r.get("score", 0.0) * factor
        out.append(r)
    out.sort(key=lambda r: r.get("score", 0.0), reverse=True)
    return out