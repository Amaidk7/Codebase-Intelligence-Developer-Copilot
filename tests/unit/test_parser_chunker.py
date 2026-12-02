from app.services.chunker import build_chunks
from app.services.parser import parse_python

SRC = '''
import os
from app.db import save

class OrderService:
    """doc"""
    def create_order(self, data):
        def helper():
            return 1
        return save(data)

@router.post("/orders")
async def post_orders(payload):
    return OrderService().create_order(payload)
'''


def test_parser_symbols_routes_calls():
    parsed = parse_python(SRC, "app.orders")
    by_qn = {s.qualified_name: s for s in parsed.symbols}
    assert by_qn["app.orders.OrderService.create_order"].kind == "method"
    assert by_qn["app.orders.OrderService.create_order.helper"].kind == "function"
    assert by_qn["app.orders.post_orders"].route == "POST /orders"
    assert by_qn["app.orders.post_orders"].start_line == 12
    assert by_qn["app.orders.post_orders"].end_line == 14
    assert ("save", False) in by_qn["app.orders.OrderService.create_order"].calls
    assert ("create_order", True) in by_qn["app.orders.post_orders"].calls
    assert "app.db" in parsed.imports and "save" in parsed.imports


def test_chunks_follow_syntax_and_lines():
    parsed = parse_python(SRC, "app.orders")
    chunks = build_chunks("app/orders.py", "python", SRC, parsed)
    got = {(c.symbol, c.start_line, c.end_line) for c in chunks}
    assert ("app.orders.OrderService.create_order", 7, 10) in got
    assert ("app.orders.post_orders", 12, 14) in got
    assert ("app.orders.OrderService", 5, 6) in got          # class header
    assert all(c.symbol != "app.orders.OrderService.create_order.helper" for c in chunks)


def test_syntax_error_raises():
    import pytest
    with pytest.raises(SyntaxError):
        parse_python("def broken(:\n", "x")


def test_raw_fallback_has_no_symbol():
    chunks = build_chunks("a.js", "javascript", "const a = 1;\n", None)
    assert chunks[0].symbol_type == "raw" and chunks[0].symbol is None