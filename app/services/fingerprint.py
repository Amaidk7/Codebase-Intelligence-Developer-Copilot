import hashlib
import json

from sqlalchemy import text


def _digest(rows) -> str:
    payload = json.dumps([list(map(str, r)) for r in rows], separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def index_fingerprint(session, commit_id: int) -> dict:
    chunks = session.execute(text(
        "SELECT path, coalesce(symbol, ''), coalesce(symbol_type, ''), start_line, end_line, content_hash "
        "FROM code_chunks WHERE commit_id = :c "
        "ORDER BY path, start_line, end_line, coalesce(symbol, '')"), {"c": commit_id}).all()
    symbols = session.execute(text(
        "SELECT f.path, s.qualified_name, s.kind, s.start_line, s.end_line "
        "FROM symbols s JOIN files f ON f.id = s.file_id WHERE s.commit_id = :c "
        "ORDER BY f.path, s.start_line, s.qualified_name"), {"c": commit_id}).all()
    relationships = session.execute(text(
        "SELECT ss.qualified_name, ts.qualified_name, r.relation_type, "
        "round(CAST(r.confidence AS numeric), 2) "
        "FROM relationships r JOIN symbols ss ON ss.id = r.source_symbol_id "
        "JOIN symbols ts ON ts.id = r.target_symbol_id WHERE r.commit_id = :c "
        "ORDER BY 1, 2, 3, 4"), {"c": commit_id}).all()
    embeddings = session.execute(text(
        "SELECT md5(string_agg(CAST(embedding AS text), ',' "
        "ORDER BY path, start_line, end_line, coalesce(symbol, ''))) "
        "FROM code_chunks WHERE commit_id = :c"), {"c": commit_id}).scalar()
    return {
        "counts": {"chunks": len(chunks), "symbols": len(symbols), "relationships": len(relationships)},
        "structure_hash": _digest(chunks + symbols + relationships),
        "embedding_hash": embeddings,
    }