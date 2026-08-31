"""POST /pareto 端点的集成测试。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from orchestration.api.main import app

client = TestClient(app)


def test_pareto_requires_scenario_id():
    """POST /pareto with empty body returns 422."""
    response = client.post("/pareto", json={})
    assert response.status_code == 422


def test_pareto_missing_scenario_returns_error():
    """POST /pareto with nonexistent scenario returns 404."""
    response = client.post("/pareto", json={"scenario_id": "nonexistent"})
    assert response.status_code == 404


@pytest.mark.slow
def test_pareto_real_smoke():
    """Real (unmocked) Pareto front on virtual-small-001.

    Exercises the fixed pipeline (run_scenario_pipeline + enriched
    epsilon-constraint sweep) end to end.  n_points=3 → 5 serial LP
    solves on the 4-zone scenario (~10-40s).
    """
    from pathlib import Path

    scenario_dir = Path("data/derived/virtual-small-001")
    if not (scenario_dir / "scenario.json").exists():
        pytest.skip("virtual-small-001 scenario not present")

    response = client.post(
        "/pareto", json={"scenario_id": "virtual-small-001", "n_points": 3}
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["scenario_id"] == "virtual-small-001"
    assert len(data["points"]) >= 2, "Pareto front should have ≥2 non-dominated points"
    for pt in data["points"]:
        assert pt["cost_cny"] > 0
        assert pt["emission_tco2"] >= 0
        assert isinstance(pt["capacities"], dict)
        assert 0.0 <= pt["renewable_share"] <= 1.0
        assert pt["lcoh_cny_per_mwh"] >= 0

    # Cost must be monotonic vs emission along the front (sorted by emission).
    costs = [pt["cost_cny"] for pt in data["points"]]
    emissions = [pt["emission_tco2"] for pt in data["points"]]
    assert costs == sorted(costs, reverse=True) or costs == sorted(costs), (
        "Pareto cost should be monotone in emission"
    )
    assert emissions == sorted(emissions)
