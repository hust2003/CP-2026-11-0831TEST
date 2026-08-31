"""持久化基准与 LP 差距计算的测试。"""

import types

import numpy as np
import pytest

from thermanexus.optimization.solver import SolveResult


class DummyFuel:
    coal_CNY_per_MWh = 120
    natural_gas_CNY_per_MWh = 200
    biomass_CNY_per_MWh = 150


class DummyEconomic:
    discount_rate = 0.05
    carbon_price_CNY_per_tCO2 = 0.0
    grid_emission_factor_tCO2_per_MWh = 0.5
    electricity_price_CNY_per_MWh = 650
    fuel_prices = DummyFuel()


class DummyConfig:
    def __init__(self):
        self.economic = DummyEconomic()
        self.techno_economic = None


class DummyModelInput:
    def __init__(self, demand, zone_ids, source_ids):
        self.demand = demand
        self.n_timesteps = demand.shape[0]
        self.n_zones = demand.shape[1]
        self.zone_ids = zone_ids
        self.source_ids = source_ids


def test_persistence_benchmark_returns_dict():
    """Benchmark returns a dict with expected keys."""
    from thermanexus.optimization.benchmarks import run_persistence_benchmark

    config = DummyConfig()
    mi = DummyModelInput(
        demand=np.array([[50.0]]),
        zone_ids=["z1"],
        source_ids=["coal_chp"],
    )
    capacities = {"coal_chp": {"z1": 100.0}}

    result = run_persistence_benchmark(config, mi, capacities)
    assert "total_cost" in result
    assert "total_emission" in result
    assert "violation_count" in result
    assert result["total_cost"] >= 0
    assert result["violation_count"] == 0


def test_persistence_benchmark_reports_violations_when_capacity_insufficient():
    """Violation count > 0 when capacity is too low."""
    from thermanexus.optimization.benchmarks import run_persistence_benchmark

    config = DummyConfig()
    mi = DummyModelInput(
        demand=np.array([[200.0]]),
        zone_ids=["z1"],
        source_ids=["coal_chp"],
    )
    capacities = {"coal_chp": {"z1": 50.0}}

    result = run_persistence_benchmark(config, mi, capacities)
    assert result["violation_count"] > 0


def test_persistence_benchmark_reads_techno_economic():
    """基准效率/排放应从 techno_economic 目录读取，而非硬编码默认。

    P1-3 口径对称修复：化石源排放按 LP 侧口径 = ef/η × 供热量
    （objectives.py 直接燃料项），不再 ef 直乘。
    """
    from thermanexus.optimization.benchmarks import run_persistence_benchmark

    class _SourceParams:
        efficiency = 0.9
        emission_factor_tCO2_per_MWh = 0.4

    config = DummyConfig()
    config.techno_economic = types.SimpleNamespace(
        source_params={"coal_chp": _SourceParams()}
    )
    mi = DummyModelInput(
        demand=np.array([[50.0]]),
        zone_ids=["z1"],
        source_ids=["coal_chp"],
    )
    capacities = {"coal_chp": {"z1": 100.0}}

    result = run_persistence_benchmark(config, mi, capacities)
    assert result["total_cost"] == pytest.approx(50.0 * 120 / 0.9)
    assert result["total_emission"] == pytest.approx(50.0 * 0.4 / 0.9)


def test_persistence_benchmark_grid_electric_matches_lp():
    """电网电热源（air_source_hp）排放/成本与 LP 口径对齐。

    LP 侧：x_grid_import = x_out/η（C11 电平衡），排放 = grid_ef ×
    x_grid_import = grid_ef/η 每 MWh 热；成本 = 电价/η（fuel_cost 路由
    _is_grid_electric → electricity_price_CNY_per_MWh）。基准必须同口径，
    不得因目录 ef=0 而计零排放、零成本。
    """
    from thermanexus.optimization.benchmarks import run_persistence_benchmark

    class _SourceParams:
        efficiency = 3.0
        emission_factor_tCO2_per_MWh = 0.0

    config = DummyConfig()
    config.techno_economic = types.SimpleNamespace(
        source_params={"air_source_hp": _SourceParams()}
    )
    mi = DummyModelInput(
        demand=np.array([[50.0]]),
        zone_ids=["z1"],
        source_ids=["air_source_hp"],
    )
    capacities = {"air_source_hp": {"z1": 100.0}}

    result = run_persistence_benchmark(config, mi, capacities)
    # DummyEconomic: grid_ef=0.5, 电价=650 CNY/MWh
    assert result["total_emission"] == pytest.approx(50.0 * 0.5 / 3.0)
    assert result["total_cost"] == pytest.approx(50.0 * 650 / 3.0)


def test_persistence_benchmark_free_sources_unchanged():
    """免费源（太阳能/余热）口径零变化：零燃料、零排放。"""
    from thermanexus.optimization.benchmarks import run_persistence_benchmark

    class _SourceParams:
        efficiency = 0.9
        emission_factor_tCO2_per_MWh = 0.0

    config = DummyConfig()
    config.techno_economic = types.SimpleNamespace(
        source_params={
            "industrial_waste_heat": _SourceParams(),
            "solar_thermal": _SourceParams(),
        }
    )
    mi = DummyModelInput(
        demand=np.array([[50.0]]),
        zone_ids=["z1"],
        source_ids=["industrial_waste_heat", "solar_thermal"],
    )
    capacities = {
        "industrial_waste_heat": {"z1": 30.0},
        "solar_thermal": {"z1": 30.0},
    }

    result = run_persistence_benchmark(config, mi, capacities)
    assert result["total_cost"] == 0.0
    assert result["total_emission"] == 0.0
    assert result["violation_count"] == 0


def test_compute_gap_positive_when_lp_better():
    """LP cost should not exceed baseline cost."""
    from thermanexus.optimization.benchmarks import compute_gap

    lp_result = SolveResult(status="optimal", objective=900)
    baseline = {"total_cost": 1000, "total_emission": 50, "violation_count": 0}

    gap = compute_gap(lp_result, baseline)
    assert gap["cost_gap_pct"] >= 0  # LP better → gap positive
    assert gap["feasibility_gap"] == 0
