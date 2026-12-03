from app.services.chunker import build_chunks
from app.services.indexer import _build_relationships, _family, module_name_from_path
from app.services.parser_js import parse_js_ts

TS = '''import { save, load as ld } from "./db/store.js";
import Default from '../lib/thing';
const fs = require("fs-extra");

export interface Order { id: string }
export type Id = string;

export class OrderService extends BaseService {
  private repo = new Repo();
  create(data: Order) {
    const helper = () => ld(data);
    return save(this.repo.insert(data));
  }
  handler = async (req) => { return this.create(req.body); };
}

export const makeId = (n: number): Id => String(n);

export async function run() {
  const svc = new OrderService();
  svc.create({ id: "1" });
}
'''

JS = '''var res = module.exports = {};
res.send = function send(body) { return this.end(body); };
exports.json = (obj) => JSON.stringify(obj);
function plain() { return other(); }
'''


def by_qn(parsed):
    return {s.qualified_name: s for s in parsed.symbols}


def test_typescript_symbols_kinds_and_lines():
    parsed = parse_js_ts(TS, "src.orders", "src/orders.ts")
    s = by_qn(parsed)
    assert s["src.orders.Order"].kind == "interface"
    assert s["src.orders.Id"].kind == "type"
    assert s["src.orders.OrderService"].kind == "class"
    assert s["src.orders.OrderService"].bases == ["BaseService"]
    create = s["src.orders.OrderService.create"]
    assert create.kind == "method" and (create.start_line, create.end_line) == (10, 13)
    assert s["src.orders.OrderService.handler"].kind == "method"   # arrow-function class field
    assert s["src.orders.makeId"].kind == "function"               # exported arrow function
    assert ("save", False) in create.calls and ("insert", True) in create.calls
    assert ("OrderService", False) in s["src.orders.run"].calls    # new OrderService()


def test_imports_are_normalized_to_short_names():
    parsed = parse_js_ts(TS, "src.orders", "src/orders.ts")
    for name in ("store", "save", "load", "thing", "Default", "fs-extra"):
        assert name in parsed.imports


def test_commonjs_assignment_functions_are_symbols():
    parsed = parse_js_ts(JS, "lib.response", "lib/response.js")
    s = by_qn(parsed)
    assert s["lib.response.res.send"].name == "send"
    assert s["lib.response.exports.json"].kind == "function"
    assert ("other", False) in s["lib.response.plain"].calls


def test_syntax_error_raises_so_indexer_marks_parse_error():
    import pytest
    with pytest.raises(SyntaxError):
        parse_js_ts("function ( {", "x", "x.js")


def test_index_files_name_the_module_after_their_folder():
    parsed = parse_js_ts("export const a = 1;\n", "src.utils.index", "src/utils/index.ts")
    assert parsed.symbols[0].name == "utils"


def test_chunks_for_typescript_have_valid_line_ranges():
    parsed = parse_js_ts(TS, "src.orders", "src/orders.ts")
    n = len(TS.splitlines())
    chunks = build_chunks("src/orders.ts", "typescript", TS, parsed)
    assert chunks and all(1 <= c.start_line <= c.end_line <= n for c in chunks)
    got = {(c.symbol, c.start_line, c.end_line) for c in chunks}
    assert ("src.orders.OrderService.create", 10, 13) in got


def test_module_name_from_path_handles_all_extensions():
    assert module_name_from_path("src/utils/helper.ts") == "src.utils.helper"
    assert module_name_from_path("web/App.tsx") == "web.App"
    assert module_name_from_path("pkg/__init__.py") == "pkg"
    assert module_name_from_path("a/b.py") == "a.b"
    assert _family("a.py") == "py" and _family("a.ts") == "js"


class _FakeSession:
    def __init__(self):
        self.rows = []

    def execute(self, statement, params=None):
        if isinstance(params, list):
            self.rows.extend(params)


def test_python_and_js_symbols_with_same_name_are_not_linked():
    py = parse_js_ts("function save() {}\nfunction caller() { save(); }\n", "web.a", "web/a.ts")
    from app.services.parser import ParsedFile, ParsedSymbol
    py_sym = ParsedSymbol("save", "svc.save", "function", 1, 2, "def save()")
    py_file = ParsedFile([ParsedSymbol("svc", "svc", "module", 1, 2, ""), py_sym], [])
    all_symbols = [(1, "svc.py", py_file.symbols[0]), (2, "svc.py", py_sym)]
    for i, sym in enumerate(py.symbols, start=10):
        all_symbols.append((i, "web/a.ts", sym))
    session = _FakeSession()
    _build_relationships(session, 1, all_symbols, [])
    edges = {(r["s"], r["t"]) for r in session.rows}
    js_caller = next(i for i, p, sym in all_symbols if sym.name == "caller")
    js_save = next(i for i, p, sym in all_symbols if sym.name == "save" and p.endswith(".ts"))
    assert (js_caller, js_save) in edges    # JS caller -> JS save
    assert (js_caller, 2) not in edges      # but never to the Python save