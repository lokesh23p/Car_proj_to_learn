from backend.knowledge_graph.precedent_retrieval import score_candidate


def test_score_all_weights_sum_to_one():
    # max score: semantic=1.0, entity=1.0, policy confirmed, recency=0 days old
    s = score_candidate(semantic_sim=1.0, entity_overlap=1.0, policy_score=1.0, recency_days=0)
    assert abs(s - 1.0) < 1e-6


def test_score_zero_inputs():
    s = score_candidate(semantic_sim=0.0, entity_overlap=0.0, policy_score=0.0, recency_days=365)
    assert s < 0.1  # recency decay pulls it near zero but not exactly


def test_score_weights():
    # semantic dominates (0.6 weight)
    high = score_candidate(semantic_sim=1.0, entity_overlap=0.0, policy_score=0.0, recency_days=0)
    low  = score_candidate(semantic_sim=0.0, entity_overlap=1.0, policy_score=0.0, recency_days=0)
    assert high > low
