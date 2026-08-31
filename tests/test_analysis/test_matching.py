"""源荷匹配矩阵测试。"""

import numpy as np
import pytest

from thermanexus.analysis.matching import source_load_matching


def _flat_dispatch(n_t=24):
    rng = np.random.default_rng(1)
    return {
        "boiler": rng.uniform(0.0, 20.0, n_t),
        "chp": rng.uniform(0.0, 30.0, n_t),
        "tces": rng.uniform(0.0, 10.0, n_t),
    }


def _nested_dispatch(n_t=24):
    rng = np.random.default_rng(2)
    return {
        "boiler": {"z1": rng.uniform(0.0, 10.0, n_t), "z2": rng.uniform(0.0, 10.0, n_t)},
        "chp": {"z1": rng.uniform(0.0, 15.0, n_t), "z2": rng.uniform(0.0, 15.0, n_t)},
    }


def _demand(n_t=24):
    rng = np.random.default_rng(3)
    return rng.uniform(20.0, 60.0, n_t)


def _default_bins():
    return ["0.00-0.25", "0.25-0.50", "0.50-0.75", "0.75-1.00"]


def test_flat_shape_matrix_and_total():
    dispatch = _flat_dispatch()
    demand = _demand()
    res = source_load_matching(dispatch, demand, list(dispatch), [])
    assert res["quantile_bins"] == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert list(res["matrix"]) == ["boiler", "chp", "tces"]
    for src in dispatch:
        assert set(res["matrix"][src]) == set(_default_bins())
    expected_total = float(sum(v.sum() for v in dispatch.values()))
    assert res["total_mwh"] == pytest.approx(expected_total)
    matrix_total = float(sum(
        mwh for src in res["matrix"] for mwh in res["matrix"][src].values()
    ))
    assert matrix_total == pytest.approx(expected_total)


def test_nested_shape_matches_zone_sum():
    dispatch = _nested_dispatch()
    demand = _demand()
    res = source_load_matching(dispatch, demand, list(dispatch), [])
    expected_total = float(
        sum(v.sum() for zmap in dispatch.values() for v in zmap.values())
    )
    assert res["total_mwh"] == pytest.approx(expected_total)


def test_nested_shape_with_zone_subset():
    dispatch = _nested_dispatch()
    demand = _demand()
    # only z1 counts per source
    res = source_load_matching(dispatch, demand, list(dispatch), ["z1"])
    expected_total = float(
        sum(zmap["z1"].sum() for zmap in dispatch.values())
    )
    assert res["total_mwh"] == pytest.approx(expected_total)


def test_all_zero_demand_single_bin():
    demand = np.zeros(24)
    dispatch = {"a": np.full(24, 5.0)}
    res = source_load_matching(dispatch, demand, ["a"], [])
    row = res["matrix"]["a"]
    assert row["0.00-0.25"] == pytest.approx(5.0 * 24)
    assert sum(row.values()) == pytest.approx(5.0 * 24)


def test_single_timestep():
    res = source_load_matching(
        {"a": np.array([5.0])},
        np.array([40.0]),
        ["a"],
        [],
    )
    assert res["quantile_bins"] == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert res["total_mwh"] == pytest.approx(5.0)
    assert res["matrix"]["a"]["0.00-0.25"] == pytest.approx(5.0)


def test_bin_boundaries_assign_correctly():
    demand = np.array([10.0, 30.0, 50.0, 70.0, 90.0])
    # quantile thresholds: min=10, q25=30, q50=50, q75=70, max=90;
    # interior boundaries strictly below the value -> bin index
    dispatch = {"s1": demand}  # hourly output == demand
    res = source_load_matching(dispatch, demand, ["s1"], [])
    row = res["matrix"]["s1"]
    assert row["0.00-0.25"] == pytest.approx(40.0)   # 10 + 30 (tie -> lower bin)
    assert row["0.25-0.50"] == pytest.approx(50.0)
    assert row["0.50-0.75"] == pytest.approx(70.0)
    assert row["0.75-1.00"] == pytest.approx(90.0)


def test_custom_quantiles():
    demand = np.array([10.0, 40.0, 70.0])
    dispatch = {"a": np.array([1.0, 2.0, 3.0])}
    res = source_load_matching(dispatch, demand, ["a"], [],
                               load_quantiles=[0.0, 0.5, 1.0])
    assert res["quantile_bins"] == [0.0, 0.5, 1.0]
    assert list(res["matrix"]["a"]) == ["0.00-0.50", "0.50-1.00"]
    # thresholds: min=10, median=40, max=70 -> interior [40]
    assert res["matrix"]["a"]["0.00-0.50"] == pytest.approx(1.0 + 2.0)
    assert res["matrix"]["a"]["0.50-1.00"] == pytest.approx(3.0)


def test_missing_source_raises():
    with pytest.raises(ValueError, match="missing from dispatch"):
        source_load_matching({"a": np.zeros(5)}, np.zeros(5), ["a", "b"], [])


def test_length_mismatch_raises():
    with pytest.raises(ValueError, match="length"):
        source_load_matching({"a": np.zeros(5)}, np.zeros(6), ["a"], [])


def test_invalid_quantiles_raise():
    dispatch = {"a": np.zeros(4)}
    with pytest.raises(ValueError, match="at least two"):
        source_load_matching(dispatch, np.zeros(4), ["a"], [], load_quantiles=[0.0])
    with pytest.raises(ValueError, match="non-decreasing"):
        source_load_matching(dispatch, np.zeros(4), ["a"], [],
                             load_quantiles=[0.0, 0.9, 0.1, 1.0])
    with pytest.raises(ValueError, match="\\[0, 1\\]"):
        source_load_matching(dispatch, np.zeros(4), ["a"], [],
                             load_quantiles=[-0.1, 1.0])


def test_empty_season():
    res = source_load_matching({}, np.empty(0), [], [])
    assert res["total_mwh"] == 0.0
    assert res["matrix"] == {}
