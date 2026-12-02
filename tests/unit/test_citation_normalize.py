from app.services.answer import build_user_prompt, normalize_citations, verify_citations

EVIDENCE = [{"path": "a.py", "start_line": 10, "end_line": 30, "symbol": "a.f", "chunk_text": "x"}]


def test_normalizes_common_wrong_formats():
    assert normalize_citations('[a.py:lines="12-20"]') == "[a.py:L12-L20]"
    assert normalize_citations("[a.py:L12-20]") == "[a.py:L12-L20]"
    assert normalize_citations("[a.py:L12-L20]") == "[a.py:L12-L20]"


def test_does_not_touch_non_citations():
    assert normalize_citations("see [note:5-6]") == "see [note:5-6]"


def test_normalized_citation_is_still_range_checked():
    ok, _ = verify_citations(normalize_citations('[a.py:lines="12-20"]'), EVIDENCE)
    assert ok
    ok, bad = verify_citations(normalize_citations('[a.py:lines="1-20"]'), EVIDENCE)
    assert not ok and bad


def test_prompt_shows_exact_cite_as_value():
    prompt = build_user_prompt("q", EVIDENCE, [], "qa")
    assert 'cite_as="[a.py:L10-L30]"' in prompt