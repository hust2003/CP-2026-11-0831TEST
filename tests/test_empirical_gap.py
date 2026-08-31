"""scripts/empirical_gap.py 的单元测试。"""

import subprocess
import sys

import pytest

from scripts.empirical_gap import (
    _demand_profile,
    build_base_model,
    build_milp_model,
    solve_model,
)


def test_demand_profile_shape():
    """Demand profile has correct shape and is positive."""
    d = _demand_profile(24, 2)
    assert d.shape == (24, 2)
    assert (d > 0).all()


def test_demand_two_peaks():
    """Demand profile has morning (h~6) and evening (h~18) peaks."""
    d = _demand_profile(24, 1).flatten()
    peak_morning = d[4:9].argmax() + 4
    peak_evening = d[16:21].argmax() + 16
    assert 5 <= peak_morning <= 7, f"morning peak at h={peak_morning}"
    assert 17 <= peak_evening <= 19, f"evening peak at h={peak_evening}"


def test_lp_model_feasible():
    """LP model solves to optimal."""
    m = build_base_model(6, ["z1"], ["coal_chp", "gas_boiler"],
                         {"coal_chp": {"z1": 100.0}, "gas_boiler": {"z1": 50.0}})
    result = solve_model(m, mip=False)
    assert "optimal" in result["status"]
    assert result["objective"] > 0


def test_milp_model_feasible():
    """MILP model solves to optimal with binary commitment."""
    caps = {"coal_chp": {"z1": 100.0}, "gas_boiler": {"z1": 50.0}}
    m = build_milp_model(6, ["z1"], ["coal_chp", "gas_boiler"], caps)
    result = solve_model(m, mip=True)
    assert "optimal" in result["status"]
    assert result["objective"] > 0


def test_milp_obj_ge_lp_obj():
    """MILP objective >= LP objective (integer constraint can only increase cost)."""
    zone_ids = ["z1"]
    source_ids = ["coal_chp", "gas_boiler"]
    caps = {"coal_chp": {"z1": 100.0}, "gas_boiler": {"z1": 50.0}}

    lp = build_base_model(6, zone_ids, source_ids, caps)
    lp_result = solve_model(lp, mip=False)

    milp = build_milp_model(6, zone_ids, source_ids, caps)
    milp_result = solve_model(milp, mip=True)

    assert milp_result["objective"] >= lp_result["objective"] - 1e-3


def test_gap_computation():
    """Gap is non-negative and finite."""
    zone_ids = ["z1"]
    source_ids = ["coal_chp", "gas_boiler"]
    caps = {"coal_chp": {"z1": 100.0}, "gas_boiler": {"z1": 50.0}}

    lp = build_base_model(12, zone_ids, source_ids, caps)
    lp_r = solve_model(lp, mip=False)

    milp = build_milp_model(12, zone_ids, source_ids, caps)
    milp_r = solve_model(milp, mip=True)

    gap = milp_r["objective"] - lp_r["objective"]
    gap_pct = gap / lp_r["objective"] * 100

    assert gap >= -1e-3
    assert 0 <= gap_pct < 50  # sanity bound


@pytest.mark.slow
def test_script_cli_runs():
    """CLI entry point runs and produces gap output."""
    result = subprocess.run(
        [sys.executable, "scripts/empirical_gap.py", "--hours", "12"],
        capture_output=True,
        text=True,
        cwd=".",
        timeout=60,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert "gap" in result.stdout.lower() or "Gap" in result.stdout
    assert "Verdict:" in result.stdout
