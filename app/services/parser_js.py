"""JavaScript / TypeScript parsing with Tree-sitter (same output shape as the Python parser)."""
from __future__ import annotations

from functools import lru_cache

from app.services.parser import ParsedFile, ParsedSymbol

FUNCTION_VALUE_TYPES = {"arrow_function", "function_expression", "function", "generator_function"}
FUNCTION_DECL_TYPES = {"function_declaration", "generator_function_declaration"}
CLASS_TYPES = {"class_declaration", "abstract_class_declaration"}
TYPE_DECL_KINDS = {"interface_declaration": "interface", "type_alias_declaration": "type",
                   "enum_declaration": "enum"}
KNOWN_EXTENSIONS = (".tsx", ".ts", ".jsx", ".js", ".mjs", ".cjs", ".json")


@lru_cache(maxsize=None)
def _parser_for(kind: str):
    """kind: 'javascript' | 'typescript' | 'tsx'. Imports yahin hain taaki app tree-sitter ke bina bhi load ho."""
    from tree_sitter import Language, Parser

    if kind == "javascript":
        import tree_sitter_javascript as grammar
        language = Language(grammar.language())
    elif kind == "typescript":
        import tree_sitter_typescript as grammar
        language = Language(grammar.language_typescript())
    else:
        import tree_sitter_typescript as grammar
        language = Language(grammar.language_tsx())
    return Parser(language)


def _grammar_for(path: str) -> str:
    if path.endswith(".tsx"):
        return "tsx"
    if path.endswith(".ts"):
        return "typescript"
    return "javascript"


def _text(node) -> str:
    return node.text.decode("utf-8", errors="replace") if node is not None else ""


def _normalize_module(source: str) -> str:
    """'./utils/helper.js' -> 'helper', '@scope/pkg' -> 'pkg'."""
    parts = [p for p in source.strip("'\"` ").split("/") if p not in ("", ".", "..")]
    if not parts:
        return ""
    name = parts[-1]
    for ext in KNOWN_EXTENSIONS:
        if name.endswith(ext):
            name = name[: -len(ext)]
            break
    return name


def _collect_calls(node) -> list[tuple[str, bool]]:
    found: list[tuple[str, bool]] = []
    stack = [node]
    while stack:
        cur = stack.pop()
        if cur.type == "call_expression":
            fn = cur.child_by_field_name("function")
            item = None
            if fn is not None and fn.type == "identifier":
                if _text(fn) != "require":
                    item = (_text(fn), False)
            elif fn is not None and fn.type == "member_expression":
                item = (_text(fn.child_by_field_name("property")), True)
            if item and item[0] and item not in found:
                found.append(item)
        elif cur.type == "new_expression":
            ctor = cur.child_by_field_name("constructor")
            if ctor is not None and ctor.type == "identifier":
                item = (_text(ctor), False)
                if item not in found:
                    found.append(item)
        stack.extend(reversed(cur.children))
    return found


def _collect_imports(root) -> list[str]:
    names: list[str] = []

    def add(value: str) -> None:
        if value and value not in names:
            names.append(value)

    stack = [root]
    while stack:
        cur = stack.pop()
        if cur.type in ("import_statement", "export_statement"):
            source = cur.child_by_field_name("source")
            if source is not None:
                add(_normalize_module(_text(source)))
            if cur.type == "import_statement":
                inner = [n for n in _descendants(cur) if n.type == "import_specifier"]
                for spec in inner:
                    add(_text(spec.child_by_field_name("name")))
                for child in cur.children:
                    if child.type == "import_clause":
                        for sub in child.children:
                            if sub.type == "identifier":  # default import
                                add(_text(sub))
        elif cur.type == "call_expression":
            fn = cur.child_by_field_name("function")
            args = cur.child_by_field_name("arguments")
            if fn is not None and _text(fn) == "require" and args is not None:
                for arg in args.children:
                    if arg.type == "string":
                        add(_normalize_module(_text(arg)))
        stack.extend(reversed(cur.children))
    return names


def _descendants(node):
    stack = list(node.children)
    while stack:
        cur = stack.pop()
        yield cur
        stack.extend(cur.children)


def parse_js_ts(source: str, module_name: str, path: str) -> ParsedFile:
    """SyntaxError raise karta hai agar Tree-sitter ko syntax errors mile (caller parse_error me badalta hai)."""
    tree = _parser_for(_grammar_for(path)).parse(source.encode("utf-8"))
    root = tree.root_node
    if root.has_error:
        raise SyntaxError("tree-sitter reported syntax errors")

    lines = source.splitlines()
    parts = module_name.split(".")
    short = parts[-2] if parts[-1] == "index" and len(parts) > 1 else parts[-1]  # utils/index.ts -> "utils"
    symbols = [ParsedSymbol(
        name=short, qualified_name=module_name, kind="module",
        start_line=1, end_line=max(len(lines), 1), signature=f"module {module_name}")]

    def line_of(node) -> int:
        return node.start_point[0] + 1

    def signature(node) -> str:
        return lines[node.start_point[0]].strip()[:200] if node.start_point[0] < len(lines) else ""

    def add(name: str, qn: str, kind: str, outer, body, parent: str, bases=None) -> None:
        symbols.append(ParsedSymbol(
            name=name, qualified_name=qn, kind=kind,
            start_line=line_of(outer), end_line=outer.end_point[0] + 1,
            signature=signature(outer), parent=parent,
            calls=_collect_calls(body) if kind in ("function", "method") and body is not None else [],
            bases=bases or []))

    def class_bases(cls) -> list[str]:
        bases: list[str] = []
        for child in cls.children:
            if child.type == "class_heritage":
                for sub in _descendants(child):
                    if sub.type in ("identifier", "type_identifier"):
                        bases.append(_text(sub))
                    elif sub.type == "member_expression":
                        bases.append(_text(sub.child_by_field_name("property")))
        return list(dict.fromkeys(b for b in bases if b))

    def handle(node, prefix: str, in_class: bool, outer) -> bool:
        """Declaration ho to symbol jodta hai aur True deta hai (recursion uska apna hai)."""
        t = node.type
        if t in FUNCTION_DECL_TYPES:
            name = _text(node.child_by_field_name("name"))
            if not name:
                return False
            qn = f"{prefix}.{name}"
            add(name, qn, "function", outer, node.child_by_field_name("body"), prefix)
            walk(node.child_by_field_name("body"), qn, False)
            return True
        if t in CLASS_TYPES:
            name = _text(node.child_by_field_name("name"))
            if not name:
                return False
            qn = f"{prefix}.{name}"
            add(name, qn, "class", outer, None, prefix, bases=class_bases(node))
            walk(node.child_by_field_name("body"), qn, True)
            return True
        if t in TYPE_DECL_KINDS:
            name = _text(node.child_by_field_name("name"))
            if not name:
                return False
            add(name, f"{prefix}.{name}", TYPE_DECL_KINDS[t], outer, None, prefix)
            return True
        if t == "method_definition":
            name = _text(node.child_by_field_name("name"))
            if not name:
                return False
            qn = f"{prefix}.{name}"
            add(name, qn, "method", node, node.child_by_field_name("body"), prefix)
            walk(node.child_by_field_name("body"), qn, False)
            return True
        if t in ("field_definition", "public_field_definition"):
            value = node.child_by_field_name("value")
            name_node = node.child_by_field_name("name") or node.child_by_field_name("property")
            if value is not None and value.type in FUNCTION_VALUE_TYPES and name_node is not None:
                name = _text(name_node)
                qn = f"{prefix}.{name}"
                add(name, qn, "method", node, value.child_by_field_name("body") or value, prefix)
                walk(value, qn, False)
                return True
            return False
        if t in ("lexical_declaration", "variable_declaration"):
            handled = False
            for decl in node.children:
                if decl.type != "variable_declarator":
                    continue
                value = decl.child_by_field_name("value")
                name_node = decl.child_by_field_name("name")
                if value is not None and value.type in FUNCTION_VALUE_TYPES and name_node is not None \
                        and name_node.type == "identifier":
                    name = _text(name_node)
                    qn = f"{prefix}.{name}"
                    add(name, qn, "function", outer, value.child_by_field_name("body") or value, prefix)
                    walk(value, qn, False)
                    handled = True
            return handled
        if t == "expression_statement":  # res.send = function send(body) { ... }   (CommonJS style)
            expr = node.children[0] if node.children else None
            if expr is not None and expr.type == "assignment_expression":
                left, right = expr.child_by_field_name("left"), expr.child_by_field_name("right")
                if left is not None and left.type == "member_expression" and right is not None \
                        and right.type in FUNCTION_VALUE_TYPES:
                    left_text = _text(left)[:80]
                    name = _text(left.child_by_field_name("property"))
                    qn = f"{prefix}.{left_text}"
                    add(name, qn, "function", outer, right.child_by_field_name("body") or right, prefix)
                    walk(right, qn, False)
                    return True
            return False
        return False

    def walk(node, prefix: str, in_class: bool) -> None:
        if node is None:
            return
        for child in node.children:
            if child.type == "export_statement":
                inner = [c for c in child.children if c.is_named and c.type != "decorator"]
                done = False
                for c in inner:
                    done = handle(c, prefix, in_class, child) or done
                if not done:
                    walk(child, prefix, in_class)
            elif not handle(child, prefix, in_class, child):
                walk(child, prefix, in_class)

    walk(root, module_name, False)
    return ParsedFile(symbols=symbols, imports=_collect_imports(root))