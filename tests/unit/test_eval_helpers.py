from app.services.retrieval import demote_tests
from evaluation.run_eval import matches, ranked_symbols, score


def test_matches_uses_dotted_suffix():
    assert matches("src.requests.sessions.Session.send", "Session.send")
    assert matches("a.b.Session", "Session")
    assert not matches("a.b.XSession", "Session")


def test_score_recall_and_mrr():
    ranked = ranked_symbols([{"symbol": "a.f"}, {"symbol": "a.f"}, {"symbol": "a.g"}])
    assert ranked == ["a.f", "a.g"]
    sc = score(ranked, ["g"])
    assert sc["recall@5"] == 1.0 and sc["mrr@8"] == 0.5


def test_demote_tests_only_when_question_has_no_test_word():
    rows = [{"id": 1, "path": "tests/test_x.py", "score": 0.03},
            {"id": 2, "path": "src/x.py", "score": 0.02}]
    assert demote_tests(rows, "how does x work")[0]["id"] == 2
    assert demote_tests(rows, "which tests cover x")[0]["id"] == 1