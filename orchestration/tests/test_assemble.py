"""orchestration.assemble — derived 物化与防御断言（spec §4/§5）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from contracts import ScenarioModel

SAMPLE_SCENARIO = {
    "meta": {
        "id": "test-001",
        "name": "测试城市",
        "description": "test",
        "base_preset": "default",
        "created": "2026-08-04",
        "tags": ["test"],
    },
    "spatial": {
        "zones": [
            {
                "id": "0",
                "name": "Zone 0",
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
        "sources": {"coal_chp": {"enabled": True, "is_existing": True, "overrides": {}}},
        "storage": {"water_tank": {"enabled": True, "is_existing": False, "overrides": {}}},
    },
    "optimization": {"pareto": False, "pareto_points": 10, "solver_timeout_s": 600},
    "demand_source": "physics",
}


def _scenario() -> ScenarioModel:
    return ScenarioModel.model_validate(SAMPLE_SCENARIO)


class TestMaterializeDerived:
    def test_writes_four_files_with_sites(self, tmp_path):
        from orchestration.core.assemble import materialize_derived

        out = materialize_derived(
            _scenario(),
            {"coal_chp": {"0": 2773.5628}},
            tmp_path,
        )
        for name in ("sources.json", "pipes.json", "storage.json", "network.json"):
            assert (out / name).is_file(), name

        raw = json.loads((out / "sources.json").read_text(encoding="utf-8"))
        assert raw[0]["source_id"] == "site_0_coal_chp"
        assert raw[0]["node"] == "0"
        # LP 域 MW → MW 直接（2026-08-05 实证，不再 ÷1000）
        assert raw[0]["capacity_MW"] == pytest.approx(2773.5628)

    def test_zero_capacity_site_skipped(self, tmp_path):
        from orchestration.core.assemble import materialize_derived

        out = materialize_derived(
            _scenario(),
            {"coal_chp": {"0": 0.0}},
            tmp_path,
        )
        raw = json.loads((out / "sources.json").read_text(encoding="utf-8"))
        assert raw == []

    def test_rejects_kw_leak_capacities(self, tmp_path):
        """防御断言（评审 P1-3）：LP 域 MW 下单站峰值 < 1e5 为正常；≥1e5
        是 kW 泄漏（×1000，2026-08-05 实证），拒绝物化。"""
        from orchestration.core.assemble import materialize_derived

        with pytest.raises(ValueError, match="kW 泄漏"):
            materialize_derived(
                _scenario(),
                {"coal_chp": {"0": 300_000.0}},
                tmp_path,
            )


class TestEnsureDerived:
    def test_all_files_present_no_op(self, tmp_path):
        """四 JSON 齐全 → 不写盘（no-op）。"""
        from orchestration.core.assemble import ensure_derived, materialize_derived

        out = materialize_derived(_scenario(), {"coal_chp": {"0": 1000.0}}, tmp_path)
        mtime_before = (out / "sources.json").stat().st_mtime_ns
        ensure_derived(_scenario(), tmp_path)
        assert (out / "sources.json").stat().st_mtime_ns == mtime_before

    def test_missing_results_file_raises(self, tmp_path):
        """缺 results/investment_{id}.json → FileNotFoundError（api 层映射 404）。"""
        from orchestration.core.assemble import ensure_derived

        with pytest.raises(FileNotFoundError, match="缺少 LP 投资解"):
            ensure_derived(_scenario(), tmp_path)

    def test_empty_capacities_raises(self, tmp_path):
        """results 无 capacities 字段 → ValueError（api 层映射 500）。"""
        from orchestration.core.assemble import ensure_derived

        results = tmp_path / "results"
        results.mkdir()
        (results / "investment_test-001.json").write_text(
            json.dumps({"scenario_id": "test-001"}), encoding="utf-8"
        )
        with pytest.raises(ValueError, match="无 capacities"):
            ensure_derived(_scenario(), tmp_path)

    def test_missing_single_file_re_triggers(self, tmp_path):
        """四 JSON 任一缺失（如删掉 storage.json）→ 重新物化，不静默兜底。"""
        from orchestration.core.assemble import ensure_derived, materialize_derived

        out = materialize_derived(_scenario(), {"coal_chp": {"0": 1000.0}}, tmp_path)
        # 真实流程：results 由 /optimize 先落盘，derived 懒物化在其后触发
        results = tmp_path / "results"
        results.mkdir()
        (results / "investment_test-001.json").write_text(
            json.dumps({"capacities": {"coal_chp": {"0": 1000.0}}}), encoding="utf-8"
        )
        (out / "storage.json").unlink()
        ensure_derived(_scenario(), tmp_path)
        assert (out / "storage.json").is_file()


class _FakeWeather:
    """Minimal WeatherData stand-in（与 test_validate.py 同构）。"""

    T_out = [float(v) for v in range(100)]  # noqa: N815 — 领域记号
    GHI = [0.0] * 100
    wind_speed = [1.0] * 100


class TestShiftedWeatherProfile:
    def test_72h_lead_in_plus_window(self):
        from orchestration.core.assemble import shifted_weather_profile

        profile = shifted_weather_profile(_FakeWeather(), window=24)
        assert len(profile.timesteps) == 72 + 24
        # 前置段 = 季节末 72h（热惯性初始化），窗口段 = 季节开头。
        # 前置段末小时即季节末 T_out[-1]（索引 71，非 0——t_out[-72:] 从
        # T_out[28] 起）。
        assert profile.T_ambient[71] == pytest.approx(99.0)   # 季节末 T_out[-1]
        assert profile.T_ambient[72] == pytest.approx(0.0)   # 窗口第 0 小时

    def test_window_start_slices_medoid_week_offset(self):
        """审查 F7：window_start 偏移——窗口段从 T_out[window_start] 起
        （冬季 medoid 周），非季初 T_out[0]。前置段仍为季节末 72h。"""
        from orchestration.core.assemble import shifted_weather_profile

        profile = shifted_weather_profile(_FakeWeather(), window=24,
                                          window_start=48)
        assert len(profile.timesteps) == 72 + 24
        assert profile.T_ambient[71] == pytest.approx(99.0)   # 前置段不变
        assert profile.T_ambient[72] == pytest.approx(48.0)   # 窗口第 0 小时
        assert profile.T_ambient[-1] == pytest.approx(71.0)   # 窗口末小时


class TestAssembleClosedLoopInputs:
    @pytest.mark.skipif(
        not Path("data/derived/xian-001/scenario.json").is_file(),
        reason="xian-001 scenario.json missing",
    )
    def test_xian_same_source_weather_and_slices(self):
        from orchestration.core.assemble import assemble_closed_loop_inputs

        inputs = assemble_closed_loop_inputs("xian-001", n_steps=24)
        assert len(inputs.model_inputs) == 24
        assert len(inputs.zone_ids) == 54  # GBA 54-zone 重 compose（2026-08-11）
        # TFT 过去窗口 72h（全季前 72h，独立于 horizon=48 切片——NN 模式
        # seq_len==72 断言依赖该长度）
        assert len(inputs.t_out_recent) == 72
        # WeatherProfile = 72h 前置 + n_steps 窗口（同源：T_ambient 与 model_input 一致）
        assert len(inputs.weather_profile.timesteps) == 72 + 24
        assert inputs.weather_profile.T_ambient[72] == pytest.approx(
            float(inputs.model_inputs[0].T_ambient[0])
        )
        assert inputs.n_steps_capped == 24

    @pytest.mark.skipif(
        not Path("data/derived/wuhan-001/scenario.json").is_file(),
        reason="wuhan-001 scenario.json missing",
    )
    def test_wuhan_cooling_window_mask_and_band(self):
        """冷却窗口回归（2026-08-10 实测暴露的两个缺陷）：
        ① cooling_mask 缺失——_resolve_cooling_window 无法定位峰值制冷周
        （ValueError）；② t_min/t_max 停留在供暖带（18-22）——planning
        舒适违规指标按供暖带统计制冷段。
        """
        from orchestration.core.assemble import assemble_closed_loop_inputs

        inputs = assemble_closed_loop_inputs("wuhan-001", n_steps=24, window="cooling")
        assert len(inputs.model_inputs) == 24
        # 峰值制冷周切片：制冷段时间步掩码全 1（溴化锂门控 + C7 制冷带数据源）
        for mi in inputs.model_inputs:
            assert mi.cooling_mask is not None
            assert int(mi.cooling_mask.sum()) == mi.n_timesteps
        # 季节感知舒适带（C7 同式）：26 ± (22-18)/2 → [24, 28]
        assert inputs.t_min == pytest.approx(24.0)
        assert inputs.t_max == pytest.approx(28.0)

    @pytest.mark.skipif(
        not Path("data/derived/wuhan-001/scenario.json").is_file(),
        reason="wuhan-001 scenario.json missing",
    )
    def test_wuhan_heating_window_band_unchanged(self):
        """供热窗口零回归：同场景 heating 窗口仍为供暖带（18-22），且
        不注入制冷掩码（cooling_mask 为 None——门控不激活，供热段 MPC
        旧语义）。"""
        from orchestration.core.assemble import assemble_closed_loop_inputs

        inputs = assemble_closed_loop_inputs("wuhan-001", n_steps=24, window="heating")
        assert inputs.t_min == pytest.approx(18.0)
        assert inputs.t_max == pytest.approx(22.0)
        for mi in inputs.model_inputs:
            assert mi.cooling_mask is None
