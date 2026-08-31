"""_write_matrices 逐栋热工数组——与 _compute_building_stats 同口径（zone 和自洽）。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from composer.pipeline import (
    _building_design_heat_load_kW,
    _building_dhw_avg_load_kW,
    _building_persons,
    _compute_building_stats,
    _write_matrices,
)


def _buildings_df() -> pd.DataFrame:
    rows = [
        # building_type, era, floor_area, is_heated, zone, persons, dhw_unit, has_dhw
        ("residential", "pre-1980", 1000.0, True, 0, 30.0, 40.0, True),
        ("residential", "post-2015", 2000.0, True, 0, 60.0, 40.0, True),
        ("commercial", "2001-2015", 3000.0, True, 1, 150.0, 20.0, False),
        ("industrial", "pre-1980", 5000.0, False, 1, 0.0, 30.0, True),
        ("public", "1980-2000", 1000.0, True, 1, None, 25.0, True),  # None persons
        ("residential", "unknown-era", 500.0, True, 0, 10.0, 40.0, True),
    ]
    df = pd.DataFrame(
        rows,
        columns=[
            "building_type", "era", "floor_area_m2", "is_heated",
            "zone_id", "persons", "dhw_unit_L_per_person_day", "has_dhw",
        ],
    )
    df["zone_id"] = df["zone_id"].astype(int)
    return df


def test_helpers_zone_sum_match_stats():
    """npz helper 输出 zone 求和 == meta building_stats（自洽判据 ≤0.01% + 0.05 kW）。"""
    buildings = _buildings_df()
    stats = _compute_building_stats(buildings, climate_zone="north")
    design = _building_design_heat_load_kW(buildings)
    dhw = _building_dhw_avg_load_kW(buildings)
    persons = _building_persons(buildings)

    zids = sorted(set(buildings["zone_id"]))
    for z in zids:
        mask = buildings["zone_id"].to_numpy() == z
        key = f"zone_{z}"
        assert np.isclose(
            float(np.sum(design[mask])), stats["design_heat_load_kW"][key],
            rtol=1e-4, atol=0.05,
        ), f"design zone {z}"
        assert np.isclose(
            float(np.sum(dhw[mask])), stats["dhw_avg_load_kW"][key],
            rtol=1e-4, atol=0.05,
        ), f"dhw zone {z}"
        assert np.isclose(
            float(np.sum(persons[mask])), stats["persons"][key],
            rtol=1e-4, atol=0.05,
        ), f"persons zone {z}"


def test_unheated_zero_and_nan_filled():
    buildings = _buildings_df()
    design = _building_design_heat_load_kW(buildings)
    dhw = _building_dhw_avg_load_kW(buildings)
    persons = _building_persons(buildings)

    unheated = buildings["is_heated"].to_numpy() == False  # noqa: E712
    assert np.all(design[unheated] == 0.0)
    assert np.all(dhw[unheated] == 0.0)
    assert np.all(persons[unheated] == 0.0)
    assert not np.isnan(persons).any()  # None persons → 0
    commercial_mask = (buildings["building_type"] == "commercial").to_numpy()
    assert np.all(dhw[commercial_mask] == 0.0)


def test_write_matrices_wires_thermal_arrays(tmp_path):
    """_write_matrices 实际写盘：npz 含三数组且数值与 helper 一致。"""
    buildings = _buildings_df()
    # _write_matrices 需要的其余列（centroid/footprint）
    buildings["centroid_lon"] = 108.9
    buildings["centroid_lat"] = 34.2
    buildings["footprint_area_m2"] = buildings["floor_area_m2"] * 0.5

    _write_matrices(str(tmp_path), "test", buildings, rng=None)
    npz = np.load(tmp_path / "test" / "test.npz")
    assert "design_heat_load_kW" in npz
    assert "dhw_avg_load_kW" in npz
    assert "persons" in npz
    np.testing.assert_allclose(
        npz["design_heat_load_kW"],
        _building_design_heat_load_kW(buildings),
        rtol=1e-6,
    )
    np.testing.assert_allclose(
        npz["dhw_avg_load_kW"],
        _building_dhw_avg_load_kW(buildings),
        rtol=1e-6,
    )
    np.testing.assert_allclose(
        npz["persons"],
        _building_persons(buildings),
        rtol=1e-6,
    )
