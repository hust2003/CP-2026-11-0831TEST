"""场景 CRUD 端点的契约测试。"""

from __future__ import annotations

import json
import os
import tempfile

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestration.api.main import app
from orchestration.api.routes.scenario import _load_registry

SAMPLE_SCENARIO = {
    "meta": {
        "id": "test-001",
        "name": "Test Scenario",
        "description": "Created during testing",
        "base_preset": "default",
        "created": "2026-06-19",
        "tags": ["test"],
    },
    "spatial": {
        "zones": [
            {
                "id": "zone_a",
                "name": "Zone A",
                "building_archetypes": [],
                "siting": {},
                "existing_sources": {},
            }
        ],
        "network": {"pipes": [], "pump_max_head_m": 50.0, "pump_efficiency": 0.72},
        "heat_source_sites": [],
    },
    "temporal": {
        "heating_season": {"start": "11-15", "end": "03-01"},
        "time_resolution_h": 1,
        "n_typical_days": 12,
    },
    "comfort": {"T_min": 18.0, "T_max": 22.0},
    "economic": {
        "discount_rate": 0.05,
        "fuel_prices": {
            "natural_gas_CNY_per_MWh": 200.0,
            "biomass_CNY_per_MWh": 180.0,
            "coal_CNY_per_MWh": 120.0,
        },
        "electricity_price_CNY_per_MWh": 600.0,
        "grid_emission_factor_tCO2_per_MWh": 0.6,
        "electricity_price_profile": None,
        "carbon_price_CNY_per_tCO2": 0.0,
    },
    "network_params": {
        "supply_temp_C": 75.0,
        "return_temp_C": 45.0,
        "ground_temp_C": 10.0,
        "heat_loss_coefficient_W_per_mK_default": 0.6,
    },
    "technologies": {
        "sources": {
            "coal_chp": {"enabled": True, "is_existing": True, "overrides": {}},
        },
        "storage": {
            "water_tank": {"enabled": True, "is_existing": False, "overrides": {}},
        },
    },
    "optimization": {"pareto": False, "pareto_points": 10, "solver_timeout_s": 600},
    "demand_source": "physics",
}


@pytest.fixture
def client():
    """Provide a TestClient with an isolated config directory and registry."""
    # The registry loader caches per-process; pointing it at a fresh temp
    # file must not serve stale entries from a previous test, so reset the
    # cache before each test.
    _load_registry.cache_clear()
    with tempfile.TemporaryDirectory() as tmpdir:
        registry = os.path.join(tmpdir, "scenarios.yaml")
        # Start each test from an empty registry so list/create/delete are
        # deterministic and never pollute the real data/config/scenarios.yaml.
        with open(registry, "w", encoding="utf-8") as f:
            f.write("scenarios: []\n")
        old_cfg = os.environ.get("THERMANEXUS_CONFIG_DIR")
        old_reg = os.environ.get("THERMANEXUS_REGISTRY_PATH")
        os.environ["THERMANEXUS_CONFIG_DIR"] = tmpdir
        os.environ["THERMANEXUS_REGISTRY_PATH"] = registry
        with TestClient(app) as c:
            yield c
        if old_cfg is not None:
            os.environ["THERMANEXUS_CONFIG_DIR"] = old_cfg
        else:
            os.environ.pop("THERMANEXUS_CONFIG_DIR", None)
        if old_reg is not None:
            os.environ["THERMANEXUS_REGISTRY_PATH"] = old_reg
        else:
            os.environ.pop("THERMANEXUS_REGISTRY_PATH", None)


class TestCreateScenario:
    """POST /scenario tests."""

    def test_create_json_success(self, client):
        resp = client.post("/scenario", json=SAMPLE_SCENARIO)
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == "test-001"
        assert data["status"] == "ok"

    def test_create_yaml_success(self, client):
        yaml_body = yaml.dump(SAMPLE_SCENARIO, allow_unicode=True)
        resp = client.post(
            "/scenario",
            content=yaml_body,
            headers={"Content-Type": "application/x-yaml"},
        )
        assert resp.status_code == 200
        assert resp.json()["id"] == "test-001"

    def test_create_duplicate_id_updates_registry_not_duplicates(self, client):
        resp1 = client.post("/scenario", json=SAMPLE_SCENARIO)
        assert resp1.status_code == 200
        updated = {
            **SAMPLE_SCENARIO,
            "meta": {**SAMPLE_SCENARIO["meta"], "name": "test-001 v2"},
        }
        resp2 = client.post("/scenario", json=updated)
        assert resp2.status_code == 200
        listing = client.get("/scenario").json()
        assert len(listing) == 1
        assert listing[0]["id"] == "test-001"
        assert listing[0]["name"] == "test-001 v2"

    def test_create_invalid_json_syntax(self, client):
        resp = client.post(
            "/scenario",
            content="not valid json {{{",
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 422

    def test_create_missing_required_fields(self, client):
        resp = client.post("/scenario", json={"meta": {"id": "bad"}})
        assert resp.status_code == 422

    def test_create_path_traversal_rejected(self, client):
        """Scenario ID with path separators is rejected with 400."""
        bad = json.loads(json.dumps(SAMPLE_SCENARIO))
        bad["meta"]["id"] = "etc/passwd"
        resp = client.post("/scenario", json=bad)
        assert resp.status_code == 400
        assert "Invalid scenario ID" in resp.json()["detail"]

    def test_create_path_traversal_dotdot_rejected(self, client):
        """Scenario ID with '../' is rejected with 400."""
        bad = json.loads(json.dumps(SAMPLE_SCENARIO))
        bad["meta"]["id"] = "../escape"
        resp = client.post("/scenario", json=bad)
        assert resp.status_code == 400
        assert "Invalid scenario ID" in resp.json()["detail"]


class TestListScenarios:
    """GET /scenario tests."""

    def test_list_empty(self, client):
        resp = client.get("/scenario")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_list_after_create(self, client):
        client.post("/scenario", json=SAMPLE_SCENARIO)
        resp = client.get("/scenario")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) >= 1
        assert data[0]["id"] == "test-001"
        assert data[0]["name"] == "Test Scenario"


class TestGetScenario:
    """GET /scenario/{id} tests."""

    def test_get_json(self, client):
        client.post("/scenario", json=SAMPLE_SCENARIO)
        resp = client.get("/scenario/test-001")
        assert resp.status_code == 200
        data = resp.json()
        assert data["meta"]["id"] == "test-001"

    def test_get_yaml_format(self, client):
        client.post("/scenario", json=SAMPLE_SCENARIO)
        resp = client.get("/scenario/test-001?format=yaml")
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/x-yaml"

    def test_get_404(self, client):
        resp = client.get("/scenario/nonexistent")
        assert resp.status_code == 404

    def test_get_path_traversal_rejected(self, client):
        """GET with path traversal in ID is rejected."""
        resp = client.get("/scenario/etc%2Fpasswd")  # URL-encoded /
        assert resp.status_code in (400, 404)


class TestUpdateScenario:
    """PUT /scenario/{id} tests."""

    def test_update_success(self, client):
        client.post("/scenario", json=SAMPLE_SCENARIO)
        updated = json.loads(json.dumps(SAMPLE_SCENARIO))
        updated["meta"]["name"] = "Updated Name"
        resp = client.put("/scenario/test-001", json=updated)
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}
        # Verify persistence
        get_resp = client.get("/scenario/test-001")
        assert get_resp.json()["meta"]["name"] == "Updated Name"

    def test_update_yaml(self, client):
        client.post("/scenario", json=SAMPLE_SCENARIO)
        updated = json.loads(json.dumps(SAMPLE_SCENARIO))
        updated["meta"]["name"] = "YAML Updated"
        yaml_body = yaml.dump(updated, allow_unicode=True)
        resp = client.put(
            "/scenario/test-001",
            content=yaml_body,
            headers={"Content-Type": "application/x-yaml"},
        )
        assert resp.status_code == 200

    def test_update_id_mismatch(self, client):
        client.post("/scenario", json=SAMPLE_SCENARIO)
        mismatched = json.loads(json.dumps(SAMPLE_SCENARIO))
        mismatched["meta"]["id"] = "different-id"
        resp = client.put("/scenario/test-001", json=mismatched)
        assert resp.status_code == 400
        assert "does not match" in resp.json()["detail"]

    def test_update_nonexistent_creates(self, client):
        """PUT to nonexistent id with matching body creates the scenario."""
        body = json.loads(json.dumps(SAMPLE_SCENARIO))
        body["meta"]["id"] = "nonexistent"
        resp = client.put("/scenario/nonexistent", json=body)
        assert resp.status_code == 200

    def test_update_invalid_schema(self, client):
        client.post("/scenario", json=SAMPLE_SCENARIO)
        resp = client.put("/scenario/test-001", json={"invalid": "schema"})
        assert resp.status_code == 422


class TestDeleteScenario:
    """DELETE /scenario/{id} tests."""

    def test_delete_success(self, client):
        client.post("/scenario", json=SAMPLE_SCENARIO)
        resp = client.delete("/scenario/test-001")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}
        # Verify deletion
        get_resp = client.get("/scenario/test-001")
        assert get_resp.status_code == 404

    def test_delete_404(self, client):
        resp = client.delete("/scenario/nonexistent")
        assert resp.status_code == 404

    def test_delete_path_traversal_rejected(self, client):
        resp = client.delete("/scenario/etc%2Fpasswd")
        assert resp.status_code in (400, 404)
