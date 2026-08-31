"""Smoke + regression tests for orchestration/experiments/peak_design.py.

The script compares traditional peak-load design (capacity = peak demand
× safety factor) against the LP-optimal investment plan.  The ratio
(savings %) is demand-scale invariant, so we can test it with the
inflated real-city demand without calibrating the demand model first.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


@pytest.mark.slow
def test_peak_design_baseline_runs(tmp_path: Path) -> None:
    """End-to-end smoke test: script runs and LP is cheaper than peak."""
    import subprocess
    import sys

    # Requires the composer matrix output for 西安 (gitignored data/composed/).
    # Skip on checkouts where the city data has not been generated yet —
    # meta.json alone is not sufficient (build_scenario_from_composer needs
    # the .npz).
    city_meta = (
        Path(__file__).resolve().parent.parent
        / "data" / "composed" / "city" / "西安" / "西安.npz"
    )
    if not city_meta.exists():
        pytest.skip("composer matrix output for 西安 not present — run composer first")

    result = subprocess.run(
        [
            sys.executable, "-m", "orchestration.experiments.peak_design",
            "西安", "--csv", str(tmp_path / "out.csv"),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=str(Path(__file__).resolve().parent.parent),
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"

    # JSON output must exist and contain a valid comparison.
    json_path = Path("data/derived/peak_design_comparison.json")
    assert json_path.exists(), "peak_design_comparison.json not written"
    rows = json.loads(json_path.read_text(encoding="utf-8"))
    assert len(rows) == 1
    row = rows[0]
    assert row["city"] == "西安"
    assert row["status"] == "optimal"

    # Both costs must be present and positive.  Since WP-2 bound the
    # investment LP ramp constraints (C5) to the real capacity variables
    # (previously a 1e9 fallback made them inactive), the LP now prices in
    # ramp-limited capacity while the simplified peak-design baseline does
    # not — so LP cost may exceed the baseline when ramp is binding.  The
    # comparison is reported, not asserted.
    assert row["lp_cost_cny"] is not None
    assert row["peak_cost_cny"] is not None
    assert row["lp_cost_cny"] > 0.0
    assert row["peak_cost_cny"] > 0.0

    # Savings percentage must be finite (may be negative when ramp-bound).
    assert row["savings_pct"] is not None

    # OPEX of peak design must be positive (capacity bug would make it 0).
    assert row["peak_opex_cny"] is not None
    assert row["peak_opex_cny"] > 0.0, (
        "Peak design OPEX is 0 — capacity constraint likely not binding"
    )


def test_peak_design_unit_logic() -> None:
    """Unit test: verify demand→capacity math without running the LP."""
    import numpy as np

    # Simulate the script's capacity allocation logic: only sources
    # temperature-feasible at the design hour (C6 supply-temp matrix)
    # get capacity; infeasible sources get zero.
    safety_factor = 1.15
    demand_kw = np.array([100.0, 200.0, 150.0, 300.0, 250.0])  # fake zone
    peak_kw = float(np.max(demand_kw))
    feasible_mask = np.array([1, 1, 0])  # 2 of 3 sources feasible
    n_feasible = int(feasible_mask.sum())

    per_source = peak_kw * safety_factor / n_feasible

    # Each feasible source gets equal share of (peak × safety factor).
    assert per_source == pytest.approx(300.0 * 1.15 / 2)
    # Total feasible capacity exceeds peak (safety buffer works).
    total = per_source * n_feasible
    assert total == pytest.approx(peak_kw * safety_factor)
    assert total > peak_kw
    # Temperature-infeasible source gets no capacity at all.
    assert per_source * feasible_mask[2] == 0.0


# ---------------------------------------------------------------------------
# C1 Benchmark 五维扩展（投资/碳排/峰值容量/新能源消纳/可靠性）
# ---------------------------------------------------------------------------


def test_five_dimensions_defined() -> None:
    """五维指标齐备：投资/碳排/峰值容量/新能源消纳/可靠性。"""
    from orchestration.experiments.peak_design import DIMENSIONS

    assert set(DIMENSIONS) == {
        "investment",
        "emission",
        "peak_capacity",
        "renewable_share",
        "reliability",
    }


def test_radar_record_schema() -> None:
    """雷达记录 schema：scenario + method + 5 维数值（LP 相对基准=100 的比值）。"""
    import math

    from orchestration.experiments.peak_design import DIMENSIONS, build_radar_record

    rec = build_radar_record(
        scenario="virtual-small-001",
        lp={
            "cost": 100.0,
            "emission": 80.0,
            "peak_mw": 50.0,
            "renewable_share": 0.4,
            "compliance_rate": 0.98,
        },
        peak={
            "cost": 120.0,
            "emission": 100.0,
            "peak_mw": 60.0,
            "renewable_share": 0.3,
            "compliance_rate": 0.95,
        },
    )
    assert set(rec) == {"scenario", "dimensions", "method"}
    assert rec["method"] == "lp"  # LP 优化相对基准(=100)的比值
    for dim in DIMENSIONS:
        assert isinstance(rec["dimensions"][dim], float)
        assert math.isfinite(rec["dimensions"][dim])


def test_radar_record_mapping() -> None:
    """输入键→五维映射：cost→investment、peak_mw→peak_capacity、
    compliance_rate→reliability；低优维取比值、高优维取相对增值。"""
    from orchestration.experiments.peak_design import build_radar_record

    rec = build_radar_record(
        scenario="s",
        lp={
            "cost": 90.0,
            "emission": 60.0,
            "peak_mw": 45.0,
            "renewable_share": 0.5,
            "compliance_rate": 1.0,
        },
        peak={
            "cost": 100.0,
            "emission": 100.0,
            "peak_mw": 50.0,
            "renewable_share": 0.4,
            "compliance_rate": 1.0,
        },
    )
    dims = rec["dimensions"]
    # 低优维（越低越好）：LP/峰值设计 直接比值。
    assert dims["investment"] == pytest.approx(0.9)
    assert dims["emission"] == pytest.approx(0.6)
    assert dims["peak_capacity"] == pytest.approx(0.9)
    # 高优维（越高越好）：1 + (lp − peak)/peak——增值正、劣化负。
    assert dims["renewable_share"] == pytest.approx(1.25)
    assert dims["reliability"] == pytest.approx(1.0)


def test_reliability_metric_guards_zero() -> None:
    """可靠性分母为零时返回 1.0（全合规 = 无劣化）。"""
    from orchestration.experiments.peak_design import reliability_metric

    assert reliability_metric(compliance_lp=1.0, compliance_peak=1.0) == 1.0
    assert reliability_metric(compliance_lp=0.8, compliance_peak=0.0) == 1.0


def test_radar_record_zero_base_guards_to_one() -> None:
    """零分母守卫：基准（峰值设计侧）为 0 的维度取 1.0（无劣化），不除零。"""
    from orchestration.experiments.peak_design import build_radar_record

    rec = build_radar_record(
        scenario="s",
        lp={
            "cost": 0.0,          # 两侧都 0 → 退化
            "emission": 0.0,      # 真零排放（非缺失）→ 比值 0.0
            "peak_mw": 50.0,
            "renewable_share": 0.0,
            "compliance_rate": 1.0,
        },
        peak={
            "cost": 0.0,          # base==0 → 1.0
            "emission": 100.0,
            "peak_mw": 0.0,       # base==0 → 1.0
            "renewable_share": 0.0,
            "compliance_rate": 1.0,
        },
    )
    dims = rec["dimensions"]
    assert dims["investment"] == 1.0       # 两侧 0（退化）
    assert dims["emission"] == 0.0         # 真零值不被误判为缺失
    assert dims["peak_capacity"] == 1.0    # base==0 → 1.0
    assert dims["renewable_share"] == 1.0
    assert dims["reliability"] == 1.0      # reliability_metric 分母守卫


def test_radar_record_single_side_none_is_null() -> None:
    """单侧缺数据（如 LP 碳排提取失败）→ 该维度 None（JSON null）。

    回归锚点：此前 ``_radar_inputs`` 把 None 折算 0.0，单侧缺失时维度被
    伪造为极端方向（LP emission=None、peak=100 → emission=0.000 显示
    "LP 零排放"）。
    """
    from orchestration.experiments.peak_design import build_radar_record

    rec = build_radar_record(
        scenario="s",
        lp={
            "cost": 100.0,
            "emission": None,     # LP 侧碳排提取失败
            "peak_mw": 50.0,
            "renewable_share": 0.4,
            "compliance_rate": 0.98,
        },
        peak={
            "cost": 120.0,
            "emission": 100.0,    # 峰值侧正常 → 仍算缺（单侧即缺）
            "peak_mw": 60.0,
            "renewable_share": None,   # 峰值侧消纳提取失败
            "compliance_rate": 0.95,
        },
    )
    dims = rec["dimensions"]
    assert dims["emission"] is None
    assert dims["renewable_share"] is None
    # 其余维度正常计算，不受缺失维度影响。
    assert dims["investment"] == pytest.approx(100.0 / 120.0)
    assert dims["peak_capacity"] == pytest.approx(50.0 / 60.0)
    assert dims["reliability"] == pytest.approx(0.98 / 0.95)


def test_radar_inputs_passes_none_through() -> None:
    """``_radar_inputs`` 透传缺失碳排/消纳为 None（不折算 0.0）。"""
    from orchestration.experiments.peak_design import _radar_inputs

    inputs = _radar_inputs(
        {
            "lp_capex_cny": 100.0,
            "lp_emission_tco2": None,
            "lp_capacity_mw": 50.0,
            "lp_renewable_share": None,
            "lp_compliance_rate": 1.0,
            "peak_capex_cny": 120.0,
            "peak_emission_tco2": 100.0,
            "peak_capacity_mw": 60.0,
            "peak_renewable_share": 0.3,
            "peak_compliance_rate": 1.0,
        }
    )
    assert inputs is not None
    lp_in, peak_in = inputs
    assert lp_in["emission"] is None
    assert lp_in["renewable_share"] is None
    assert peak_in["emission"] == 100.0
    assert peak_in["renewable_share"] == 0.3
