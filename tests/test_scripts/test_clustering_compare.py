"""C3 聚类对比——指标计算、schema 与 pipeline 特征矩阵 parity 守卫。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from orchestration.experiments.clustering_compare import (
    _KNOWN_FINDINGS,
    build_demand_matrix,
    silhouette_score_series,
    within_cluster_distance,
)


def _write_scenario(tmp_path: Path, scenario_id: str = "parity") -> Path:
    """最小单 zone 场景 JSON（仿 tests/test_pipeline.py B5 夹具）。"""
    from contracts import (
        ComfortConfig,
        EconomicParams,
        FuelPrices,
        HeatingSeason,
        NetworkConfig,
        NetworkParams,
        OptimizationConfig,
        ScenarioMeta,
        ScenarioModel,
        SpatialConfig,
        TechnologyConfig,
        TemporalConfig,
        ZoneConfig,
    )

    scenario = ScenarioModel(
        meta=ScenarioMeta(id=scenario_id, name="parity", created="2026-08-13"),
        spatial=SpatialConfig(
            zones=[ZoneConfig(id="0", name="Z0")],
            network=NetworkConfig(pipes=[]),
            heat_source_sites=[],
        ),
        temporal=TemporalConfig(
            heating_season=HeatingSeason(start="12-01", end="02-28"),
            n_typical_days=2,
        ),
        comfort=ComfortConfig(T_min=18.0, T_max=22.0),
        economic=EconomicParams(
            discount_rate=0.05,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=300.0,
                biomass_CNY_per_MWh=200.0,
                coal_CNY_per_MWh=150.0,
            ),
            electricity_price_CNY_per_MWh=600.0,
            grid_emission_factor_tCO2_per_MWh=0.57,
        ),
        network_params=NetworkParams(),
        technologies=TechnologyConfig(sources={}, storage={}),
        optimization=OptimizationConfig(),
    )
    path = tmp_path / f"{scenario_id}.json"
    path.write_text(
        json.dumps(json.loads(scenario.model_dump_json(by_alias=True))),
        encoding="utf-8",
    )
    return path


def test_silhouette_two_well_separated_clusters() -> None:
    """两个明显分离的簇 → 轮廓系数接近 1。"""
    rng = np.random.default_rng(0)
    a = rng.normal(0, 0.1, (50, 2))
    b = rng.normal(10, 0.1, (50, 2))
    x = np.vstack([a, b])
    labels = np.array([0] * 50 + [1] * 50)
    s = silhouette_score_series(x, labels)
    assert 0.8 < float(np.mean(s)) <= 1.0


def test_within_cluster_distance_schema() -> None:
    x = np.array([[0.0, 0.0], [1.0, 0.0], [10.0, 10.0]])
    labels = np.array([0, 0, 1])
    wcd = within_cluster_distance(x, labels)
    assert len(wcd) == 2
    assert wcd[0] == pytest.approx(0.5)


def test_silhouette_every_point_own_cluster_returns_nan() -> None:
    """M-4：每点一簇（n_labels == n_samples）→ NaN 而非 sklearn ValueError。"""
    x = np.random.default_rng(0).normal(0, 1, (6, 3))
    labels = np.arange(6)
    s = silhouette_score_series(x, labels)
    assert s.shape == (6,)
    assert np.isnan(s).all()


def test_demand_matrix_parity_with_pipeline(monkeypatch, tmp_path) -> None:
    """Important 2：build_demand_matrix 与 pipeline 内部特征矩阵构造逐位一致。

    monkeypatch ``thermanexus.data.clustering.select_typical_days``（pipeline
    在函数局部 import 它，module attribute patch 在调用时生效）捕获 pipeline
    传入的特征矩阵，断言与 ``build_demand_matrix(pipeline.demand_dict, ...)``
    相等——pipeline 侧构造一旦漂移（如索引约定改动）此测试即红。
    """
    import thermanexus.data.clustering as clustering_mod
    import thermanexus.data.demand as demand_mod
    from thermanexus.data.pipeline import run_scenario_pipeline

    scenario_path = _write_scenario(tmp_path)

    # 平需求 → 不依赖物理需求生成，矩阵结构完全可控
    def fake_demand(zones, T_out, I_solar, T_indoor, **_kw) -> dict:
        return {(t, z.id): 100.0 for t in range(len(T_out)) for z in zones}

    captured: dict[str, np.ndarray] = {}

    def fake_select(demand_2d, n_clusters):
        captured["demand_2d"] = np.array(demand_2d, copy=True)
        return [0, 1], [0.6, 0.4]

    monkeypatch.setattr(demand_mod, "generate_demand_profiles", fake_demand)
    monkeypatch.setattr(clustering_mod, "select_typical_days", fake_select)

    pipeline = run_scenario_pipeline(
        "parity", scenario_path=scenario_path, n_typical_days=2
    )
    assert "demand_2d" in captured  # 聚类路径确实被触发（非全季兜底）

    expected = build_demand_matrix(
        pipeline.demand_dict,
        pipeline.config.spatial.zones,
        len(pipeline.weather.T_out),
    )
    assert captured["demand_2d"].shape == expected.shape
    assert np.array_equal(captured["demand_2d"], expected)


def test_compare_one_result_contains_notes(monkeypatch, tmp_path) -> None:
    """输出 JSON 顶层含 notes 字符串数组（7.67% 归因落盘，报告组可消费）。"""
    import thermanexus.data.paths as paths_mod
    from orchestration.experiments.clustering_compare import compare_one

    scenario_path = _write_scenario(tmp_path)
    # compare_one 内部用默认场景路径解析——重定向到 tmp 夹具
    monkeypatch.setattr(paths_mod, "scenario_path", lambda _sid: scenario_path)

    result = compare_one("parity", [2], accuracy_k=2, run_lp=False)
    notes = result["notes"]
    assert isinstance(notes, list) and len(notes) == len(_KNOWN_FINDINGS)
    assert all(isinstance(n, str) and n for n in notes)
    assert any("7.67%" in n for n in notes)
    assert any("optimal" in n for n in notes)
