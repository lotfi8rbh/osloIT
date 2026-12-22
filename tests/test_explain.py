from types import SimpleNamespace

import pytest

from bikerebalancer import explain

PLAN = {"at_risk": 2, "optimised": {"stops": [], "distance_km": 0.0}}


def fake_client(stop_reason, text):
    response = SimpleNamespace(
        stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)] if text else []
    )
    create = lambda **kwargs: response  # noqa: E731
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))


def test_returns_the_text():
    assert explain.explain(PLAN, fake_client("end_turn", "Two stations.")) == "Two stations."


def test_a_refusal_becomes_an_error():
    with pytest.raises(explain.ExplainError):
        explain.explain(PLAN, fake_client("refusal", ""))
