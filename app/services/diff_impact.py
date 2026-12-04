import re

from sqlalchemy import text

from app.services.graph import impact_for_symbol

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
MAX_SYMBOLS = 25


def _clean_path(raw: str) -> str | None:
    raw = raw.split("\t")[0].strip().strip('"')
    if raw == "/dev/null":
        return None
    if raw.startswith(("a/", "b/")):
        raw = raw[2:]
    return raw


def parse_unified_diff(diff_text: str) -> dict:
    """Unified diff se 'purane' (indexed commit wale) side ki badli hui line numbers nikalta hai.

    Hunk ke andar lines ginti se consume hoti hain, taaki '--- ' se shuru hone wali
    hataayi gayi line ko header na samjha jaaye."""
    changed: dict[str, set[int]] = {}
    new_files: list[str] = []
    lines = diff_text.splitlines()
    old_path: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("--- "):
            old_path = _clean_path(line[4:])
            i += 1
            continue
        if line.startswith("+++ "):
            new_path = _clean_path(line[4:])
            if old_path is None and new_path:
                new_files.append(new_path)
            i += 1
            continue
        m = HUNK.match(line)
        if not m:
            i += 1
            continue
        old_line, old_len = int(m.group(1)), int(m.group(2) or 1)
        new_len = int(m.group(4) or 1)
        i += 1
        while i < len(lines) and (old_len > 0 or new_len > 0):
            body = lines[i]
            tag = body[:1]
            if tag == "\\":  # "\ No newline at end of file"
                i += 1
                continue
            if tag == "-":
                if old_path:
                    changed.setdefault(old_path, set()).add(old_line)
                old_line += 1
                old_len -= 1
            elif tag == "+":
                if old_path:  # insertion: usi jagah ki pichhli purani line se jodo
                    changed.setdefault(old_path, set()).add(max(old_line - 1, 1))
                new_len -= 1
            else:  # context line
                old_line += 1
                old_len -= 1
                new_len -= 1
            i += 1
    return {"changed": {p: sorted(v) for p, v in changed.items()}, "new_files": new_files}


def locate_symbols(lines: list[int], symbols: list[dict]) -> list[dict]:
    """Har badli line ko sabse chhote (innermost) symbol se jodo.
    Module tabhi jab koi function/class line ko cover na kare (module-level code)."""
    hit: dict[str, dict] = {}
    modules = [s for s in symbols if s["kind"] == "module"]
    for ln in lines:
        containing = [s for s in symbols if s["kind"] != "module"
                      and s["start_line"] <= ln <= s["end_line"]]
        if containing:
            best = min(containing, key=lambda s: s["end_line"] - s["start_line"])
            hit[best["qualified_name"]] = best
        elif modules:
            hit[modules[0]["qualified_name"]] = modules[0]
    return list(hit.values())


def impact_for_diff(session, commit_id: int, diff_text: str) -> dict:
    parsed = parse_unified_diff(diff_text)
    changed_symbols: list[dict] = []
    unindexed: list[str] = []

    for path, lines in parsed["changed"].items():
        rows = session.execute(
            text("SELECT s.qualified_name, s.kind, s.start_line, s.end_line "
                 "FROM symbols s JOIN files f ON f.id = s.file_id "
                 "WHERE s.commit_id = :c AND f.path = :p"),
            {"c": commit_id, "p": path},
        ).mappings().all()
        if not rows:
            unindexed.append(path)  # non-Python file, ya path index me nahi
            continue
        for sym in locate_symbols(lines, [dict(r) for r in rows]):
            changed_symbols.append({**sym, "path": path})

    per_symbol: list[dict] = []
    tests_seen: dict[str, dict] = {}
    risk_areas: list[str] = []
    for c in changed_symbols[:MAX_SYMBOLS]:
        imp = impact_for_symbol(session, commit_id, c["qualified_name"])
        if not imp.get("found"):
            continue
        has_users = bool(imp["direct_callers"] or imp["inferred_callers"] or imp["imported_by"])
        no_tests = not imp["tests"]
        per_symbol.append({
            "symbol": c["qualified_name"], "kind": c["kind"], "path": c["path"],
            "lines": f'L{c["start_line"]}-L{c["end_line"]}',
            "direct_callers": imp["direct_callers"], "inferred_callers": imp["inferred_callers"],
            "tests": imp["tests"], "imported_by": imp["imported_by"],
            "no_known_tests": no_tests,
        })
        for t in imp["tests"]:
            tests_seen.setdefault(t["symbol"], t)
        if has_users and no_tests:
            risk_areas.append(c["qualified_name"])

    return {
        "found": bool(changed_symbols),
        "changed_symbols": changed_symbols,
        "impact": per_symbol,
        "suggested_tests": list(tests_seen.values()),
        "risk_areas_changed_with_users_but_no_known_tests": risk_areas,
        "new_files": parsed["new_files"],
        "unindexed_files": unindexed,
        "truncated": len(changed_symbols) > MAX_SYMBOLS,
        "limitations": [
            "The diff must be made against the indexed commit; line numbers of the old side are matched to indexed symbols.",
            "Renamed files are matched by their old path only. New files have no indexed symbols to compare.",
            "Callers and tests come from static analysis: dynamic dispatch and callbacks are invisible.",
            "Only Python and JavaScript/TypeScript files are parsed into symbols; changes in other files appear under unindexed_files.",
        ],
    }