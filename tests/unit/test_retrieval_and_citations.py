from app.services.answer import strip_invalid, verify_citations
from app.services.retrieval import reciprocal_rank_fusion, select_evidence
from app.services.textutil import expand_identifiers, extract_identifiers, query_terms

EVIDENCE = [{"path": "a.py", "start_line": 10, "end_line": 30}]


def test_rrf_prefers_chunk_present_in_both_lists():
    fused = reciprocal_rank_fusion([[{"id": 1}, {"id": 2}], [{"id": 2}, {"id": 3}]])
    assert fused[0]["id"] == 2


def test_identifier_expansion_and_terms():
    assert "create" in expand_identifiers("createOrder").split()
    terms = query_terms("Where is password reset handled?")
    assert "password" in terms and "where" not in terms
    assert "create_order" in extract_identifiers("what calls create_order?")


def test_select_evidence_removes_overlaps():
    a = {"id": 1, "path": "x.py", "start_line": 1, "end_line": 20, "score": 0.03}
    b = {"id": 2, "path": "x.py", "start_line": 10, "end_line": 30, "score": 0.02}
    c = {"id": 3, "path": "y.py", "start_line": 1, "end_line": 5, "score": 0.01}
    assert [r["id"] for r in select_evidence([a, b, c], [])] == [1, 3]


def test_valid_citation():
    ok, bad = verify_citations("See [a.py:L12-L20].", EVIDENCE)
    assert ok and not bad


def test_citation_outside_evidence_is_invalid():
    ok, bad = verify_citations("See [a.py:L1-L20].", EVIDENCE)
    assert not ok and bad == ["[a.py:L1-L20]"]


def test_unknown_file_and_missing_citations_are_invalid():
    assert not verify_citations("See [zzz.py:L12-L20].", EVIDENCE)[0]
    assert not verify_citations("No citations here.", EVIDENCE)[0]


def test_strip_invalid():
    assert "removed" in strip_invalid("x [a.py:L1-L2]", ["[a.py:L1-L2]"])