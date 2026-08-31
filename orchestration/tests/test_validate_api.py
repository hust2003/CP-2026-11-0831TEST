"""Tests for POST /api/validate — LP vs simulation comparison.

The validation pipeline runs the investment LP + full-season operation LP
under the hood (~40s for a small scenario), so these tests mock the heavy
``_run_validation_pipeline()`` helper and assert on the route contract
(shape, camelCase serialisation, status propagation) — exactly the pattern
used by ``test_api_operation.py``.
"""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from contracts.scenario import ScenarioModel
from orchestration.api.main import app
from orchestration.api.routes import validate as validate_module

CLIENT = TestClient(app)

SCENARIO_ID = "virtual-small-001"


def _pipeline_result(status: str = "optimal", window_hours: int = 4) -> dict:
    """Minimal pipeline result mirroring ``_run_validation_pipeline`` output."""
    hourly = [
        {
            "time": ti,
            "lp_dispatch": {"gas_boiler": 10.0 + ti, "air_source_hp": 5.0},
            "sim_dispatch": {"gas_boiler": 10.1 + ti, "air_source_hp": 4.9},
            "indoor_temp": {"0": 20.0, "1": 19.5, "2": 20.5, "3": 20.0},
            "supply_temp": 75.0,
            "return_temp": 45.0,
        }
        for ti in range(window_hours)
    ]
    return {
        "scenario_id": SCENARIO_ID,
        "hourly": hourly,
        "comfort": {
            "total_hours": window_hours * 4,
            "violation_hours": 1,
            "max_overshoot_c": 0.5,
            "zones": {
                "0": {"violation_hours": 0, "min_temp": 19.5, "max_temp": 21.0},
                "1": {"violation_hours": 1, "min_temp": 17.5, "max_temp": 20.5},
                "2": {"violation_hours": 0, "min_temp": 20.0, "max_temp": 20.5},
                "3": {"violation_hours": 0, "min_temp": 19.8, "max_temp": 20.2},
            },
        },
        "stress_test_result": None,
        # I-1（2026-08-08）：成功路径标注基线来源（op LP 全季调度）
        "baseline": "operation",
        "_status": status,
    }


def test_validate_returns_comparison() -> None:
    """POST /api/validate returns 200 with hourly + comfort comparison."""
    with patch.object(
        validate_module,
        "_run_validation_pipeline",
        new=AsyncMock(return_value=_pipeline_result()),
    ):
        resp = CLIENT.post(
            "/validate", json={"scenarioId": SCENARIO_ID}
        )

    assert resp.status_code == 200
    data = resp.json()
    # camelCase serialisation (alias_generator=to_camel)
    assert "hourly" in data
    assert "comfort" in data
    assert len(data["hourly"]) > 0

    assert data["scenarioId"] == SCENARIO_ID
    first = data["hourly"][0]
    assert "lpDispatch" in first
    assert "simDispatch" in first
    assert "indoorTemp" in first
    assert "supplyTemp" in first
    assert "returnTemp" in first
    assert first["lpDispatch"]["gas_boiler"] == 10.0

    comfort = data["comfort"]
    # Response is serialised with camelCase aliases (to_camel)
    assert comfort["totalHours"] == 16
    assert comfort["violationHours"] == 1
    assert comfort["maxOvershootC"] == 0.5
    assert "0" in comfort["zones"]
    assert comfort["zones"]["1"]["violationHours"] == 1
    assert comfort["zones"]["1"]["minTemp"] == 17.5

    # stressTestResult is optional — absent here
    assert data.get("stressTestResult") is None
    # I-1（2026-08-08）：成功路径 baseline="operation"（op LP 全季基线）
    assert data["baseline"] == "operation"


# --- 过供热/欠供热校验段（S5 T2） ---


def _pipeline_result_with_oversupply(window_hours: int = 4) -> dict:
    """窗口室内温度含过供热/欠供热（z0 全 >24、z1 前 2h <18、z2 全带内）。"""
    hourly = [
        {
            "time": ti,
            "lp_dispatch": {"gas_boiler": 10.0},
            "sim_dispatch": {"gas_boiler": 10.0},
            "indoor_temp": {
                "0": 25.0,  # 过供热 4h
                "1": 17.0 if ti < 2 else 20.0,  # 欠供热 2h
                "2": 20.0,  # 带内
            },
            "supply_temp": 75.0,
            "return_temp": 45.0,
        }
        for ti in range(window_hours)
    ]
    return {
        "scenario_id": SCENARIO_ID,
        "hourly": hourly,
        "comfort": {
            "total_hours": window_hours * 3,
            "violation_hours": 6,
            "max_overshoot_c": 3.0,
            "zones": {},
        },
        "stress_test_result": None,
        "baseline": "operation",
        "_status": "optimal",
    }


def test_validate_includes_oversupply_check() -> None:
    """响应含过供热/欠供热校验段（目标区间命中率、超限时长、最大偏差、per-zone 定位）。"""
    with patch.object(
        validate_module,
        "_run_validation_pipeline",
        new=AsyncMock(return_value=_pipeline_result_with_oversupply()),
    ):
        resp = CLIENT.post("/validate", json={"scenarioId": SCENARIO_ID})

    assert resp.status_code == 200
    data = resp.json()
    check = data["oversupplyCheck"]
    # camelCase 序列化 + 校验带边界（后验校验带 18/24，与 C7 [18,22] 语义不同）
    assert check["tUpper"] == 24.0
    assert check["tLower"] == 18.0
    assert check["totalHours"] == 12
    assert check["oversupplyHours"] == 4
    assert check["undersupplyHours"] == 2
    assert check["inBandRatio"] == 6 / 12  # 目标区间命中率
    assert check["maxOvershootC"] == 1.0  # 25−24
    assert check["maxUndershootC"] == 1.0  # 18−17
    assert check["threshold"] == 0.1
    assert check["exceedsThreshold"] is True  # 6/12 = 50% > 10%

    z0 = check["zones"]["0"]
    assert z0["oversupplyHours"] == 4
    assert z0["undersupplyHours"] == 0
    assert z0["maxOvershootC"] == 1.0
    assert z0["firstViolationH"] == 0
    assert z0["lastViolationH"] == 3

    z1 = check["zones"]["1"]
    assert z1["undersupplyHours"] == 2
    assert z1["maxUndershootC"] == 1.0
    assert z1["firstViolationH"] == 0
    assert z1["lastViolationH"] == 1

    z2 = check["zones"]["2"]
    assert z2["oversupplyHours"] == 0
    assert z2["firstViolationH"] is None
    assert z2["lastViolationH"] is None


def test_validate_oversupply_check_in_band_when_clean() -> None:
    """全部带内 → 命中率 100%、不超阈值。"""
    with patch.object(
        validate_module,
        "_run_validation_pipeline",
        new=AsyncMock(return_value=_pipeline_result()),
    ):
        resp = CLIENT.post("/validate", json={"scenarioId": SCENARIO_ID})

    assert resp.status_code == 200
    check = resp.json()["oversupplyCheck"]
    assert check["oversupplyHours"] == 0
    assert check["undersupplyHours"] == 0
    assert check["inBandRatio"] == 1.0
    assert check["exceedsThreshold"] is False


def test_validate_respects_window_hours() -> None:
    """``windowHours`` parameter slices the reported hourly comparison."""
    with patch.object(
        validate_module,
        "_run_validation_pipeline",
        new=AsyncMock(return_value=_pipeline_result(window_hours=2)),
    ):
        resp = CLIENT.post(
            "/validate",
            json={"scenarioId": SCENARIO_ID, "windowHours": 2},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert len(data["hourly"]) == 2


def test_validate_scenario_not_found() -> None:
    """Unknown scenario -> 404."""
    resp = CLIENT.post("/validate", json={"scenarioId": "does-not-exist-xyz"})
    assert resp.status_code == 404


def test_validate_internal_error_is_500() -> None:
    """Unexpected pipeline exception -> 500."""

    def _boom(_scenario_id: str, _window_hours: int = 168,
              random_seed: int = 42) -> dict:
        raise RuntimeError("solver crashed")

    with patch.object(
        validate_module,
        "_run_validation_pipeline",
        new=AsyncMock(side_effect=_boom),
    ):
        resp = CLIENT.post(
            "/validate", json={"scenarioId": SCENARIO_ID}
        )

    assert resp.status_code == 500
    assert "solver crashed" in resp.json()["detail"]


# --- ThermaSim closed loop：LP 定址热源物化（S5 T4 实证） ---


def _s5_sited_scenario() -> ScenarioModel:
    """最小 LP 定址场景（1 区，无预置热源——定址是 LP 决策）。

    ``test_build_closed_loop_engine_materializes_lp_sited_sources`` 与
    ``test_thermasim_closed_loop_reproducible_same_seed`` 共用。
    """
    from contracts.scenario import (
        BuildingArchetypeRef,
        ComfortConfig,
        EconomicParams,
        FuelPrices,
        HeatingSeason,
        NetworkConfig,
        NetworkParams,
        OptimizationConfig,
        ScenarioMeta,
        ScenarioModel,
        SitingConstraints,
        SpatialConfig,
        TechnologyConfig,
        TemporalConfig,
        ZoneConfig,
    )

    return ScenarioModel(
        meta=ScenarioMeta(id="s5-sited", name="S5 sited", city="T"),
        spatial=SpatialConfig(
            zones=[
                ZoneConfig(
                    id="0",
                    name="Zone 0",
                    building_archetypes=[
                        BuildingArchetypeRef(
                            type="residential_heavy",
                            count=1,
                            total_floor_area_m2=100.0,
                        )
                    ],
                    siting=SitingConstraints(),
                    existing_sources={},
                )
            ],
            network=NetworkConfig(pipes=[]),
            heat_source_sites=[],  # LP 定址——场景无预置热源
        ),
        temporal=TemporalConfig(
            heating_season=HeatingSeason(start="11-01", end="03-31"),
            time_resolution_h=1,
        ),
        comfort=ComfortConfig(),
        economic=EconomicParams(
            discount_rate=0.05,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=300.0,
                biomass_CNY_per_MWh=200.0,
                coal_CNY_per_MWh=120.0,
            ),
            electricity_price_CNY_per_MWh=650.0,
            grid_emission_factor_tCO2_per_MWh=0.58,
        ),
        network_params=NetworkParams(supply_temp_C=75.0, return_temp_C=45.0),
        technologies=TechnologyConfig(sources={"gas_boiler": {"enabled": True}}, storage={}),
        optimization=OptimizationConfig(),
        demand_source="physics",
    )


def test_build_closed_loop_engine_materializes_lp_sited_sources(
    tmp_path, monkeypatch,
) -> None:
    """闭环引擎必须持有 LP 定址热源（site_{zone}_{tech}）。

    S5 T4 实证：LP 定址场景（heat_source_sites 为空——定址是 LP 决策）经
    scenario_to_sim_spec 构造的引擎零热源，source_setpoints 逐站查收 0 →
    闭环零供热。引擎须由 LP 容量解物化热源（8/4 基线 27.5-29.4°C 是幻影
    注入伪影，掩盖了零热源缺口）。
    """
    import json as _json

    scenario = _s5_sited_scenario()
    scenario_dir = tmp_path / "s5-sited"
    scenario_dir.mkdir()
    (scenario_dir / "scenario.json").write_text(
        _json.dumps(scenario.model_dump(mode="json"), ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))

    engine = validate_module._build_closed_loop_engine(
        scenario_id="s5-sited",
        weather_profile=_FakeWeather(),
        capacities_by_site={"site_0_gas_boiler": 5.0},
        dt_min=60,
    )
    assert "site_0_gas_boiler" in engine._sources
    src = engine._sources["site_0_gas_boiler"]
    assert src._capacity_mw == 5.0
    assert engine._source_node["site_0_gas_boiler"] == "0"


def test_thermasim_closed_loop_engine_uses_lp_sited_sources() -> None:
    """闭环构建走 _build_closed_loop_engine（LP 定址热源物化），非裸场景路径。"""
    import asyncio

    from orchestration.backends import thermasim as backend_module

    class _FakeObservation:
        zone_indoor_temps = {"0": 20.0}

    class _FakeEngine:
        def warm_up(self, hours: float) -> None:
            assert hours == 72.0

        def step(self, command) -> _FakeObservation:
            return _FakeObservation()

    with patch.object(
        validate_module, "_build_closed_loop_engine", return_value=_FakeEngine()
    ) as mock_build, patch.object(
        backend_module, "build_engine", side_effect=AssertionError("unused")
    ):
        result = asyncio.run(
            validate_module._run_thermasim_closed_loop(
                SCENARIO_ID, _FakeWeather(), {"site_0_coal_chp": [1.0]},
                ["0"], window=1, supply_temp=75.0, return_temp=45.0,
                t_min=18.0, t_max=22.0,
                capacities_by_site={"site_0_coal_chp": 2.0},
            )
        )

    assert mock_build.called
    assert mock_build.call_args.kwargs["capacities_by_site"] == {
        "site_0_coal_chp": 2.0
    }
    assert result is not None


# --- ThermaSim closed loop + fallback（8/4 P1：合成占位 → 真实仿真） ---


class _FakeWeather:
    """Minimal WeatherData stand-in for shifted_weather_profile."""

    T_out = [float(v) for v in range(100)]  # noqa: N815 — 领域记号
    GHI = [0.0] * 100
    wind_speed = [1.0] * 100


class _SeasonalWeather:
    """30 天供暖季（720h）：第 10 天最冷（-5°C，冬季代表），季初季末较暖
    （过渡季）——``_winter_medoid_window_start`` 的测试替身。"""

    # 三角折线：d=0 → 8°C，d=10 → -5°C（谷底），d=29 → 6°C
    T_out = [0.0] * 720  # noqa: N815 — 领域记号
    GHI = [0.0] * 720
    wind_speed = [1.0] * 720


_SeasonalWeather.T_out = [
    8.0 - 13.0 * (d / 10.0) if d <= 10
    else -5.0 + 11.0 * (d - 10) / 19.0
    for d in range(30) for _ in range(24)
]


def test_thermasim_closed_loop_drives_steps_and_uses_real_observations() -> None:
    """闭环路径：引擎构建（天气前置 72h 对齐）→ 逐时 step → 观测室内温度。

    P1 接线（2026-08-06）：setpoints 键 = site_id（site_{zone}_{tech}），
    与 engine 的 SourceSpec.source_id 匹配——旧实现用 tech 名聚合，engine
    每站收 0 → 闭环零供热；S5 T4：引擎由 LP 定址热源物化
    （_build_closed_loop_engine，heat_source_sites 为空场景的关键路径）。
    """
    import asyncio

    zone_ids = ["0", "1"]
    dispatch = {
        "site_0_coal_chp": [10.0, 11.0, 12.0],
        "site_1_coal_chp": [0.0, 0.0, 0.0],
    }

    class _FakeObservation:
        def __init__(self, ti: int) -> None:
            self.zone_indoor_temps = {"0": 20.0 + ti, "1": 19.0 + ti}

    class _FakeEngine:
        def warm_up(self, hours: float) -> None:
            assert hours == 72.0

        def step(self, command) -> _FakeObservation:
            ti = int(command.timestep)
            # LP 调度 MW → ControlCommand MW 契约，直接下发（2026-08-05 实证
            # LP 域 = MW；初版 ÷1000 已撤销）；键 = site_id（P1 接线修复）
            assert command.source_setpoints == {
                "site_0_coal_chp": 10.0 + ti,
                "site_1_coal_chp": 0.0,
            }
            return _FakeObservation(ti)

    with patch.object(
        validate_module, "_build_closed_loop_engine", return_value=_FakeEngine()
    ) as mock_build:
        result = asyncio.run(
            validate_module._run_thermasim_closed_loop(
                SCENARIO_ID, _FakeWeather(), dispatch, zone_ids,
                window=3, supply_temp=75.0, return_temp=45.0,
                t_min=18.0, t_max=22.0,
                capacities_by_site={
                    "site_0_coal_chp": 20.0, "site_1_coal_chp": 10.0,
                },
            )
        )

    assert result is not None
    assert len(result["hourly"]) == 3
    assert result["hourly"][0]["indoor_temp"] == {"0": 20.0, "1": 19.0}
    assert result["hourly"][2]["indoor_temp"] == {"0": 22.0, "1": 21.0}
    # LP 调度作为控制命令下发（site_id 键）
    assert result["hourly"][1]["sim_dispatch"] == {
        "site_0_coal_chp": 11.0, "site_1_coal_chp": 0.0,
    }
    # 舒适度由真实观测计算
    assert result["comfort"]["total_hours"] == 6
    assert result["comfort"]["zones"]["0"]["max_temp"] == 22.0
    # 引擎构建天气前置 72h：timesteps = 72 + window，命令步 ti 对齐天气小时 ti
    profile = mock_build.call_args.kwargs["weather_profile"]
    assert len(profile.timesteps) == 75
    assert profile.T_ambient[72] == 0.0  # weather hour 0（T_out[0]）
    # LP 定址热源容量传入引擎构建
    assert mock_build.call_args.kwargs["capacities_by_site"] == {
        "site_0_coal_chp": 20.0, "site_1_coal_chp": 10.0,
    }


def test_thermasim_closed_loop_window_start_offsets_dispatch_and_weather() -> None:
    """审查 F7：window_start 偏移——命令步 ti 取 dispatch[window_start+ti]，
    窗口天气段从 T_out[window_start] 起（引擎构建 profile[72] =
    T_out[window_start]，非季初 T_out[0]）。"""
    import asyncio

    dispatch = {
        "site_0_coal_chp": [float(v) for v in range(100)],
        "site_1_coal_chp": [0.0] * 100,
    }

    class _FakeObservation:
        def __init__(self, ti: int) -> None:
            self.zone_indoor_temps = {"0": 20.0 + ti, "1": 19.0}

    class _FakeEngine:
        def warm_up(self, hours: float) -> None:
            assert hours == 72.0

        def step(self, command):
            ti = int(command.timestep)
            # 命令 ti 对应 LP 基线小时 window_start + ti（窗口起点偏移）
            assert command.source_setpoints == {
                "site_0_coal_chp": 48.0 + ti,
                "site_1_coal_chp": 0.0,
            }
            return _FakeObservation(ti)

    with patch.object(
        validate_module, "_build_closed_loop_engine", return_value=_FakeEngine()
    ) as mock_build:
        result = asyncio.run(
            validate_module._run_thermasim_closed_loop(
                SCENARIO_ID, _FakeWeather(), dispatch, ["0", "1"],
                window=3, window_start=48, supply_temp=75.0, return_temp=45.0,
                t_min=18.0, t_max=22.0,
                capacities_by_site={
                    "site_0_coal_chp": 20.0, "site_1_coal_chp": 10.0,
                },
            )
        )

    assert result is not None
    assert len(result["hourly"]) == 3
    assert result["hourly"][0]["sim_dispatch"]["site_0_coal_chp"] == 48.0
    assert result["hourly"][2]["sim_dispatch"]["site_0_coal_chp"] == 50.0
    # 引擎构建天气：前置 72h + 窗口段从 T_out[48] 起（非 T_out[0]）
    profile = mock_build.call_args.kwargs["weather_profile"]
    assert len(profile.timesteps) == 75
    assert profile.T_ambient[72] == 48.0   # 窗口第 0 小时 = T_out[48]
    assert profile.T_ambient[74] == 50.0   # 窗口末小时 = T_out[50]


def test_medoid_window_start_picks_winter_medoid_week() -> None:
    """审查 F7：窗口起点 = 冬季 medoid 日 × 24（最冷代表日，非季初 0）。"""
    medoid_days = [0, 10, 20, 29]  # 覆盖季初过渡季 / 冬季 / 季末
    start = validate_module._winter_medoid_window_start(
        (medoid_days, [0.25] * 4), _SeasonalWeather()
    )
    assert start == 10 * 24
    assert start > 0  # 非季初过渡季（白昼需求≈0 的 Nov 1 段）
    # 聚类未启用（季长 ≤ 典型日数）→ 保持季初语义
    assert validate_module._winter_medoid_window_start(
        None, _SeasonalWeather()
    ) == 0


def test_thermasim_closed_loop_returns_none_on_service_down() -> None:
    """in-process 引擎构建失败 → 返回 None（调用方回退合成占位，不 500）。"""
    import asyncio

    with patch.object(
        validate_module,
        "_build_closed_loop_engine",
        side_effect=ConnectionError("service down"),
    ):
        result = asyncio.run(
            validate_module._run_thermasim_closed_loop(
                SCENARIO_ID, _FakeWeather(), {"site_0_coal_chp": [1.0]},
                ["0"], window=1, supply_temp=75.0, return_temp=45.0,
                t_min=18.0, t_max=22.0,
                capacities_by_site={"site_0_coal_chp": 2.0},
            )
        )

    assert result is None


# --- 闭环可复现性（S5 review 严重项）：random_seed 固定 ---


def test_thermasim_closed_loop_reproducible_same_seed(
    tmp_path, monkeypatch,
) -> None:
    """同一 /validate 请求两次运行结果一致（闭环引擎 random_seed 固定）。

    S5 review 严重项：修复前 ``_run_thermasim_closed_loop`` 不传
    ``random_seed`` → ``SimulationEngine(default_rng(None))`` 每次从 OS 熵
    取种 → 气象随机游走（engine.py ``N(0, σ=2°C)``/12 步 + GHI 云 Markov
    链）路径不同 → 同一请求实测命中率 1.0/0.917/0.0（不可复现）。本测试
    两次调用同一输入断言 indoor 逐时轨迹与舒适度一致——修复前 RED（未
    播种两次结果不同），``random_seed=42`` 固定后 GREEN。此即 /validate
    可复现性的引擎级证据（warm-up 72h 内扰动已发散，窗口无需很大）。

    窗口 24h 跨多次扰动边界（engine 每 12 步扰动一次）；最小 1 区场景
    （~0.02s/次），全闭环路径（引擎构建 + 72h warm-up + 24 步）。
    """
    import asyncio
    import json as _json

    scenario = _s5_sited_scenario()
    scenario_dir = tmp_path / "s5-sited"
    scenario_dir.mkdir()
    (scenario_dir / "scenario.json").write_text(
        _json.dumps(scenario.model_dump(mode="json"), ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))

    window = 24

    async def _run_once() -> dict | None:
        # 同一输入两次调用——引擎 random_seed 固定后结果逐位一致
        return await validate_module._run_thermasim_closed_loop(
            scenario_id="s5-sited",
            weather=_FakeWeather(),
            dispatch_by_site={"site_0_gas_boiler": [2.0] * window},
            zone_ids=["0"],
            window=window,
            supply_temp=75.0,
            return_temp=45.0,
            t_min=18.0,
            t_max=22.0,
            capacities_by_site={"site_0_gas_boiler": 5.0},
        )

    first = asyncio.run(_run_once())
    second = asyncio.run(_run_once())

    assert first is not None and second is not None
    assert [h["indoor_temp"] for h in first["hourly"]] == [
        h["indoor_temp"] for h in second["hourly"]
    ]
    assert first["comfort"] == second["comfort"]


# --- _build_closed_loop_engine 边界分支（S5 review 合入前项） ---


def _write_s5_scenario(tmp_path, monkeypatch) -> None:
    """把最小 LP 定址场景写到 tmp_path 并指向 THERMANEXUS_CONFIG_DIR。"""
    import json as _json

    scenario = _s5_sited_scenario()
    scenario_dir = tmp_path / "s5-sited"
    scenario_dir.mkdir()
    (scenario_dir / "scenario.json").write_text(
        _json.dumps(scenario.model_dump(mode="json"), ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))


def test_build_closed_loop_engine_empty_capacities_yields_no_sources(
    tmp_path, monkeypatch,
) -> None:
    """空容量解（capacities_by_site={}）→ 引擎零热源，不崩溃不造源。

    S5 T4 实证：LP 定址场景（heat_source_sites 为空）经 scenario_to_sim_spec
    构造的引擎本就零热源——无 x_new/空容量时闭环引擎必须无源可驱。
    """
    _write_s5_scenario(tmp_path, monkeypatch)

    engine = validate_module._build_closed_loop_engine(
        scenario_id="s5-sited",
        weather_profile=_FakeWeather(),
        capacities_by_site={},
        dt_min=60,
    )
    assert engine._sources == {}


def test_build_closed_loop_engine_unknown_tech_warns_and_falls_back_to_gas_boiler(
    tmp_path, monkeypatch, caplog,
) -> None:
    """未知技术 → warning 日志（含技术名）+ 引擎仍建源（gas_boiler 参数兜底）。

    S5 review 项：``_default_source_params`` 对未知技术**静默**回落
    gas_boiler 物理参数——加 warning 使回退可见；引擎仍物化该源
    （efficiency 0.90 / natural_gas），闭环不崩溃。
    """
    _write_s5_scenario(tmp_path, monkeypatch)

    with caplog.at_level(logging.WARNING):
        engine = validate_module._build_closed_loop_engine(
            scenario_id="s5-sited",
            weather_profile=_FakeWeather(),
            capacities_by_site={"site_0_mystery_tech": 5.0},
            dt_min=60,
        )

    # 回退可见：warning 含技术名
    assert any(
        "未知技术" in r.message and "mystery_tech" in r.message
        for r in caplog.records
    )
    # 引擎仍建源：gas_boiler 物理参数
    src = engine._sources["site_0_mystery_tech"]
    assert src._spec.technology == "mystery_tech"
    assert src._spec.cop_or_efficiency == 0.90
    assert src._spec.fuel_type == "natural_gas"
    assert src._spec.emission_factor_tCO2_per_MWh == 0.2


def test_thermasim_closed_loop_malformed_site_key_falls_back_to_synthetic(
    tmp_path, monkeypatch, caplog,
) -> None:
    """畸形 site_id 键（split("_", 2) 解包失败）→ 不崩溃，走合成回退。

    实际行为（读码确认）：``_build_closed_loop_engine`` 对畸形键抛
    ValueError → 被 ``_run_thermasim_closed_loop`` 的通用 except 捕获 →
    记 warning（引擎异常回退合成仿真）→ 返回 None。本测试锁定该安全路径。
    """
    import asyncio

    _write_s5_scenario(tmp_path, monkeypatch)

    with caplog.at_level(logging.WARNING):
        result = asyncio.run(
            validate_module._run_thermasim_closed_loop(
                scenario_id="s5-sited",
                weather=_FakeWeather(),
                dispatch_by_site={"site_0_gas_boiler": [2.0]},
                zone_ids=["0"],
                window=1,
                supply_temp=75.0,
                return_temp=45.0,
                t_min=18.0,
                t_max=22.0,
                capacities_by_site={"broken_key": 5.0},
            )
        )

    assert result is None
    assert any(
        "closed loop failed" in r.message and "ValueError" in r.message
        for r in caplog.records
    )


def test_validate_propagates_random_seed() -> None:
    """B4: ValidateRequest.random_seed 透传至 _run_validation_pipeline
    （None → 默认 42）。"""
    captured: dict = {}

    async def _fake_pipeline(scenario_id: str, window_hours: int = 168,
                             random_seed: int = 42) -> dict:
        captured["scenario_id"] = scenario_id
        captured["window_hours"] = window_hours
        captured["random_seed"] = random_seed
        return _pipeline_result()

    with patch.object(
        validate_module,
        "_run_validation_pipeline",
        new=_fake_pipeline,
    ):
        resp = CLIENT.post(
            "/validate",
            json={"scenarioId": SCENARIO_ID, "windowHours": 24, "randomSeed": 7},
        )
        assert resp.status_code == 200
        assert captured["random_seed"] == 7
        assert captured["window_hours"] == 24

        resp = CLIENT.post(
            "/validate", json={"scenarioId": SCENARIO_ID}
        )
        assert resp.status_code == 200
        assert captured["random_seed"] == 42


# --- I-1（2026-08-08）：op LP infeasible 禁止静默回退（B3 诊断根因）---
# --- + baseline 字段（成功路径标注基线来源，失败路径 None 空壳键）   ---


def _infeasible_pipeline_result(status: str = "infeasible") -> dict:
    """op LP infeasible 的 pipeline 返回（修复后契约：status + diagnosis
    + baseline=None 空壳键，hourly 为空）。"""
    return {
        "scenario_id": SCENARIO_ID,
        "status": status,
        "objective": None,
        "solver_time_s": 1.2,
        "slack_report": {"capacity_limit[gas_boiler,0]": -5.0},
        "diagnosis": {
            "status": "infeasible",
            "conflict": "[operation] 热源容量约束",
            "suggestion": "建议引入更多热源候选，或考虑需求侧响应降低峰值负荷",
            "detail": "I-1 two-stage peak feasibility premise violated — "
                      "operation LP infeasible (no fallback)",
        },
        "baseline": None,
        "hourly": [],
        "comfort": {
            "total_hours": 0,
            "violation_hours": 0,
            "max_overshoot_c": 0.0,
            "zones": {},
        },
        "stress_test_result": None,
    }


def test_validate_operation_infeasible_returns_error_no_fallback() -> None:
    """op LP infeasible → status=infeasible + diagnosis + baseline=None +
    空 hourly——不再回退投资典型日调度（B3 诊断根因：回退掩盖两阶段前提破裂）。"""
    with patch.object(
        validate_module,
        "_run_validation_pipeline",
        new=AsyncMock(return_value=_infeasible_pipeline_result()),
    ):
        resp = CLIENT.post("/validate", json={"scenarioId": SCENARIO_ID})

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "infeasible"
    assert data["hourly"] == []
    assert data["baseline"] is None
    assert data["diagnosis"] is not None
    assert data["diagnosis"]["status"] == "infeasible"
    assert "[operation]" in data["diagnosis"]["conflict"]
    assert data["comfort"]["totalHours"] == 0


def test_validate_operation_optimal_baseline_operation() -> None:
    """op LP optimal → baseline="operation"（成功路径标注基线来源）。"""
    with patch.object(
        validate_module,
        "_run_validation_pipeline",
        new=AsyncMock(return_value=_pipeline_result()),
    ):
        resp = CLIENT.post("/validate", json={"scenarioId": SCENARIO_ID})

    assert resp.status_code == 200
    data = resp.json()
    assert data["baseline"] == "operation"
    assert data["hourly"]


def test_validate_investment_infeasible_baseline_none() -> None:
    """投资 LP infeasible → 同样空壳键（status=infeasible + baseline=None）。"""
    inv_fail = _infeasible_pipeline_result()
    inv_fail["diagnosis"] = {
        "status": "infeasible",
        "conflict": "[investment] 热源容量约束",
        "suggestion": "建议引入更多热源候选，或考虑需求侧响应降低峰值负荷",
        "detail": None,
    }
    with patch.object(
        validate_module,
        "_run_validation_pipeline",
        new=AsyncMock(return_value=inv_fail),
    ):
        resp = CLIENT.post("/validate", json={"scenarioId": SCENARIO_ID})

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "infeasible"
    assert data["baseline"] is None
    assert data["hourly"] == []
    assert "[investment]" in data["diagnosis"]["conflict"]
