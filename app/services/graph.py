import re

from sqlalchemy import text

from app.services.retrieval import COLS

TEST_PATH = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*\.py$|_test\.py$|\.(test|spec)\.[cm]?[jt]sx?$")

EDGE_SQL = """
SELECT r.relation_type, r.confidence, r.source_symbol_id, r.target_symbol_id,
       s.qualified_name AS src_name, sf.path AS src_path,
       t.qualified_name AS tgt_name
FROM relationships r
JOIN symbols s ON s.id = r.source_symbol_id
JOIN files sf ON sf.id = s.file_id
JOIN symbols t ON t.id = r.target_symbol_id
WHERE r.commit_id = :c AND r.target_symbol_id IS NOT NULL
  AND (r.source_symbol_id = ANY(CAST(:ids AS int[])) OR r.target_symbol_id = ANY(CAST(:ids AS int[])))
ORDER BY r.confidence DESC
LIMIT :lim
"""


def expand_with_graph(session, commit_id: int, chunks: list[dict], max_edges: int = 30,
                      max_extra: int = 6) -> tuple[list[dict], list[dict]]:
    """Bounded 1-hop expansion: callers, callees, imports, parent class."""
    ids = sorted({c["symbol_id"] for c in chunks if c.get("symbol_id")})
    if not ids:
        return [], []
    edges = session.execute(text(EDGE_SQL), {"c": commit_id, "ids": ids, "lim": max_edges}).mappings().all()
    context, neighbours = [], {}
    for e in edges:
        context.append({
            "relation": e["relation_type"], "source": e["src_name"], "target": e["tgt_name"],
            "confidence": round(float(e["confidence"]), 2),
        })
        for sid in (e["source_symbol_id"], e["target_symbol_id"]):
            if sid not in ids:
                neighbours[sid] = True
    extra: list[dict] = []
    if neighbours:
        rows = session.execute(
            text(
                f"SELECT {COLS} FROM code_chunks WHERE commit_id = :c "
                "AND symbol_id = ANY(CAST(:ids AS int[])) AND symbol_type <> 'module' LIMIT :n"
            ),
            {"c": commit_id, "ids": list(neighbours), "n": max_extra},
        ).mappings().all()
        extra = [dict(r) for r in rows]
    return extra, context


def impact_for_symbol(session, commit_id: int, symbol_query: str) -> dict:
    syms = session.execute(
        text(
            "SELECT s.id, s.qualified_name, s.kind, f.path, s.start_line, s.end_line "
            "FROM symbols s JOIN files f ON f.id = s.file_id "
            "WHERE s.commit_id = :c AND s.kind IN ('function','method','class','module') "
            "AND (s.qualified_name = :q OR "
            "right(s.qualified_name, char_length(CAST(:q AS text)) + 1) = '.' || CAST(:q AS text)) "
            "LIMIT 10"
        ),
        {"c": commit_id, "q": symbol_query},
    ).mappings().all()
    limitations = [
        "Static analysis only: dynamic dispatch, reflection, callbacks and decorators-based wiring are invisible.",
        "Python and JavaScript/TypeScript files are parsed; other languages are stored as raw text only.",
        "Method calls via an attribute (obj.method()) are matched by name only, so they are marked inferred.",
    ]
    if not syms:
        return {"found": False, "query": symbol_query, "limitations": limitations}

    ids = [s["id"] for s in syms]
    callers = session.execute(
        text(
            "SELECT r.relation_type, r.confidence, s.qualified_name AS name, f.path, "
            "s.start_line, s.end_line, t.qualified_name AS target "
            "FROM relationships r JOIN symbols s ON s.id = r.source_symbol_id "
            "JOIN files f ON f.id = s.file_id JOIN symbols t ON t.id = r.target_symbol_id "
            "WHERE r.commit_id = :c AND r.target_symbol_id = ANY(CAST(:ids AS int[])) "
            "ORDER BY r.confidence DESC, f.path"
        ),
        {"c": commit_id, "ids": ids},
    ).mappings().all()
    callees = session.execute(
        text(
            "SELECT r.relation_type, r.confidence, t.qualified_name AS name, f.path, "
            "t.start_line, t.end_line "
            "FROM relationships r JOIN symbols t ON t.id = r.target_symbol_id "
            "JOIN files f ON f.id = t.file_id "
            "WHERE r.commit_id = :c AND r.source_symbol_id = ANY(CAST(:ids AS int[])) "
            "ORDER BY r.confidence DESC"
        ),
        {"c": commit_id, "ids": ids},
    ).mappings().all()

    def item(r) -> dict:
        return {"symbol": r["name"], "relation": r["relation_type"],
                "confidence": round(float(r["confidence"]), 2),
                "location": f'{r["path"]}:L{r["start_line"]}-L{r["end_line"]}'}

    direct, inferred, tests, imported_by = [], [], [], []
    for r in callers:
        if r["relation_type"] == "imports":
            imported_by.append(item(r))
        elif TEST_PATH.search(r["path"]):
            tests.append(item(r))
        elif r["confidence"] >= 0.9:
            direct.append(item(r))
        else:
            inferred.append(item(r))

    return {
        "found": True,
        "symbols": [dict(s) for s in syms],
        "direct_callers": direct,
        "inferred_callers": inferred,
        "tests": tests,
        "imported_by": imported_by,
        "callees": [item(r) for r in callees],
        "limitations": limitations,
    }