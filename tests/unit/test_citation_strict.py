from app.services.answer import verify_citations

EVIDENCE = [{"path": "a.py", "start_line": 10, "end_line": 30}]


def test_pathlike_non_citation_is_flagged():
    ok, bad = verify_citations("See [a.py:L12-L20] and [src/x/sessions.Foo.bar].", EVIDENCE)
    assert not ok and bad == ["[src/x/sessions.Foo.bar]"]


def test_only_strict_citations_pass():
    ok, bad = verify_citations("See [a.py:L12-L20] and `code`.", EVIDENCE)
    assert ok and not bad


def test_bare_file_mention_is_flagged():
    ok, bad = verify_citations("See [a.py:L12-L20] and [b.py].", EVIDENCE)
    assert not ok and bad == ["[b.py]"]