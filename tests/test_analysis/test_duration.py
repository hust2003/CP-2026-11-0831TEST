"""全季负荷持续曲线测试。"""

import numpy as np
import pytest

from thermanexus.analysis.duration import load_duration_curve


def _season(n_t=24, n_z=3, seed=0):
    rng = np.random.default_rng(seed)
    return rng.uniform(20.0, 80.0, size=(n_t, n_z))


def test_loads_monotonic_descending():
    res = load_duration_curve(_season(n_t=48, n_z=4))
    loads = res["load_mw"]
    assert all(a >= b for a, b in zip(loads, loads[1:]))
    assert len(loads) == 48


def test_energy_conservation():
    demand = _season(n_t=24, n_z=3)
    res = load_duration_curve(demand)
    assert sum(res["load_mw"]) == pytest.approx(res["energy_mwh"])
    assert res["energy_mwh"] == pytest.approx(float(demand.sum()))


def test_peak_is_max_hourly_total():
    demand = _season(n_t=48, n_z=2)
    res = load_duration_curve(demand)
    hourly = demand.sum(axis=1)
    assert res["peak_mw"] == pytest.approx(float(hourly.max()))
    assert res["load_mw"][0] == pytest.approx(float(hourly.max()))


def test_hours_range_and_cdf():
    res = load_duration_curve(_season(n_t=36, n_z=3))
    assert res["hours"] == list(range(1, 37))
    cdf = res["cdf"]
    assert len(cdf) == 36
    assert cdf[-1] == pytest.approx(1.0)
    assert all(0.0 <= v <= 1.0 for v in cdf)
    assert all(b >= a for a, b in zip(cdf, cdf[1:]))
    # first entry is the peak-hour energy share, strictly positive here
    assert cdf[0] > 0.0


def test_empty_season():
    res = load_duration_curve(np.empty((0, 3)))
    assert res["hours"] == []
    assert res["load_mw"] == []
    assert res["peak_mw"] == 0.0
    assert res["energy_mwh"] == 0.0
    assert res["cdf"] == []


def test_single_timestep():
    res = load_duration_curve(np.array([[5.0], [7.0], [2.0]]))
    assert res["hours"] == [1, 2, 3]
    assert res["load_mw"] == pytest.approx([7.0, 5.0, 2.0])
    assert res["peak_mw"] == 7.0
    assert res["energy_mwh"] == pytest.approx(14.0)


def test_1d_input_treated_as_single_zone():
    res = load_duration_curve(np.array([3.0, 1.0, 2.0]))
    assert res["load_mw"] == pytest.approx([3.0, 2.0, 1.0])
    assert res["energy_mwh"] == pytest.approx(6.0)


def test_all_zero_demand():
    res = load_duration_curve(np.zeros((10, 2)))
    assert res["peak_mw"] == 0.0
    assert res["energy_mwh"] == 0.0
    assert res["cdf"] == [0.0] * 10


def test_invalid_ndim_raises():
    with pytest.raises(ValueError):
        load_duration_curve(np.zeros((2, 3, 4)))
