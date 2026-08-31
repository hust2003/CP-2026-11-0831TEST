"""Tests for POST /api/compare — three-route comparison.

The comparison pipeline runs multiple LP solves under the hood (~minutes
for a real scenario), so these tests mock the heavy
``_run_compare_pipeline()`` helper and assert on the route contract
(shape, camelCase serialisation, status propagation).
"""

from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from orchestration.api.main import app
from orchestration.api.routes import compare as compare_module

CLIENT = TestClient(app)

SCENARIO_ID = "virtual-small-001"


def _pipeline_result(status: str = "optimal") -> dict:
    """Minimal pipeline result mirroring ``_run_compare_pipeline`` output."""
    return {
        "scenario_id": SCENARIO_ID,
        "routes": [
            {
                "route_type": "large_network",
                "status": status,
                "total_cost_cny": 1_500_000.0,
                "total_emission_tco2": 500.0,
                "solve_time_s": 2.5,
                "reuse_score": 0.62,
                "reuse_breakdown": {
                    "spatial": 0.9,
                    "temporal": 0.4,
                    "temperature": 0.8,
                    "economic": 0.5,
                },
            },
            {
                "route_type": "district",
                "status": status,
                "total_cost_cny": 1_200_000.0,
                "total_emission_tco2": 450.0,
                "solve_time_s": 1.8,
                "reuse_score": 0.55,
                "reuse_breakdown": None,
            },
            {
                "route_type": "distributed",
                "status": status,
                "total_cost_cny": 1_800_000.0,
                "total_emission_tco2": 300.0,
                "solve_time_s": 1.2,
                "reuse_score": 0.3,
                "reuse_breakdown": {
                    "spatial": 0.5,
                    "temporal": 0.2,
                    "temperature": 0.1,
                    "economic": 0.4,
                },
            },
        ],
        "pareto_front": [
            {
                "route_type": "large_network",
                "status": status,
                "total_cost_cny": 1_500_000.0,
                "total_emission_tco2": 500.0,
                "solve_time_s": 2.5,
                "reuse_score": 0.62,
                "reuse_breakdown": {
                    "spatial": 0.9,
                    "temporal": 0.4,
                    "temperature": 0.8,
                    "economic": 0.5,
                },
            },
            {
                "route_type": "distributed",
                "status": status,
                "total_cost_cny": 1_800_000.0,
                "total_emission_tco2": 300.0,
                "solve_time_s": 1.2,
                "reuse_score": 0.3,
                "reuse_breakdown": {
                    "spatial": 0.5,
                    "temporal": 0.2,
                    "temperature": 0.1,
                    "economic": 0.4,
                },
            },
        ],
    }


def test_compare_returns_three_routes() -> None:
    """POST /api/compare returns 200 with 3 routes + Pareto front."""
    with patch.object(
        compare_module,
        "_run_compare_pipeline",
        return_value=_pipeline_result(),
    ):
        resp = CLIENT.post("/compare", json={"scenarioId": SCENARIO_ID})

    assert resp.status_code == 200
    data = resp.json()

    # camelCase serialisation (alias_generator=to_camel)
    assert "scenarioId" in data
    assert data["scenarioId"] == SCENARIO_ID
    assert "routes" in data
    assert "paretoFront" in data
    assert len(data["routes"]) == 3
    assert len(data["paretoFront"]) == 2

    # Verify camelCase fields on route results
    first = data["routes"][0]
    assert "routeType" in first
    assert "totalCostCNY" in first
    assert "totalEmissionTCO2" in first
    assert "solveTimeS" in first
    assert first["routeType"] == "large_network"
    assert first["totalCostCNY"] == 1_500_000.0
    assert first["totalEmissionTCO2"] == 500.0
    assert first["solveTimeS"] == 2.5

    # Verify reuse fields (利旧第三轴) serialisation
    assert "reuseScore" in first
    assert "reuseBreakdown" in first
    assert first["reuseScore"] == 0.62
    assert first["reuseBreakdown"] == {
        "spatial": 0.9,
        "temporal": 0.4,
        "temperature": 0.8,
        "economic": 0.5,
    }
    # None breakdown serialises as null (nullable contract)
    assert data["routes"][1]["reuseBreakdown"] is None

    # Pareto front is sorted by cost ascending
    pareto = data["paretoFront"]
    assert pareto[0]["totalCostCNY"] <= pareto[1]["totalCostCNY"]


def test_compare_scenario_not_found() -> None:
    """Unknown scenario -> 404."""
    resp = CLIENT.post("/compare", json={"scenarioId": "does-not-exist-xyz"})
    assert resp.status_code == 404


def test_compare_internal_error_is_500() -> None:
    """Unexpected pipeline exception -> 500."""

    def _boom(_scenario_id: str, _routes, _timeout: int) -> dict:
        raise RuntimeError("solver crashed")

    with patch.object(
        compare_module,
        "_run_compare_pipeline",
        side_effect=_boom,
    ):
        resp = CLIENT.post("/compare", json={"scenarioId": SCENARIO_ID})

    assert resp.status_code == 500
    assert "solver crashed" in resp.json()["detail"]


def test_compare_accepts_custom_routes() -> None:
    """Custom ``routes`` parameter is forwarded to the pipeline."""
    with patch.object(
        compare_module,
        "_run_compare_pipeline",
        return_value=_pipeline_result(),
    ) as mock_pipeline:
        resp = CLIENT.post(
            "/compare",
            json={"scenarioId": SCENARIO_ID, "routes": ["large_network"]},
        )

    assert resp.status_code == 200
    # Verify the routes parameter was forwarded
    call_args = mock_pipeline.call_args
    assert call_args[0][1] == ["large_network"]
