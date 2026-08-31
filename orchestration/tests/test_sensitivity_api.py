"""Tests for POST /sensitivity — one-dimensional parameter sweep.

The heavy LP pipeline is mocked at the solve_fn / pipeline level; the
tests assert the route contract (shape, camelCase serialisation, status
propagation) plus the parameter-injection mechanics (scenario copy +
temp-file rewrite, original scenario untouched).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from orchestration.api.main import app
from orchestration.core import planning as planning_module

CLIENT = TestClient(app)

SCENARIO_ID = "sens-001"
PARAM = "economic.discount_rate"
VALUES = [0.04, 0.05, 0.06]

# Full scenario body valid against ScenarioModel (same shape as test_network).
_SYNTHETIC = {
    "meta": {
        "id": SCENARIO_ID,
        "name": "Sens Test",
        "description": "",
        "base_preset": "",
        "created": "",
        "tags": [],
    },
    "spatial": {
        "zones": [
            {"id": "z0", "name": "Z0", "building_archetypes": [],
             "siting": {}, "existing_sources": {}},
            {"id": "z1", "name": "Z1", "building_archetypes": [],
             "siting": {}, "existing_sources": {}},
        ],
        "network": {
            "pipes": [
                {"from_zone": "z0", "to_zone": "z1",
                 "length_m": 1000.0, "diameter_mm": 300.0, "is_existing": False},
            ],
            "pump_max_head_m": 50.0,
            "pump_efficiency": 0.72,
        },
        "heat_source_sites": [
            {"id": "site_a", "name": "Site A", "technology": "gas_boiler",
             "max_capacity_mw": 50.0},
        ],
    },
    "temporal": {"heating_season": {"start": "11-15", "end": "03-01"},
                "time_resolution_h": 1, "n_typical_days": 12},
    "comfort": {"T_min": 18.0, "T_max": 22.0},
    "economic": {
        "discount_rate": 0.05,
        "fuel_prices": {"natural_gas_CNY_per_MWh": 200.0,
                        "biomass_CNY_per_MWh": 180.0,
                        "coal_CNY_per_MWh": 120.0},
        "electricity_price_CNY_per_MWh": 600.0,
        "grid_emission_factor_tCO2_per_MWh": 0.6,
        "electricity_price_profile": None,
        "carbon_price_CNY_per_tCO2": 0.0,
    },
    "network_params": {"supply_temp_C": 75.0, "return_temp_C": 45.0,
                       "ground_temp_C": 10.0,
                       "heat_loss_coefficient_W_per_mK_default": 0.6},
    "technologies": {
        "sources": {
            "gas_boiler": {"enabled": True, "is_existing": False, "overrides": {}},
            "coal_chp": {"enabled": False, "is_existing": False, "overrides": {}},
        },
        "storage": {
            "water_tank": {"enabled": True, "is_existing": False, "overrides": {}},
        },
    },
    "optimization": {"pareto": False, "pareto_points": 10, "solver_timeout_s": 600},
    "demand_source": "physics",
}


@pytest.fixture()
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point THERMANEXUS_CONFIG_DIR at a temp dir holding a scenario."""
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))
    d = tmp_path / SCENARIO_ID
    d.mkdir(parents=True, exist_ok=True)
    (d / "scenario.json").write_text(
        json.dumps(_SYNTHETIC, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return tmp_path


def _fake_solve_fn(value: float, config: Any) -> dict[str, Any]:
    """Deterministic fake: cost rises, emission falls with the parameter."""
    return {
        "cost_cny": 150_000_000.0 + value * 1_000_000_000.0,
        "emission_tco2": 5_000.0 - value * 10_000.0,
        "status": "optimal",
    }


def test_sensitivity_returns_one_point_per_value(config_dir: Path) -> None:
    """POST /sensitivity → 200 with len(results) == len(values), camelCase."""
    with patch.object(
        planning_module, "_build_solve_fn", return_value=_fake_solve_fn
    ):
        resp = CLIENT.post(
            "/sensitivity",
            json={"scenarioId": SCENARIO_ID, "param": PARAM, "values": VALUES},
        )

    assert resp.status_code == 200
    data = resp.json()

    assert data["param"] == PARAM
    assert data["values"] == VALUES
    assert len(data["results"]) == len(VALUES)

    # camelCase serialisation (alias_generator=to_camel)
    # S10 T3：逐点含 financials（全量口径指标；fake 无财务字段 → null）
    first = data["results"][0]
    assert set(first) == {"value", "costCny", "emissionTco2", "status", "financials"}
    assert first["financials"] is None
    assert [r["value"] for r in data["results"]] == VALUES
    assert first["status"] == "optimal"

    # cost strictly rises with value in our fake; emission strictly falls
    costs = [r["costCny"] for r in data["results"]]
    emissions = [r["emissionTco2"] for r in data["results"]]
    assert costs == sorted(costs)
    assert emissions == sorted(emissions, reverse=True)


def test_sensitivity_accepts_snake_case_body(config_dir: Path) -> None:
    """populate_by_name=True also accepts snake_case request fields."""
    with patch.object(
        planning_module, "_build_solve_fn", return_value=_fake_solve_fn
    ):
        resp = CLIENT.post(
            "/sensitivity",
            json={"scenario_id": SCENARIO_ID, "param": PARAM, "values": VALUES},
        )
    assert resp.status_code == 200


def test_sensitivity_missing_scenario_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unknown scenario → 404 before any sweep runs."""
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))
    resp = CLIENT.post(
        "/sensitivity",
        json={"scenarioId": "nope-001", "param": PARAM, "values": [0.05]},
    )
    assert resp.status_code == 404


def test_sensitivity_unknown_param_400(config_dir: Path) -> None:
    """Typo in the param path → 400 before any solve is attempted."""
    resp = CLIENT.post(
        "/sensitivity",
        json={"scenarioId": SCENARIO_ID, "param": "economic.discount_rat",
              "values": [0.05]},
    )
    assert resp.status_code == 400
    assert "discount_rat" in resp.json()["detail"]


def test_solve_fn_injects_param_into_scenario_copy(config_dir: Path) -> None:
    """Real closure: rewrites the param in a temp copy, runs pipeline, CNY caliber."""
    captured: dict[str, Any] = {}

    def fake_pipeline(
        scenario_id: str, scenario_path: Path | str | None = None
    ) -> dict[str, Any]:
        captured["path"] = Path(scenario_path) if scenario_path else None
        captured["raw"] = json.loads(
            Path(scenario_path).read_text(encoding="utf-8")
        ) if scenario_path else {}
        return {
            "objective": 12.5,  # 元（CNY）口径——cost_cny 直接透传，不再 ×1e4
            "total_emission_tco2": 600.0,
            "status": "optimal",
            "financials": {"caliber": "full", "npv_cny": -1.0},
        }

    # 真实闭包（core/planning 实现，T13 下沉后测试直指实现所在模块）
    solve_fn = planning_module._build_solve_fn(SCENARIO_ID, PARAM)
    with patch(
        "orchestration.core.planning.run_full_optimize_pipeline",
        side_effect=fake_pipeline,
    ):
        out = solve_fn(0.06, None)

    # objective 口径 = 元（CNY）——直接透传，不再 ×1e4
    assert out == {
        "cost_cny": 12.5,
        "emission_tco2": 600.0,
        "status": "optimal",
        # S10 T3：逐点财务指标直通（敏感性表消费）
        "financials": {"caliber": "full", "npv_cny": -1.0},
    }
    # Temp copy carried the swept value…
    assert captured["raw"]["economic"]["discount_rate"] == 0.06
    # …while the stored scenario was never touched.
    stored = json.loads(
        (config_dir / SCENARIO_ID / "scenario.json").read_text(encoding="utf-8")
    )
    assert stored["economic"]["discount_rate"] == 0.05


def test_set_dotted_creates_missing_leaf() -> None:
    """Absent leaf (e.g. carbon price default) is created, not rejected."""
    data: dict[str, Any] = {"economic": {"discount_rate": 0.05}}
    planning_module._set_dotted(
        data, "economic.carbon_price_CNY_per_tCO2", 100.0
    )
    assert data["economic"]["carbon_price_CNY_per_tCO2"] == 100.0


def test_set_dotted_rejects_unknown_intermediate() -> None:
    """Unknown intermediate segment → KeyError (mapped to 400 by the route)."""
    with pytest.raises(KeyError):
        planning_module._set_dotted({"economic": {}}, "technologies.foo.bar", 1.0)


def test_set_dotted_rejects_empty_path() -> None:
    with pytest.raises(ValueError):
        planning_module._set_dotted({}, "", 1.0)
