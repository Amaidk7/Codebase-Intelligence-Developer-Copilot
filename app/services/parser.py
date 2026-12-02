import ast
from dataclasses import dataclass, field

HTTP_METHODS = {"get", "post", "put", "delete", "patch"}


@dataclass
class ParsedSymbol:
    name: str
    qualified_name: str
    kind: str  # module | class | function | method
    start_line: int
    end_line: int
    signature: str
    parent: str | None = None
    calls: list[tuple[str, bool]] = field(default_factory=list)  # (name, is_attribute_call)
    bases: list[str] = field(default_factory=list)
    route: str | None = None


@dataclass
class ParsedFile:
    symbols: list[ParsedSymbol]
    imports: list[str]


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        left = _dotted(node.value)
        return f"{left}.{node.attr}" if left else node.attr
    return ""


def _calls_in(fn: ast.AST) -> list[tuple[str, bool]]:
    found: list[tuple[str, bool]] = []
    for stmt in fn.body:  # decorators ko skip karne ke liye body se start
        for sub in ast.walk(stmt):
            if not isinstance(sub, ast.Call):
                continue
            if isinstance(sub.func, ast.Name):
                item = (sub.func.id, False)
            elif isinstance(sub.func, ast.Attribute):
                item = (sub.func.attr, True)
            else:
                continue
            if item not in found:
                found.append(item)
    return found


def _route(fn) -> str | None:
    for deco in fn.decorator_list:
        if (
            isinstance(deco, ast.Call)
            and isinstance(deco.func, ast.Attribute)
            and deco.func.attr in HTTP_METHODS
            and deco.args
            and isinstance(deco.args[0], ast.Constant)
            and isinstance(deco.args[0].value, str)
        ):
            return f"{deco.func.attr.upper()} {deco.args[0].value}"
    return None


def parse_python(source: str, module_name: str) -> ParsedFile:
    """SyntaxError raise ho sakta hai; caller usse parse_error me badalta hai."""
    tree = ast.parse(source)
    lines = source.splitlines()
    symbols = [
        ParsedSymbol(
            name=module_name.split(".")[-1], qualified_name=module_name, kind="module",
            start_line=1, end_line=max(len(lines), 1), signature=f"module {module_name}",
        )
    ]
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.append(node.module)
            imports.extend(a.name for a in node.names if a.name != "*")

    def visit(node: ast.AST, prefix: str, in_class: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qn = f"{prefix}.{child.name}"
                start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                route = _route(child)
                sig = lines[child.lineno - 1].strip()[:200]
                symbols.append(ParsedSymbol(
                    name=child.name, qualified_name=qn,
                    kind="method" if in_class else "function",
                    start_line=start, end_line=child.end_lineno or child.lineno,
                    signature=f"[{route}] {sig}" if route else sig,
                    parent=prefix, calls=_calls_in(child), route=route,
                ))
                visit(child, qn, False)
            elif isinstance(child, ast.ClassDef):
                qn = f"{prefix}.{child.name}"
                start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                symbols.append(ParsedSymbol(
                    name=child.name, qualified_name=qn, kind="class",
                    start_line=start, end_line=child.end_lineno or child.lineno,
                    signature=lines[child.lineno - 1].strip()[:200], parent=prefix,
                    bases=[b for b in (_dotted(x) for x in child.bases) if b],
                ))
                visit(child, qn, True)
            else:
                visit(child, prefix, in_class)

    visit(tree, module_name, False)
    return ParsedFile(symbols=symbols, imports=imports)