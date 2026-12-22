import pytest
from fastapi.testclient import TestClient

from bikerebalancer import api, config, explain


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_MODE", "sample")
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'api.db'}")
    monkeypatch.setattr(config, "MODEL_PATH", tmp_path / "no-model.joblib")
    with TestClient(api.app) as test_client:
        yield test_client


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "model_loaded": False}


def test_stations_are_labelled_synthetic_and_scored(client):
    body = client.get("/stations").json()
    assert body["source"] == "synthetic sample"
    assert len(body["stations"]) == 40
    assert {s["status"] for s in body["stations"]} <= {"empty_risk", "full_risk", "warning", "ok"}


def test_plan_respects_the_van(client):
    plan = client.get("/plan").json()
    assert plan["optimised"]["stops"]
    assert all(0 <= s["load_after"] <= plan["capacity"] for s in plan["optimised"]["stops"])
    assert plan["optimised"]["stations_fixed"] >= plan["greedy"]["stations_fixed"]


def test_metrics(client):
    body = client.get("/metrics").json()
    assert body["offline_evaluation"] is None
    assert body["current_plan"]["at_risk"] >= body["current_plan"]["optimised"]["stations_fixed"]


def test_map_page_and_docs_are_served(client):
    assert "leaflet" in client.get("/").text
    assert client.get("/static/vendor/leaflet.js").status_code == 200
    assert client.get("/docs").status_code == 200


def test_explain_is_off_by_default(client):
    assert client.get("/plan/explain").status_code == 503


def test_explain_when_enabled_uses_the_llm_once(client, monkeypatch):
    calls = []
    monkeypatch.setattr(config, "EXPLAIN_ENABLED", True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setattr(explain, "explain", lambda plan: calls.append(plan) or "Short brief.")
    assert client.get("/plan/explain").json() == {"summary": "Short brief."}
    client.get("/plan/explain")
    assert len(calls) == 1
