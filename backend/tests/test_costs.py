import pytest

from app import costs


def test_cost_counts_each_token_kind_once():
    m = 1_000_000
    assert costs.dollars("claude-sonnet-5-5", dict(input=m, output=m, cache_read=m, cache_write=m)) == pytest.approx(14.6)


def test_unknown_model_is_not_free():
    assert costs.dollars("mystery", {"input": 5}) is None
