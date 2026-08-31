"""ThermaNexus API 端点的集成测试。"""
from __future__ import annotations

import json
import os
import tempfile
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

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
def temp_config_dir():
    """Create a temporary config dir + isolated registry for scenario tests."""
    with tempfile.TemporaryDirectory() as tmpdir:
        registry = os.path.join(tmpdir, "scenarios.yaml")
        # Empty registry so list/create/delete are deterministic and never
        # touch the real data/config/scenarios.yaml.
        with open(registry, "w", encoding="utf-8") as f:
            f.write("scenarios: []\n")
        old_cfg = os.environ.get("THERMANEXUS_CONFIG_DIR")
        old_reg = os.environ.get("THERMANEXUS_REGISTRY_PATH")
        os.environ["THERMANEXUS_CONFIG_DIR"] = tmpdir
        os.environ["THERMANEXUS_REGISTRY_PATH"] = registry
        yield tmpdir
        if old_cfg is not None:
            os.environ["THERMANEXUS_CONFIG_DIR"] = old_cfg
        else:
            os.environ.pop("THERMANEXUS_CONFIG_DIR", None)
        if old_reg is not None:
            os.environ["THERMANEXUS_REGISTRY_PATH"] = old_reg
        else:
            os.environ.pop("THERMANEXUS_REGISTRY_PATH", None)


@pytest.mark.anyio
async def test_health_returns_ok():
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.anyio
async def test_create_scenario(temp_config_dir):
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/scenario",
            content=json.dumps(SAMPLE_SCENARIO),
            headers={"Content-Type": "application/json"},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == "test-001"
    assert data["status"] == "ok"


@pytest.mark.anyio
async def test_list_scenarios(temp_config_dir):
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/scenario",
            content=json.dumps(SAMPLE_SCENARIO),
            headers={"Content-Type": "application/json"},
        )
        resp = await client.get("/scenario")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)
    assert len(resp.json()) >= 1


@pytest.mark.anyio
async def test_get_scenario(temp_config_dir):
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/scenario",
            content=json.dumps(SAMPLE_SCENARIO),
            headers={"Content-Type": "application/json"},
        )
        resp = await client.get("/scenario/test-001")
    assert resp.status_code == 200
    data = resp.json()
    assert data["meta"]["id"] == "test-001"


@pytest.mark.anyio
async def test_get_scenario_yaml(temp_config_dir):
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/scenario",
            content=json.dumps(SAMPLE_SCENARIO),
            headers={"Content-Type": "application/json"},
        )
        resp = await client.get("/scenario/test-001?format=yaml")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/x-yaml"


@pytest.mark.anyio
async def test_update_scenario(temp_config_dir):
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/scenario",
            content=json.dumps(SAMPLE_SCENARIO),
            headers={"Content-Type": "application/json"},
        )
        updated = dict(SAMPLE_SCENARIO)
        updated["meta"]["name"] = "Updated Name"
        resp = await client.put(
            "/scenario/test-001",
            content=json.dumps(updated),
            headers={"Content-Type": "application/json"},
        )
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.anyio
async def test_delete_scenario(temp_config_dir):
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/scenario",
            content=json.dumps(SAMPLE_SCENARIO),
            headers={"Content-Type": "application/json"},
        )
        resp = await client.delete("/scenario/test-001")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.anyio
async def test_create_scenario_yaml_input(temp_config_dir):
    import yaml

    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/scenario",
            content=yaml.dump(SAMPLE_SCENARIO, allow_unicode=True),
            headers={"Content-Type": "application/x-yaml"},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == "test-001"


@pytest.mark.anyio
async def test_get_scenario_404(temp_config_dir):
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/scenario/nonexistent")
    assert resp.status_code == 404


@pytest.mark.anyio
async def test_optimize_returns_result(temp_config_dir):
    """POST /optimize with a valid scenario returns OptimizeResult."""
    from orchestration.api.main import app

    # Pre-create the scenario
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/scenario",
            content=json.dumps(SAMPLE_SCENARIO),
            headers={"Content-Type": "application/json"},
        )

    from unittest.mock import MagicMock
    mock_pipeline = MagicMock()
    mock_pipeline.config = None  # not needed when solve is also mocked
    mock_pipeline.model_input = MagicMock()
    mock_pipeline.model_input.n_timesteps = 24
    mock_pipeline.model_input.zone_ids = ["zone_a"]
    # Task 4 评审修复：投资求解统一入口——mock 点从 build_investment_model+
    # solve 两段迁移到 solve_investment（run_full_optimize_pipeline 以
    # return_model=True 解包二元组；peak_day_model_input 为 truthy MagicMock
    # 时未 mock 的 solve_investment 会走峰值日分支 → dataclasses.replace
    # 崩 → 422，与 test_api_optimize.py 同 seam 模式）。
    mock_pipeline.peak_day_model_input = None

    with (
        patch("thermanexus.data.pipeline.run_scenario_pipeline", return_value=mock_pipeline),
        patch("thermanexus.optimization.investment.solve_investment") as mock_solve_inv,
    ):
        mock_solve_inv.return_value = (
            MagicMock(
                status="optimal",
                objective=15_000_000.0,
                solver_time_s=3.2,
                dual_values=None,
                slack_report=None,
            ),
            MagicMock(),  # 已求解投资模型（_build_result_dict 的 extract_dispatch 消费）
        )
        transport2 = ASGITransport(app=app)
        async with AsyncClient(transport=transport2, base_url="http://test") as client:
            resp = await client.post(
                "/optimize",
                json={"scenario_id": "test-001", "pareto": False},
            )
    assert resp.status_code == 200
    data = resp.json()
    assert data["scenarioId"] == "test-001"
    assert data["status"] == "optimal"
    assert data["objective"] == 15_000_000.0
    assert data["solverTimeS"] == 3.2


@pytest.mark.anyio
async def test_optimize_scenario_not_found(temp_config_dir):
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/optimize",
            json={"scenario_id": "nonexistent", "pareto": False},
        )
    assert resp.status_code == 404


@pytest.mark.anyio
async def test_pareto_returns_points(temp_config_dir):
    """POST /pareto returns a list of ParetoPoint."""
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/scenario",
            content=json.dumps(SAMPLE_SCENARIO),
            headers={"Content-Type": "application/json"},
        )

    mock_result = {
        "scenario_id": "test-001",
        "points": [
            {
                "cost_cny": 10_000_000,
                "emission_tco2": 5000,
                "capacities": {"coal_chp": {"zone_a": 500}},
                "renewable_share": 0.1,
                "lcoh_cny_per_mwh": 100.0,
            },
            {
                "cost_cny": 14_000_000,
                "emission_tco2": 2000,
                "capacities": {"air_source_hp": {"zone_a": 300}},
                "renewable_share": 0.4,
                "lcoh_cny_per_mwh": 140.0,
            },
        ],
        "n_filtered": 0,
    }

    with patch("orchestration.api.routes.pareto.run_pareto_pipeline", return_value=mock_result):
        transport2 = ASGITransport(app=app)
        async with AsyncClient(transport=transport2, base_url="http://test") as client:
            resp = await client.post(
                "/pareto",
                json={"scenario_id": "test-001", "n_points": 5},
            )
    assert resp.status_code == 200
    data = resp.json()
    assert data["scenario_id"] == "test-001"
    assert len(data["points"]) == 2
    assert data["points"][0]["cost_cny"] == 10_000_000


@pytest.mark.anyio
async def test_pareto_scenario_not_found(temp_config_dir):
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/pareto",
            json={"scenario_id": "nonexistent", "n_points": 5},
        )
    assert resp.status_code == 404


@pytest.mark.anyio
async def test_mpc_run_returns_log(temp_config_dir):
    """POST /mpc/run returns an MPCLog with timesteps."""
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/scenario",
            content=json.dumps(SAMPLE_SCENARIO),
            headers={"Content-Type": "application/json"},
        )

    mock_log = {
        "scenario_id": "test-001",
        "mode": "lp",
        "timesteps": [
            {
                "t": 0,
                "forecast": {},
                "executed": {"coal_chp": {"zone_a": 500.0}},
                "indoor_temp": {"zone_a": 20.5},
                "soc": {"water_tank": 80.0},
            },
            {
                "t": 1,
                "forecast": {},
                "executed": {"coal_chp": {"zone_a": 490.0}},
                "indoor_temp": {"zone_a": 20.3},
                "soc": {"water_tank": 75.0},
            },
        ],
        "metrics": {
            "total_cost_cny": 50_000.0,
            "total_emission_tco2": 120.0,
            "comfort_violation_count": 0,
            "regret_pct": 2.3,
        },
    }

    with patch("orchestration.api.routes.mpc._run_mpc_pipeline", return_value=mock_log):
        transport2 = ASGITransport(app=app)
        async with AsyncClient(transport=transport2, base_url="http://test") as client:
            resp = await client.post(
                "/mpc/run",
                json={"scenario_id": "test-001", "n_steps": 24, "mode": "lp"},
            )
    assert resp.status_code == 200
    data = resp.json()
    assert data["scenario_id"] == "test-001"
    assert data["mode"] == "lp"
    assert len(data["timesteps"]) == 2
    assert data["metrics"]["comfort_violation_count"] == 0


@pytest.mark.anyio
async def test_mpc_scenario_not_found(temp_config_dir):
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/mpc/run",
            json={"scenario_id": "nonexistent", "n_steps": 24, "mode": "lp"},
        )
    assert resp.status_code == 404


@pytest.mark.anyio
async def test_llm_chat_returns_response():
    """POST /llm/chat proxies messages to LLM and returns reply."""
    from orchestration.api.main import app

    mock_llm_response = {
        "reply": "优化结果显示总成本为1500万元，碳排放5000吨。建议增加热泵容量以降低排放。",
        "tool_calls": [],
        "finish_reason": "stop",
    }

    with patch("orchestration.api.routes.llm._proxy_llm", return_value=mock_llm_response):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/llm/chat",
                json={
                    "messages": [
                        {"role": "user", "content": "分析优化结果"},
                    ],
                    "model": "claude-sonnet-4-6",
                },
            )
    assert resp.status_code == 200
    data = resp.json()
    assert "reply" in data
    assert len(data["reply"]) > 0


@pytest.mark.anyio
async def test_llm_chat_no_api_key():
    """POST /llm/chat returns 503 when no LLM credentials configured."""
    from orchestration.api.main import app

    with patch("orchestration.api.routes.llm._proxy_llm", side_effect=HTTPException(
        status_code=503,
        detail="LLM API key not configured. Set LLM_API_KEY environment variable.",
    )):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/llm/chat",
                json={
                    "messages": [
                        {"role": "user", "content": "hello"},
                    ],
                    "model": "claude-sonnet-4-6",
                },
            )
    assert resp.status_code == 503
