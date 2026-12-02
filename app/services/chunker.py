import hashlib
from dataclasses import dataclass

from app.services.parser import ParsedFile

MAX_LINES = 120   # isse bada unit split hoga
WINDOW = 80       # raw fallback / split window size
RAW_CAP_LINES = 400


@dataclass
class Chunk:
    path: str
    language: str
    symbol: str | None
    symbol_type: str
    start_line: int
    end_line: int
    text: str
    content_hash: str


def _windows(start: int, end: int):
    s = start
    while s <= end:
        e = min(s + WINDOW - 1, end)
        yield s, e
        s = e + 1


def _make(path, language, symbol, symbol_type, lines, start, end) -> Chunk:
    text = "\n".join(lines[start - 1:end])
    return Chunk(path, language, symbol, symbol_type, start, end, text,
                 "sha256:" + hashlib.sha256(text.encode()).hexdigest())


def _emit(out, path, language, symbol, symbol_type, lines, start, end):
    if end - start + 1 > MAX_LINES:
        for s, e in _windows(start, end):
            out.append(_make(path, language, symbol, symbol_type, lines, s, e))
    else:
        out.append(_make(path, language, symbol, symbol_type, lines, start, end))


def build_chunks(path: str, language: str, source: str, parsed: ParsedFile | None) -> list[Chunk]:
    lines = source.splitlines()
    out: list[Chunk] = []
    if not lines:
        return out

    if parsed is None:
        # Bounded raw fallback (parse_error / unsupported language)
        for s, e in _windows(1, min(len(lines), RAW_CAP_LINES)):
            out.append(_make(path, language, None, "raw", lines, s, e))
        return out

    by_qn = {s.qualified_name: s for s in parsed.symbols}
    non_module = [s for s in parsed.symbols if s.kind != "module"]

    # 1) module header (imports, constants) = pehle def/class se pehle ki lines
    module = parsed.symbols[0]
    if non_module:
        header_end = min(s.start_line for s in non_module) - 1
        if header_end >= 1 and "\n".join(lines[:header_end]).strip():
            _emit(out, path, language, module.qualified_name, "module", lines,
                  1, min(header_end, MAX_LINES))
    else:
        _emit(out, path, language, module.qualified_name, "module", lines, 1, len(lines))

    # 2) functions / methods / classes
    for sym in non_module:
        parent = by_qn.get(sym.parent or "")
        if sym.kind in ("function", "method") and parent and parent.kind in ("function", "method"):
            continue  # nested function parent ke chunk me already hai
        if sym.kind == "class":
            children = [c for c in non_module if c.parent == sym.qualified_name]
            if children:
                header_end = min(c.start_line for c in children) - 1
                if header_end >= sym.start_line:
                    _emit(out, path, language, sym.qualified_name, "class", lines,
                          sym.start_line, header_end)
                continue
        _emit(out, path, language, sym.qualified_name, sym.kind, lines,
              sym.start_line, sym.end_line)
    return out


def embed_text(chunk: Chunk) -> str:
    """Embedding model ko ye text diya jaata hai (context ke saath, max ~2000 chars)."""
    return f"File: {chunk.path}\nSymbol: {chunk.symbol or ''}\n{chunk.text}"[:2000]