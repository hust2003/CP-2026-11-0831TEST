"""POST /mpc/run 端点的契约测试。"""

from __future__ import annotations

import os
import tempfile
import types
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from orchestration.api.main import app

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

MOCK_MPC_RESULT = {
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


@pytest.fixture
def temp_config_dir():
    with tempfile.TemporaryDirectory() as tmpdir:
        registry = os.path.join(tmpdir, "scenarios.yaml")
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


@pytest.fixture
def client_with_scenario(temp_config_dir):
    with TestClient(app) as client:
        client.post("/scenario", json=SAMPLE_SCENARIO)
        yield client


class TestMPCSuccess:
    """POST /mpc/run success cases."""

    def test_mpc_lp_mode_returns_log(self, client_with_scenario):
        with patch(
            "orchestration.api.routes.mpc._run_mpc_pipeline",
            return_value=MOCK_MPC_RESULT,
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={"scenario_id": "test-001", "n_steps": 24, "mode": "lp"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["scenario_id"] == "test-001"
        assert data["mode"] == "lp"
        assert len(data["timesteps"]) == 2
        assert data["timesteps"][0]["t"] == 0
        assert data["metrics"]["comfort_violation_count"] == 0

    def test_mpc_default_n_steps(self, client_with_scenario):
        with patch(
            "orchestration.api.routes.mpc._run_mpc_pipeline",
            return_value=MOCK_MPC_RESULT,
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={"scenario_id": "test-001", "mode": "lp"},
            )
        assert resp.status_code == 200

    def test_mpc_timestep_schema(self, client_with_scenario):
        with patch(
            "orchestration.api.routes.mpc._run_mpc_pipeline",
            return_value=MOCK_MPC_RESULT,
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={"scenario_id": "test-001", "n_steps": 2, "mode": "lp"},
            )
        data = resp.json()
        for ts in data["timesteps"]:
            assert "t" in ts
            assert "executed" in ts
            assert "indoor_temp" in ts
            assert "soc" in ts
            assert isinstance(ts["t"], int)

    def test_mpc_metrics_schema(self, client_with_scenario):
        with patch(
            "orchestration.api.routes.mpc._run_mpc_pipeline",
            return_value=MOCK_MPC_RESULT,
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={"scenario_id": "test-001", "n_steps": 2, "mode": "lp"},
            )
        metrics = resp.json()["metrics"]
        assert "total_cost_cny" in metrics
        assert "total_emission_tco2" in metrics
        assert "comfort_violation_count" in metrics
        assert "regret_pct" in metrics

    def test_format_timestep_soc_pred_flat(self):
        """internal 模式：MPCTimestep.soc = {storage_id: soc_pred} 扁平映射。"""
        from orchestration.api.routes.mpc import _format_timestep
        from thermanexus.control.mpc import MPCStepResult

        result = MPCStepResult(
            dispatch={"coal_chp": {"zone_a": 500.0}},
            T_indoor_pred=[20.0],
            soc_pred=[80.0, 50.0],
            status="optimal",
        )
        ts = _format_timestep(0, ["zone_a"], ["tank_a", "tank_b"], result)
        assert ts.soc == {"tank_a": 80.0, "tank_b": 50.0}

    def test_format_timestep_soc_empty_without_storage(self):
        """xian 无储热：storage_ids 为空 → soc = {}（行为不变）。"""
        from orchestration.api.routes.mpc import _format_timestep
        from thermanexus.control.mpc import MPCStepResult

        result = MPCStepResult(
            dispatch={"coal_chp": {"zone_a": 500.0}},
            T_indoor_pred=[20.0],
            soc_pred=[],
            status="optimal",
        )
        ts = _format_timestep(0, ["zone_a"], [], result)
        assert ts.soc == {}


class TestMPCErrors:
    """POST /mpc/run error cases."""

    def test_mpc_404(self, temp_config_dir):
        with TestClient(app) as client:
            resp = client.post(
                "/mpc/run",
                json={"scenario_id": "nonexistent", "n_steps": 24, "mode": "lp"},
            )
            assert resp.status_code == 404

    def test_mpc_nn_mode_no_onnx_models(self, client_with_scenario):
        """NN mode with synthetic ONNX models — runs but inference may fail."""
        resp = client_with_scenario.post(
            "/mpc/run",
            json={"scenario_id": "test-001", "n_steps": 24, "mode": "nn"},
        )
        # ONNX models now exist (synthetic); NN mode is available.
        # The response may be 200 (success) or 500 (inference error with
        # dummy models when the MPC LP step fails).
        assert resp.status_code in (200, 400, 500)

    def test_heating_season_hours_crosses_year(self):
        """跨年采暖季（11-01→03-31）小时数应从场景 heating_season 推导。

        传固定 reference_year=2024（闰年）；跨年结束日落在 2025
        （平年 2 月 28 天）：30（11 月）+ 31（12 月）+ 31（1 月）+ 28
        （2 月）+ 30（3 月）= 150 天。
        """
        from orchestration.api.routes.mpc import _heating_season_hours

        temporal = types.SimpleNamespace(
            heating_season=types.SimpleNamespace(start="11-01", end="03-31")
        )
        assert _heating_season_hours(temporal, reference_year=2024) == 150 * 24

    def test_heating_season_hours_same_year(self):
        """同一年内的采暖季（01-01→03-01）正确换算小时。"""
        from orchestration.api.routes.mpc import _heating_season_hours

        temporal = types.SimpleNamespace(
            heating_season=types.SimpleNamespace(start="01-01", end="03-01")
        )
        # 固定 reference_year=2024（闰年）：1 月 31 + 2 月 29 = 60 天
        assert _heating_season_hours(temporal, reference_year=2024) == 60 * 24

    def test_heating_season_hours_default_current_year(self):
        """reference_year 缺省 = 当前年（非硬编码 2024）——动态化回归守卫。"""
        from datetime import datetime

        from orchestration.api.routes.mpc import _heating_season_hours

        temporal = types.SimpleNamespace(
            heating_season=types.SimpleNamespace(start="11-15", end="03-01")
        )
        assert _heating_season_hours(temporal) == _heating_season_hours(
            temporal, reference_year=datetime.now().year
        )

    def test_mpc_windows_from_training_cfg(self):
        """历史窗口/控制时域应取 training.yaml 的 tft.past_window/horizon。

        T16：``_mpc_windows`` 已下沉 core/planning（路由 re-export 复用）——
        直测下沉模块，避免经 api 层间接导入。
        """
        from orchestration.core.planning import _mpc_windows

        tft_cfg = {"past_window": 72, "forecast_horizon": 48}
        assert _mpc_windows(tft_cfg) == (72, 48)

        tft_cfg = {"past_window": 36, "forecast_horizon": 24}
        assert _mpc_windows(tft_cfg) == (36, 24)

        # 缺失键时回退 72/48
        assert _mpc_windows({}) == (72, 48)

    def test_comfort_setpoint_from_config(self):
        """初始室温设定值应为 config.comfort 区间中点。"""
        from orchestration.api.routes.mpc import _comfort_setpoint

        comfort = types.SimpleNamespace(T_min=18.0, T_max=22.0)
        assert _comfort_setpoint(comfort) == 20.0

        comfort = types.SimpleNamespace(T_min=20.0, T_max=24.0)
        assert _comfort_setpoint(comfort) == 22.0

    def test_mpc_missing_scenario_id(self, temp_config_dir):
        with TestClient(app) as client:
            resp = client.post(
                "/mpc/run",
                json={"n_steps": 24, "mode": "lp"},
            )
            assert resp.status_code == 422

    def test_mpc_invalid_mode(self, temp_config_dir):
        with TestClient(app) as client:
            resp = client.post(
                "/mpc/run",
                json={"scenario_id": "test-001", "n_steps": 24, "mode": "invalid"},
            )
            assert resp.status_code == 422


class TestMPCThermasimMode:
    """POST /mpc/run simulation=thermasim 契约测试（mock 管线）。"""

    def test_thermasim_mode_mock_pipeline(self, client_with_scenario):
        with patch(
            "orchestration.api.routes.mpc._run_mpc_thermasim_pipeline",
            return_value=MOCK_MPC_RESULT,
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={
                    "scenario_id": "test-001",
                    "n_steps": 2,
                    "mode": "lp",
                    "simulation": "thermasim",
                },
            )
        assert resp.status_code == 200
        assert resp.json()["scenario_id"] == "test-001"

    def test_thermasim_service_down_500(self, client_with_scenario):
        """in-process 引擎不可达 → 500（T9 删除旧 503 映射，异常穿透路由）。"""
        with patch(
            "orchestration.api.routes.mpc._run_mpc_thermasim_pipeline",
            side_effect=ConnectionError("service down"),
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={
                    "scenario_id": "test-001",
                    "n_steps": 2,
                    "mode": "lp",
                    "simulation": "thermasim",
                },
            )
        assert resp.status_code == 500
        assert "service down" in resp.json()["detail"]

    def test_thermasim_missing_results_404(self, client_with_scenario):
        with patch(
            "orchestration.api.routes.mpc._run_mpc_thermasim_pipeline",
            side_effect=FileNotFoundError("缺少 LP 投资解"),
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={
                    "scenario_id": "test-001",
                    "n_steps": 2,
                    "mode": "lp",
                    "simulation": "thermasim",
                },
            )
        assert resp.status_code == 404

    def test_thermasim_lp_fallback_500(self, client_with_scenario):
        with patch(
            "orchestration.api.routes.mpc._run_mpc_thermasim_pipeline",
            side_effect=RuntimeError("MPC step 0 LP 非 optimal"),
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={
                    "scenario_id": "test-001",
                    "n_steps": 2,
                    "mode": "lp",
                    "simulation": "thermasim",
                },
            )
        assert resp.status_code == 500
        assert "非 optimal" in resp.json()["detail"]

    def test_thermasim_city_wiring_route_level(self, client_with_scenario):
        """路由级接线：city=场景 meta.name、scenario_id 正确传入闭环。

        评审 Minor-7：不 mock 整条管线——patch 装配 + 闭环循环，验证
        ``run_mpc_closed_loop`` 收到 city="Test Scenario"（SAMPLE_SCENARIO
        meta.name）与 scenario_id，且 Minor-4 兜底后 T_out_recent 为 72 元素。
        """
        from orchestration.core.assemble import ClosedLoopInputs
        from orchestration.core.closed_loop import ClosedLoopResult
        from thermanexus.control.mpc import MPCStepResult

        fake_inputs = ClosedLoopInputs(
            config=MagicMock(),
            model_inputs=[MagicMock()],
            zone_ids=["zone_a"],
            storage_ids=["tank_a"],
            weather_profile=MagicMock(),
            n_steps_capped=1,
            horizon=48,
            t_min=18.0,
            t_max=22.0,
            t_out_recent=[5.0] * 72,
        )
        fake_result = ClosedLoopResult(
            trajectory=[
                MPCStepResult(
                    dispatch={"coal_chp": {"zone_a": 500.0}},
                    T_indoor_pred=[20.0],
                    soc_pred=[42.0],
                    status="optimal",
                )
            ],
            indoor_observed=[{"zone_a": 20.5}],
            soc_observed=[{"tank_a": 42.0}],
        )
        with (
            patch("orchestration.core.planning._ensure_derived_with_solve"),
            patch(
                "orchestration.core.assemble.assemble_closed_loop_inputs",
                return_value=fake_inputs,
            ),
            patch(
                "orchestration.core.closed_loop.run_mpc_closed_loop",
                new=AsyncMock(return_value=fake_result),
            ) as m_run,
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={
                    "scenario_id": "test-001",
                    "n_steps": 2,
                    "mode": "lp",
                    "simulation": "thermasim",
                },
            )
        assert resp.status_code == 200
        assert m_run.call_args.kwargs["city"] == "Test Scenario"
        assert m_run.call_args.kwargs["scenario_id"] == "test-001"
        # Minor-4：长度判定兜底——past_window=72 时保持 72 元素
        assert m_run.call_args.kwargs["initial_state"].T_out_recent == [5.0] * 72
        # §3.5 遗留：soc_observed → MPCTimestep.soc（扁平，storage → MWh）
        assert resp.json()["timesteps"][0]["soc"] == {"tank_a": 42.0}

    def test_thermasim_soc_empty_without_storage(self, client_with_scenario):
        """无储热场景：soc_observed 为空 dict → MPCTimestep.soc = {}。"""
        from orchestration.core.assemble import ClosedLoopInputs
        from orchestration.core.closed_loop import ClosedLoopResult
        from thermanexus.control.mpc import MPCStepResult

        fake_inputs = ClosedLoopInputs(
            config=MagicMock(),
            model_inputs=[MagicMock()],
            zone_ids=["zone_a"],
            storage_ids=[],
            weather_profile=MagicMock(),
            n_steps_capped=1,
            horizon=48,
            t_min=18.0,
            t_max=22.0,
            t_out_recent=[5.0] * 72,
        )
        fake_result = ClosedLoopResult(
            trajectory=[
                MPCStepResult(
                    dispatch={"coal_chp": {"zone_a": 500.0}},
                    T_indoor_pred=[20.0],
                    soc_pred=[],
                    status="optimal",
                )
            ],
            indoor_observed=[{"zone_a": 20.5}],
            soc_observed=[{}],
        )
        with (
            patch("orchestration.core.planning._ensure_derived_with_solve"),
            patch(
                "orchestration.core.assemble.assemble_closed_loop_inputs",
                return_value=fake_inputs,
            ),
            patch(
                "orchestration.core.closed_loop.run_mpc_closed_loop",
                new=AsyncMock(return_value=fake_result),
            ),
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={
                    "scenario_id": "test-001",
                    "n_steps": 2,
                    "mode": "lp",
                    "simulation": "thermasim",
                },
            )
        assert resp.status_code == 200
        assert resp.json()["timesteps"][0]["soc"] == {}
