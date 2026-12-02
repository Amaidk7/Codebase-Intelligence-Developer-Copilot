from app.services.retrieval import should_abstain

LOW = {"best_dense": 0.2, "has_keyword": True, "has_symbol": False}


def test_abstains_on_low_dense_even_if_keywords_match():
    assert should_abstain([{"id": 1}], LOW)


def test_no_abstain_with_symbol_hit_or_high_dense():
    assert not should_abstain([{"id": 1}], {**LOW, "has_symbol": True})
    assert not should_abstain([{"id": 1}], {**LOW, "best_dense": 0.6})


def test_abstains_when_no_evidence():
    assert should_abstain([], LOW)