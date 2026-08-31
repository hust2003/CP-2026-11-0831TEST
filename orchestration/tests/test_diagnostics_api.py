"""Tests for POST /api/diagnostics — energy-efficiency diagnostics.

The diagnostics pipeline runs the investment LP under the hood (~20s
for a real scenario), so these tests mock the heavy
``_run_diagnostics_pipeline()`` helper and assert on the route contract
(shape, camelCase serialisation, field presence).
"""

from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from orchestration.api.main import app
from orchestration.api.routes import diagnostics as diagnostics_module

CLIENT = TestClient(app)

SCENARIO_ID = "virtual-small-001"


def _pipeline_result() -> dict:
    """Minimal pipeline result mirroring ``_run_diagnostics_pipeline`` output."""
    return {
        "scenario_id": SCENARIO_ID,
        "constraint_violations": [
            {
                "constraint_name": "thermal_balance[0,zone_a]",
                "timestep": 0,
                "zone": "zone_a",
                "severity": 0.05,
            },
        ],
        "source_utilization": {
            "gas_boiler": 0.75,
            "air_source_hp": 0.45,
        },
        "network_efficiency": 0.85,
        "anomalies": [
            {
                "device_type": "source",
                "device_id": "air_source_hp",
                "anomaly_type": "under_utilized",
                "description": "利用率 45.0% 低于 30%",
                "severity": 0.55,
            },
        ],
    }


def test_diagnostics_returns_report() -> None:
    """POST /api/diagnostics returns 200 with diagnostics report."""
    with patch.object(
        diagnostics_module,
        "_run_diagnostics_pipeline",
        return_value=_pipeline_result(),
    ):
        resp = CLIENT.post("/diagnostics", json={"scenarioId": SCENARIO_ID})

    assert resp.status_code == 200
    data = resp.json()

    # camelCase serialisation (alias_generator=to_camel)
    assert "scenarioId" in data
    assert data["scenarioId"] == SCENARIO_ID
    assert "constraintViolations" in data
    assert "sourceUtilization" in data
    assert "networkEfficiency" in data
    assert "anomalies" in data

    # Constraint violations
    violations = data["constraintViolations"]
    assert len(violations) == 1
    assert "constraintName" in violations[0]
    assert violations[0]["constraintName"] == "thermal_balance[0,zone_a]"
    assert violations[0]["severity"] == 0.05

    # Source utilization
    assert data["sourceUtilization"]["gas_boiler"] == 0.75
    assert data["sourceUtilization"]["air_source_hp"] == 0.45

    # Network efficiency
    assert data["networkEfficiency"] == 0.85

    # Anomalies
    anomalies = data["anomalies"]
    assert len(anomalies) == 1
    assert "deviceType" in anomalies[0]
    assert "deviceId" in anomalies[0]
    assert "anomalyType" in anomalies[0]
    assert anomalies[0]["deviceType"] == "source"
    assert anomalies[0]["deviceId"] == "air_source_hp"
    assert anomalies[0]["anomalyType"] == "under_utilized"


def test_diagnostics_scenario_not_found() -> None:
    """Unknown scenario -> 404."""
    resp = CLIENT.post("/diagnostics", json={"scenarioId": "does-not-exist-xyz"})
    assert resp.status_code == 404


def test_diagnostics_internal_error_is_500() -> None:
    """Unexpected pipeline exception -> 500."""

    def _boom(_scenario_id: str) -> dict:
        raise RuntimeError("solver crashed")

    with patch.object(
        diagnostics_module,
        "_run_diagnostics_pipeline",
        side_effect=_boom,
    ):
        resp = CLIENT.post("/diagnostics", json={"scenarioId": SCENARIO_ID})

    assert resp.status_code == 500
    assert "solver crashed" in resp.json()["detail"]


def test_diagnostics_empty_result() -> None:
    """Empty diagnostics (no violations, no anomalies) still returns 200."""
    empty_result = {
        "scenario_id": SCENARIO_ID,
        "constraint_violations": [],
        "source_utilization": {},
        "network_efficiency": 0.85,
        "anomalies": [],
    }
    with patch.object(
        diagnostics_module,
        "_run_diagnostics_pipeline",
        return_value=empty_result,
    ):
        resp = CLIENT.post("/diagnostics", json={"scenarioId": SCENARIO_ID})

    assert resp.status_code == 200
    data = resp.json()
    assert data["constraintViolations"] == []
    assert data["anomalies"] == []
