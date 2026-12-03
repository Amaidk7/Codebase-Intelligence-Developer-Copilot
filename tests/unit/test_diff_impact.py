from app.services.diff_impact import locate_symbols, parse_unified_diff

DIFF = """diff --git a/src/a.py b/src/a.py
index 111..222 100644
--- a/src/a.py
+++ b/src/a.py
@@ -10,3 +10,4 @@ def f():
     x = 1
-    y = 2
+    y = 3
+    z = 4
     return x
@@ -30,2 +30,2 @@ def g():
 a = 1
-b = 2
+b = 3
diff --git a/src/new.py b/src/new.py
new file mode 100644
--- /dev/null
+++ b/src/new.py
@@ -0,0 +1,2 @@
+print(1)
+print(2)
"""

SYMS = [
    {"qualified_name": "m", "kind": "module", "start_line": 1, "end_line": 100},
    {"qualified_name": "m.C", "kind": "class", "start_line": 5, "end_line": 40},
    {"qualified_name": "m.C.f", "kind": "method", "start_line": 10, "end_line": 20},
    {"qualified_name": "m.g", "kind": "function", "start_line": 50, "end_line": 60},
]


def test_parse_maps_old_side_lines_and_new_files():
    parsed = parse_unified_diff(DIFF)
    assert parsed["changed"] == {"src/a.py": [11, 31]}
    assert parsed["new_files"] == ["src/new.py"]


def test_removed_line_that_looks_like_a_header_is_not_a_header():
    diff = "--- a/q.sql\n+++ b/q.sql\n@@ -1,2 +1,1 @@\n--- old comment\n keep\n"
    assert parse_unified_diff(diff)["changed"] == {"q.sql": [1]}


def test_locate_symbols_prefers_innermost_with_module_fallback():
    names = {s["qualified_name"] for s in locate_symbols([12, 30, 55, 80], SYMS)}
    assert names == {"m.C.f", "m.C", "m.g", "m"}