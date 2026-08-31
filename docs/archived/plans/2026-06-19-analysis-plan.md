# analysis/ — Post-Processing Metrics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement 10 analysis modules as pure functions (zero Pyomo dependency) that consume solver output dicts and Config to produce metrics, cost breakdowns, emission reports, and diagnostic data for the API layer, frontend charts, and LLM co-pilot.

**Architecture:** Each module is an independent pure function file — `(result: dict, config: Config) → float | dict | dataclass`. No imports from optimization/, physics/, or forge/. All functions accept plain dict inputs (isomorphic with SolveResult dataclass and API JSON). Modules have zero internal dependencies on each other — any can be developed and tested in isolation.

**Tech Stack:** Python 3.14, NumPy, Pydantic (Config types only), pytest

**Implementation order:** economics → emissions → metrics (Batch 1, Sprint 2) → comfort_quality → exergy (Batch 2, Sprint 4) → sensitivity → explain → capture → exergy_storage (Batch 3, Sprint 5) → coupling_diagnostics (Batch 4, Sprint 5–6)

---

## Input Data Contract

All analysis functions accept `dict` for solver results (isomorphic with `SolveResult` dataclass from `thermanexus/optimization/solver.py` when implemented). Each function documents which keys it reads. This section defines the canonical keys used across modules.

```python
# Canonical result dict keys consumed by analysis modules:
#   total_cost: float               — total annualized cost [CNY]
#   total_heat_delivered_mwh: float — total heat delivered over period [MWh]
#   capex_annual: float             — annualized capital cost [CNY]
#   fuel_cost: float                — annual fuel cost [CNY]
#   electricity_cost: float         — annual grid electricity cost [CNY]
#   carbon_cost: float              — annual carbon emission cost [CNY]
#   total_emission_tco2: float      — total CO₂ emission [tCO₂]
#   dual_values: dict[str, float]   — constraint name → dual value
#   dispatch: dict[str, list[float]] — source_id → hourly output [MW] (|T| hours)
#   capacities: dict[str, float]    — source_id → installed capacity [MW]
#   soc_trajectory: dict[str, list[float]] — storage_id → hourly SOC [MWh] (|T| hours)
#   T_indoor: list[float]           — indoor temperature trajectory [°C] (|T| hours)
```

---

### Task 0: Update `__init__.py` exports skeleton

**Files:**
- Modify: `thermanexus/analysis/__init__.py`

- [ ] **Step 1: Add placeholder imports (commented) for all planned modules**

```python
"""Post-processing analysis — pure functions, zero Pyomo dependency.

Implemented:
    decision.py     — Pareto front knee-point detection (91 lines, 9 tests)
    economics.py    — LCOH, cost breakdown
    emissions.py    — total emissions, emission intensity
    metrics.py      — capacity factor, renewable penetration, storage utilization
    comfort_quality.py — comfort satisfaction, temperature volatility
    exergy.py       — exergy efficiency by grade/tech/period
    sensitivity.py  — parametric sweep
    explain.py      — dual → engineering-language interpreter
    capture.py      — MAC curve, heat recovery decomposition, carbon break-even
    exergy_storage.py — TCES grade-time matrix, charging penalty
    coupling_diagnostics.py — coupling strength coefficient

Planned (Sprint 5–6):
    sensitivity.py, explain.py, capture.py, exergy_storage.py, coupling_diagnostics.py
"""

from thermanexus.analysis.decision import knee_point
from thermanexus.analysis.economics import CostBreakdown, cost_breakdown, levelized_cost_of_heat
from thermanexus.analysis.emissions import emission_intensity, total_emissions
from thermanexus.analysis.metrics import capacity_factor, renewable_penetration, storage_utilization

__all__ = [
    "knee_point",
    "CostBreakdown",
    "cost_breakdown",
    "levelized_cost_of_heat",
    "total_emissions",
    "emission_intensity",
    "capacity_factor",
    "renewable_penetration",
    "storage_utilization",
]
```

- [ ] **Step 2: Commit**

```bash
git add thermanexus/analysis/__init__.py
git commit -m "feat(analysis): update __init__.py exports for Sprint 2 modules"
```

Note: The `__init__.py` will fail to import until the modules exist. Add the import lines *after* each module is implemented, or use `try/except` if CI runs before all modules land. Recommended: add imports in the commit for each module task, not all at once here. This task just establishes the target state.

---

### Task 1: `economics.py` — LCOH + Cost Breakdown

**Files:**
- Create: `thermanexus/analysis/economics.py`
- Create: `tests/test_economics.py`

- [ ] **Step 1: Write failing tests for `levelized_cost_of_heat` and `cost_breakdown`**

```python
"""Tests for thermanexus.analysis.economics — LCOH and cost breakdown."""

import pytest

from thermanexus.analysis.economics import (
    CostBreakdown,
    cost_breakdown,
    levelized_cost_of_heat,
)


# ---------------------------------------------------------------------------
# Synthetic fixtures
# ---------------------------------------------------------------------------


def _make_result(**overrides):
    """Build a minimal result dict with defaults for all keys economics reads."""
    data = {
        "total_cost": 1_000_000.0,
        "total_heat_delivered_mwh": 10_000.0,
        "capex_annual": 300_000.0,
        "fuel_cost": 400_000.0,
        "electricity_cost": 200_000.0,
        "carbon_cost": 100_000.0,
    }
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# levelized_cost_of_heat
# ---------------------------------------------------------------------------


class TestLevelizedCostOfHeat:
    def test_lcoh_positive(self):
        result = _make_result(total_cost=1_000_000, total_heat_delivered_mwh=10_000)
        lcoh = levelized_cost_of_heat(result, config=None)
        assert lcoh == pytest.approx(100.0)  # CNY/MWh

    def test_lcoh_zero_delivery_raises(self):
        result = _make_result(total_heat_delivered_mwh=0.0)
        with pytest.raises(ValueError, match="zero"):
            levelized_cost_of_heat(result, config=None)


# ---------------------------------------------------------------------------
# cost_breakdown
# ---------------------------------------------------------------------------


class TestCostBreakdown:
    def test_components_sum_to_total(self):
        result = _make_result(
            capex_annual=300, fuel_cost=400, electricity_cost=200, carbon_cost=100
        )
        cb = cost_breakdown(result, config=None)
        assert cb.total == pytest.approx(1000.0)
        assert cb.capex + cb.fuel + cb.electricity + cb.carbon == pytest.approx(cb.total)

    def test_all_components_nonnegative(self):
        result = _make_result()
        cb = cost_breakdown(result, config=None)
        assert cb.capex >= 0
        assert cb.fuel >= 0
        assert cb.electricity >= 0
        assert cb.carbon >= 0

    def test_cost_breakdown_dataclass_fields(self):
        result = _make_result(carbon_cost=50.0)
        cb = cost_breakdown(result, config=None)
        assert isinstance(cb, CostBreakdown)
        assert cb.carbon == pytest.approx(50.0)

    def test_lcoh_consistent_with_breakdown(self):
        """LCOH from total_cost == LCOH from breakdown total."""
        result = _make_result()
        cb = cost_breakdown(result, config=None)
        lcoh_from_total = levelized_cost_of_heat(result, config=None)
        lcoh_from_breakdown = cb.total / result["total_heat_delivered_mwh"]
        assert lcoh_from_total == pytest.approx(lcoh_from_breakdown)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_economics.py -v
```

Expected: `ModuleNotFoundError: No module named 'thermanexus.analysis.economics'`

- [ ] **Step 3: Implement `economics.py`**

```python
"""Economic post-processing — LCOH, cost breakdown.

Pure functions: accept result dict + Config, return numbers or dataclasses.
Zero Pyomo dependency.  Consumed by API layer and frontend CostChart.

References
----------
- LCOH methodology: ``docs/derivations/algorithm/12-lcoh.md`` (planned)
- Interface contracts: ``docs/design/interface-contracts.md`` §6
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class CostBreakdown:
    """Annualised cost decomposition.

    Attributes
    ----------
    capex : float
        Annualised capital expenditure [CNY].
    fuel : float
        Annual fuel cost [CNY].
    electricity : float
        Annual grid electricity purchase cost [CNY].
    carbon : float
        Annual carbon emission cost [CNY].
    total : float
        Sum of the four components [CNY].
    """

    capex: float
    fuel: float
    electricity: float
    carbon: float

    @property
    def total(self) -> float:
        return self.capex + self.fuel + self.electricity + self.carbon


def levelized_cost_of_heat(result: dict, config: Any = None) -> float:
    """Compute levelised cost of heat.

    Parameters
    ----------
    result : dict
        Must contain ``"total_cost"`` (float, CNY) and
        ``"total_heat_delivered_mwh"`` (float, MWh).
    config : Any, optional
        Reserved for future use (e.g. currency conversion).  Ignored.

    Returns
    -------
    float
        LCOH [CNY/MWh].

    Raises
    ------
    ValueError
        If ``total_heat_delivered_mwh`` is zero or missing.
    """
    total_cost = float(result["total_cost"])
    heat = float(result["total_heat_delivered_mwh"])
    if heat <= 0:
        raise ValueError("total_heat_delivered_mwh must be positive; got zero")
    return total_cost / heat


def cost_breakdown(result: dict, config: Any = None) -> CostBreakdown:
    """Decompose annual cost into CAPEX, fuel, electricity, and carbon.

    Parameters
    ----------
    result : dict
        Must contain ``"capex_annual"``, ``"fuel_cost"``,
        ``"electricity_cost"``, ``"carbon_cost"`` (all float, CNY).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    CostBreakdown
    """
    return CostBreakdown(
        capex=float(result["capex_annual"]),
        fuel=float(result["fuel_cost"]),
        electricity=float(result["electricity_cost"]),
        carbon=float(result["carbon_cost"]),
    )
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_economics.py -v --cov=thermanexus.analysis.economics --cov-report=term-missing
```

Expected: 5 passed, coverage ≥ 90%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/analysis/economics.py tests/test_economics.py thermanexus/analysis/__init__.py
git commit -m "feat(analysis): add LCOH + cost breakdown (economics.py)"
```

---

### Task 2: `emissions.py` — Total Emissions + Emission Intensity

**Files:**
- Create: `thermanexus/analysis/emissions.py`
- Create: `tests/test_emissions.py`

- [ ] **Step 1: Write failing tests**

```python
"""Tests for thermanexus.analysis.emissions — emission metrics."""

import pytest

from thermanexus.analysis.emissions import emission_intensity, total_emissions


def _make_result(**overrides):
    data = {
        "total_emission_tco2": 5000.0,
        "total_heat_delivered_mwh": 10_000.0,
    }
    data.update(overrides)
    return data


class TestTotalEmissions:
    def test_positive(self):
        result = _make_result(total_emission_tco2=5000.0)
        assert total_emissions(result, config=None) == pytest.approx(5000.0)

    def test_zero(self):
        result = _make_result(total_emission_tco2=0.0)
        assert total_emissions(result, config=None) == 0.0


class TestEmissionIntensity:
    def test_basic(self):
        result = _make_result(total_emission_tco2=5000.0, total_heat_delivered_mwh=10_000.0)
        assert emission_intensity(result, config=None) == pytest.approx(0.5)  # tCO₂/MWh

    def test_zero_heat_raises(self):
        result = _make_result(total_heat_delivered_mwh=0.0)
        with pytest.raises(ValueError, match="zero"):
            emission_intensity(result, config=None)

    def test_intensity_nonnegative(self):
        result = _make_result(total_emission_tco2=0.0, total_heat_delivered_mwh=100.0)
        assert emission_intensity(result, config=None) >= 0
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_emissions.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement `emissions.py`**

```python
"""Emission post-processing — total emissions and emission intensity.

Pure functions: accept result dict, return floats.  Zero Pyomo dependency.
Consumed by API layer and frontend EmissionChart.

References
----------
- Emission accounting: ``docs/derivations/algorithm/13-emissions.md`` (planned)
"""

from __future__ import annotations

from typing import Any


def total_emissions(result: dict, config: Any = None) -> float:
    """Return total CO₂ emissions.

    Parameters
    ----------
    result : dict
        Must contain ``"total_emission_tco2"`` (float, tCO₂).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    float
        Total CO₂ emission [tCO₂].
    """
    return float(result["total_emission_tco2"])


def emission_intensity(result: dict, config: Any = None) -> float:
    """Compute emission intensity per unit of heat delivered.

    Parameters
    ----------
    result : dict
        Must contain ``"total_emission_tco2"`` (float, tCO₂) and
        ``"total_heat_delivered_mwh"`` (float, MWh).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    float
        Emission intensity [tCO₂ / MWh].

    Raises
    ------
    ValueError
        If ``total_heat_delivered_mwh`` is zero or missing.
    """
    emission = float(result["total_emission_tco2"])
    heat = float(result["total_heat_delivered_mwh"])
    if heat <= 0:
        raise ValueError("total_heat_delivered_mwh must be positive; got zero")
    return emission / heat
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_emissions.py -v --cov=thermanexus.analysis.emissions --cov-report=term-missing
```

Expected: 4 passed, coverage ≥ 90%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/analysis/emissions.py tests/test_emissions.py thermanexus/analysis/__init__.py
git commit -m "feat(analysis): add total emissions + emission intensity (emissions.py)"
```

---

### Task 3: `metrics.py` — Capacity Factor, Renewable Penetration, Storage Utilization

**Files:**
- Create: `thermanexus/analysis/metrics.py`
- Create: `tests/test_metrics.py`

- [ ] **Step 1: Write failing tests**

```python
"""Tests for thermanexus.analysis.metrics — operational performance indicators."""

import numpy as np
import pytest

from thermanexus.analysis.metrics import (
    capacity_factor,
    renewable_penetration,
    storage_utilization,
)


# ---------------------------------------------------------------------------
# Synthetic fixtures
# ---------------------------------------------------------------------------


def _make_dispatch():
    """Return a dispatch dict with 3 sources × 10 hours."""
    return {
        "coal_chp": [80.0, 80.0, 80.0, 80.0, 80.0, 80.0, 80.0, 80.0, 80.0, 80.0],
        "solar_thermal": [0.0, 0.0, 10.0, 20.0, 30.0, 40.0, 30.0, 20.0, 10.0, 0.0],
        "gas_boiler": [20.0, 20.0, 10.0, 0.0, 0.0, 0.0, 0.0, 0.0, 10.0, 20.0],
    }


def _make_capacities():
    return {"coal_chp": 100.0, "solar_thermal": 50.0, "gas_boiler": 100.0}


def _make_soc():
    """Return a storage SOC trajectory with 2 storages × 10 hours."""
    return {
        "ttes": [30.0, 25.0, 20.0, 15.0, 10.0, 15.0, 25.0, 35.0, 40.0, 40.0],
        "ptes": [100.0, 100.0, 98.0, 96.0, 94.0, 92.0, 90.0, 88.0, 86.0, 84.0],
    }


# ---------------------------------------------------------------------------
# capacity_factor
# ---------------------------------------------------------------------------


class TestCapacityFactor:
    def test_full_load(self):
        dispatch = {"src": [100.0] * 10}
        capacities = {"src": 100.0}
        cf = capacity_factor(dispatch, capacities)
        assert cf["src"] == pytest.approx(1.0)

    def test_half_load(self):
        dispatch = {"src": [50.0] * 10}
        capacities = {"src": 100.0}
        cf = capacity_factor(dispatch, capacities)
        assert cf["src"] == pytest.approx(0.5)

    def test_zero_capacity(self):
        dispatch = {"src": [10.0] * 10}
        capacities = {"src": 0.0}
        cf = capacity_factor(dispatch, capacities)
        assert cf["src"] == 0.0

    def test_in_range(self):
        cf = capacity_factor(_make_dispatch(), _make_capacities())
        for v in cf.values():
            assert 0.0 <= v <= 1.0

    def test_keys_match(self):
        cf = capacity_factor(_make_dispatch(), _make_capacities())
        assert set(cf.keys()) == {"coal_chp", "solar_thermal", "gas_boiler"}


# ---------------------------------------------------------------------------
# renewable_penetration
# ---------------------------------------------------------------------------


class TestRenewablePenetration:
    def test_all_renewable(self):
        dispatch = {"solar": [10.0] * 10}
        result = renewable_penetration(dispatch, renewable_ids=["solar"])
        assert result == pytest.approx(1.0)

    def test_none_renewable(self):
        dispatch = {"coal": [10.0] * 10}
        result = renewable_penetration(dispatch, renewable_ids=[])
        assert result == pytest.approx(0.0)

    def test_mixed(self):
        dispatch = {"solar": [10.0] * 5, "coal": [10.0] * 5}
        result = renewable_penetration(dispatch, renewable_ids=["solar"])
        assert result == pytest.approx(0.5)

    def test_in_range(self):
        dispatch = _make_dispatch()
        result = renewable_penetration(dispatch, renewable_ids=["solar_thermal"])
        assert 0.0 <= result <= 1.0

    def test_zero_total(self):
        dispatch = {"solar": [0.0] * 10}
        result = renewable_penetration(dispatch, renewable_ids=["solar"])
        assert result == 0.0


# ---------------------------------------------------------------------------
# storage_utilization
# ---------------------------------------------------------------------------


class TestStorageUtilization:
    def test_keys_match_input(self):
        util = storage_utilization(_make_soc())
        assert set(util.keys()) == {"ttes", "ptes"}

    def test_utilization_in_range(self):
        util = storage_utilization(_make_soc())
        for v in util.values():
            assert 0.0 <= v <= 1.0

    def test_constant_soc(self):
        soc = {"tank": [50.0] * 10}
        util = storage_utilization(soc)
        assert util["tank"] == pytest.approx(0.5)
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_metrics.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement `metrics.py`**

```python
"""Operational performance indicators — capacity factor, renewable penetration,
storage utilisation.

Pure functions: accept dict inputs, return dict or float.  Zero Pyomo dependency.
Consumed by API layer and frontend charts.

References
----------
- Capacity factor definition: ``docs/derivations/algorithm/14-metrics.md`` (planned)
"""

from __future__ import annotations

from typing import Any


def capacity_factor(dispatch: dict, capacities: dict) -> dict[str, float]:
    """Compute capacity factor for each heat source.

    Capacity factor = mean hourly output / installed capacity.
    If installed capacity is zero, returns 0.0 for that source.

    Parameters
    ----------
    dispatch : dict[str, list[float]]
        Per-source hourly output [MW].  Each value is a list of |T| floats.
    capacities : dict[str, float]
        Per-source installed capacity [MW].

    Returns
    -------
    dict[str, float]
        Capacity factor per source, each in [0, 1].
    """
    result = {}
    for src_id, output in dispatch.items():
        cap = float(capacities.get(src_id, 0.0))
        if cap <= 0:
            result[src_id] = 0.0
        else:
            result[src_id] = float(sum(output) / len(output) / cap)
    return result


def renewable_penetration(
    dispatch: dict, renewable_ids: list[str] | None = None, config: Any = None
) -> float:
    """Compute renewable energy penetration fraction.

    Penetration = total renewable heat output / total heat output.
    Both summed over all timesteps.

    Parameters
    ----------
    dispatch : dict[str, list[float]]
        Per-source hourly output [MW].
    renewable_ids : list[str] or None
        Source IDs considered renewable.  If ``None``, returns 0.0.
    config : Any, optional
        Reserved for future auto-detection of renewable sources from
        ``config.techno_economic.source_params``.

    Returns
    -------
    float
        Renewable penetration fraction in [0, 1].
    """
    renewable_ids = renewable_ids or []
    total_all = sum(sum(v) for v in dispatch.values())
    if total_all <= 0:
        return 0.0
    total_renewable = sum(sum(dispatch[rid]) for rid in renewable_ids if rid in dispatch)
    return total_renewable / total_all


def storage_utilization(soc_trajectory: dict) -> dict[str, float]:
    """Compute storage utilisation from state-of-charge trajectory.

    Utilisation = mean SOC / max SOC over the period.  If the trajectory
    is flat or max is zero, returns the mean value.

    Parameters
    ----------
    soc_trajectory : dict[str, list[float]]
        Per-storage hourly state-of-charge [MWh] or normalised [0–1].

    Returns
    -------
    dict[str, float]
        Utilisation per storage, each in [0, 1].
    """
    result = {}
    for sto_id, soc in soc_trajectory.items():
        if not soc:
            result[sto_id] = 0.0
            continue
        max_soc = max(soc)
        if max_soc <= 0:
            result[sto_id] = 0.0
        else:
            result[sto_id] = float(sum(soc) / len(soc) / max_soc)
    return result
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_metrics.py -v --cov=thermanexus.analysis.metrics --cov-report=term-missing
```

Expected: 12 passed, coverage ≥ 90%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/analysis/metrics.py tests/test_metrics.py thermanexus/analysis/__init__.py
git commit -m "feat(analysis): add capacity factor, renewable penetration, storage utilization (metrics.py)"
```

---

### Task 4: `comfort_quality.py` — Comfort Satisfaction + Temperature Volatility

**Files:**
- Create: `thermanexus/analysis/comfort_quality.py`
- Create: `tests/test_comfort_quality.py`

- [ ] **Step 1: Write failing tests**

```python
"""Tests for thermanexus.analysis.comfort_quality — indoor comfort metrics."""

import numpy as np
import pytest

from thermanexus.analysis.comfort_quality import (
    comfort_satisfaction_hours,
    overshoot_frequency,
    temperature_volatility,
)


class TestComfortSatisfactionHours:
    def test_all_in_bounds(self):
        T = np.array([19.0, 20.0, 21.0, 20.0, 19.5])
        result = comfort_satisfaction_hours(T, bounds=(18.0, 22.0))
        assert result == pytest.approx(1.0)

    def test_half_out_of_bounds(self):
        T = np.array([17.0, 20.0, 23.0, 20.0])
        result = comfort_satisfaction_hours(T, bounds=(18.0, 22.0))
        assert result == pytest.approx(0.5)

    def test_all_below(self):
        T = np.array([15.0] * 10)
        result = comfort_satisfaction_hours(T, bounds=(18.0, 22.0))
        assert result == pytest.approx(0.0)

    def test_boundary_inclusive(self):
        T = np.array([18.0, 22.0])
        result = comfort_satisfaction_hours(T, bounds=(18.0, 22.0))
        assert result == pytest.approx(1.0)


class TestTemperatureVolatility:
    def test_constant(self):
        T = np.array([20.0] * 10)
        assert temperature_volatility(T) == pytest.approx(0.0)

    def test_varying(self):
        T = np.array([19.0, 20.0, 21.0, 20.0, 19.0])
        result = temperature_volatility(T)
        expected = float(np.std(T, ddof=1))
        assert result == pytest.approx(expected)


class TestOvershootFrequency:
    def test_no_overshoot(self):
        T = np.array([19.0, 20.0, 21.0])
        assert overshoot_frequency(T, upper_bound=22.0) == 0

    def test_some_overshoot(self):
        T = np.array([19.0, 23.0, 21.0, 24.0])
        assert overshoot_frequency(T, upper_bound=22.0) == 2

    def test_all_overshoot(self):
        T = np.array([23.0] * 5)
        assert overshoot_frequency(T, upper_bound=22.0) == 5
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_comfort_quality.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement `comfort_quality.py`**

```python
"""Indoor thermal comfort quality metrics.

Pure functions: accept numpy arrays, return float or int.  Zero Pyomo dependency.
Consumed by API layer and MPC dashboard.

References
----------
- Comfort bounds: ``docs/design/key-assumptions.md`` § comfort
- 1R1C indoor temperature model: ``docs/derivations/physics/A1-building-1r1c.md``
"""

from __future__ import annotations

import numpy as np


def comfort_satisfaction_hours(
    T_indoor: np.ndarray, bounds: tuple[float, float] = (18.0, 22.0)
) -> float:
    """Fraction of hours where indoor temperature is within comfort bounds.

    Parameters
    ----------
    T_indoor : np.ndarray
        Indoor temperature time series [°C], shape (T,) or (T, Z).
    bounds : tuple[float, float]
        (T_min, T_max) in °C.  Bounds are inclusive.

    Returns
    -------
    float
        Comfort satisfaction fraction in [0, 1].
    """
    T_min, T_max = bounds
    T = np.asarray(T_indoor, dtype=float)
    in_bounds = np.sum((T >= T_min) & (T <= T_max))
    total = T.size
    return float(in_bounds / total) if total > 0 else 0.0


def temperature_volatility(T_indoor: np.ndarray) -> float:
    """Compute the standard deviation of indoor temperature.

    Uses sample standard deviation (ddof=1).  For a single observation,
    returns 0.0.

    Parameters
    ----------
    T_indoor : np.ndarray
        Indoor temperature time series [°C].

    Returns
    -------
    float
        Temperature standard deviation [°C].
    """
    T = np.asarray(T_indoor, dtype=float).ravel()
    if T.size < 2:
        return 0.0
    return float(np.std(T, ddof=1))


def overshoot_frequency(T_indoor: np.ndarray, upper_bound: float = 22.0) -> int:
    """Count the number of hours indoor temperature exceeds the upper bound.

    Parameters
    ----------
    T_indoor : np.ndarray
        Indoor temperature time series [°C].
    upper_bound : float
        Maximum acceptable temperature [°C].

    Returns
    -------
    int
        Number of hours with overshoot.
    """
    T = np.asarray(T_indoor, dtype=float)
    return int(np.sum(T > upper_bound))
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_comfort_quality.py -v --cov=thermanexus.analysis.comfort_quality --cov-report=term-missing
```

Expected: 8 passed, coverage ≥ 90%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/analysis/comfort_quality.py tests/test_comfort_quality.py thermanexus/analysis/__init__.py
git commit -m "feat(analysis): add comfort satisfaction, temperature volatility, overshoot (comfort_quality.py)"
```

---

### Task 5: `exergy.py` — Exergy Efficiency by Grade, Technology, and Period

**Files:**
- Create: `thermanexus/analysis/exergy.py`
- Create: `tests/test_exergy.py`

- [ ] **Step 1: Write failing tests**

```python
"""Tests for thermanexus.analysis.exergy — exergy efficiency metrics."""

import pytest

from thermanexus.analysis.exergy import (
    exergy_efficiency_by_grade,
    exergy_efficiency_by_period,
    exergy_efficiency_by_tech,
)


def _make_result():
    return {
        "exergy_input_high": 500.0,
        "exergy_input_medium": 300.0,
        "exergy_input_low": 200.0,
        "exergy_output_high": 400.0,
        "exergy_output_medium": 240.0,
        "exergy_output_low": 160.0,
        "exergy_input_by_tech": {
            "coal_chp": 500.0,
            "air_source_hp": 300.0,
            "solar_thermal": 200.0,
        },
        "exergy_output_by_tech": {
            "coal_chp": 400.0,
            "air_source_hp": 240.0,
            "solar_thermal": 160.0,
        },
        "exergy_by_period": {
            "Jan": {"input": 400.0, "output": 320.0},
            "Feb": {"input": 350.0, "output": 280.0},
            "Mar": {"input": 250.0, "output": 200.0},
        },
    }


class TestExergyEfficiencyByGrade:
    def test_high_grade_efficiency(self):
        eff = exergy_efficiency_by_grade(_make_result())
        assert eff["high"] == pytest.approx(400.0 / 500.0)

    def test_all_efficiencies_in_range(self):
        eff = exergy_efficiency_by_grade(_make_result())
        for v in eff.values():
            assert 0.0 <= v <= 1.0

    def test_keys(self):
        eff = exergy_efficiency_by_grade(_make_result())
        assert set(eff.keys()) == {"high", "medium", "low"}

    def test_zero_input(self):
        result = {
            "exergy_input_high": 0.0,
            "exergy_input_medium": 100.0,
            "exergy_input_low": 100.0,
            "exergy_output_high": 10.0,
            "exergy_output_medium": 80.0,
            "exergy_output_low": 90.0,
        }
        eff = exergy_efficiency_by_grade(result)
        assert eff["high"] == 0.0


class TestExergyEfficiencyByTech:
    def test_chp_efficiency(self):
        eff = exergy_efficiency_by_tech(_make_result())
        assert eff["coal_chp"] == pytest.approx(400.0 / 500.0)

    def test_keys_match_input(self):
        eff = exergy_efficiency_by_tech(_make_result())
        assert set(eff.keys()) == {"coal_chp", "air_source_hp", "solar_thermal"}


class TestExergyEfficiencyByPeriod:
    def test_january(self):
        eff = exergy_efficiency_by_period(_make_result())
        assert eff["Jan"] == pytest.approx(320.0 / 400.0)

    def test_all_periods(self):
        eff = exergy_efficiency_by_period(_make_result())
        assert set(eff.keys()) == {"Jan", "Feb", "Mar"}
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_exergy.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement `exergy.py`**

```python
"""Exergy efficiency post-processing — by grade, technology, and period.

Pure functions: accept result dict, return dict[str, float].  Zero Pyomo dependency.
Consumed by API layer (exergy Sankey data, dashboard heatmaps).

Exergy efficiency η_ex = exergy_output / exergy_input for a given grouping.
Values are in [0, 1]; zero input → zero efficiency.

References
----------
- Exergy accounting: ``docs/derivations/physics/G1-exergy-efficiency.md`` (planned)
- Grade classification: ``docs/design/key-assumptions.md`` § temperature grades
"""

from __future__ import annotations

from typing import Any


def exergy_efficiency_by_grade(result: dict, config: Any = None) -> dict[str, float]:
    """Compute exergy efficiency for each temperature grade.

    Parameters
    ----------
    result : dict
        Must contain float keys: ``"exergy_input_high"``,
        ``"exergy_input_medium"``, ``"exergy_input_low"``,
        ``"exergy_output_high"``, ``"exergy_output_medium"``,
        ``"exergy_output_low"`` (all MWh).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    dict[str, float]
        Efficiency per grade: ``{"high": η, "medium": η, "low": η}``.
    """
    return {
        "high": _safe_ratio(result["exergy_output_high"], result["exergy_input_high"]),
        "medium": _safe_ratio(result["exergy_output_medium"], result["exergy_input_medium"]),
        "low": _safe_ratio(result["exergy_output_low"], result["exergy_input_low"]),
    }


def exergy_efficiency_by_tech(result: dict, config: Any = None) -> dict[str, float]:
    """Compute exergy efficiency per technology.

    Parameters
    ----------
    result : dict
        Must contain ``"exergy_input_by_tech"`` and
        ``"exergy_output_by_tech"``, both ``dict[str, float]`` (MWh).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    dict[str, float]
        Efficiency per technology ID.
    """
    input_by_tech = result["exergy_input_by_tech"]
    output_by_tech = result["exergy_output_by_tech"]
    return {
        tech: _safe_ratio(output_by_tech.get(tech, 0.0), input_by_tech.get(tech, 0.0))
        for tech in input_by_tech
    }


def exergy_efficiency_by_period(result: dict, config: Any = None) -> dict[str, float]:
    """Compute exergy efficiency per time period (month or season).

    Parameters
    ----------
    result : dict
        Must contain ``"exergy_by_period"``: ``dict[str, dict]`` where each
        inner dict has ``"input"`` and ``"output"`` float keys (MWh).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    dict[str, float]
        Efficiency per period key.
    """
    periods = result["exergy_by_period"]
    return {p: _safe_ratio(d["output"], d["input"]) for p, d in periods.items()}


def _safe_ratio(output: float, input_: float) -> float:
    """Return output / input, or 0.0 if input is zero."""
    if input_ <= 0:
        return 0.0
    ratio = output / input_
    return float(max(0.0, min(1.0, ratio)))
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_exergy.py -v --cov=thermanexus.analysis.exergy --cov-report=term-missing
```

Expected: 7 passed, coverage ≥ 90%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/analysis/exergy.py tests/test_exergy.py thermanexus/analysis/__init__.py
git commit -m "feat(analysis): add exergy efficiency by grade/tech/period (exergy.py)"
```

---

### Task 6: `sensitivity.py` — Parametric Sweep

**Files:**
- Create: `thermanexus/analysis/sensitivity.py`
- Create: `tests/test_sensitivity.py`

- [ ] **Step 1: Write failing tests**

```python
"""Tests for thermanexus.analysis.sensitivity — parametric sweep."""

import pytest

from thermanexus.analysis.sensitivity import parametric_sweep


def _fake_solve(param_value: float, config=None):
    """A fake solve_fn that returns a result dict with objective = param^2."""
    return {
        "total_cost": param_value**2,
        "total_emission_tco2": 100.0 - param_value,
    }


class TestParametricSweep:
    def test_output_length_matches_input(self):
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        results = parametric_sweep("carbon_price", values, config=None, solve_fn=_fake_solve)
        assert len(results) == len(values)

    def test_param_value_preserved(self):
        values = [1.0, 2.0, 3.0]
        results = parametric_sweep("carbon_price", values, config=None, solve_fn=_fake_solve)
        for r, v in zip(results, values):
            assert r["_param_value"] == v

    def test_param_name_preserved(self):
        results = parametric_sweep("carbon_price", [1.0, 2.0], config=None, solve_fn=_fake_solve)
        for r in results:
            assert r["_param_name"] == "carbon_price"

    def test_empty_values(self):
        results = parametric_sweep("x", [], config=None, solve_fn=_fake_solve)
        assert results == []

    def test_result_contains_solve_output(self):
        values = [3.0]
        results = parametric_sweep("x", values, config=None, solve_fn=_fake_solve)
        assert results[0]["total_cost"] == pytest.approx(9.0)
        assert results[0]["total_emission_tco2"] == pytest.approx(97.0)

    def test_solve_fn_receives_param(self):
        captured = []

        def capture_solve(v, cfg):
            captured.append(v)
            return {"total_cost": v}

        parametric_sweep("p", [10.0, 20.0], config=None, solve_fn=capture_solve)
        assert captured == [10.0, 20.0]
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_sensitivity.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement `sensitivity.py`**

```python
"""Parametric sensitivity sweep.

Pure orchestration function: iterates a solve_fn over parameter values,
collecting results.  Does not import optimization/ — the solve_fn is
injected by the caller (API route or script).

References
----------
- Sensitivity methodology: ``docs/derivations/algorithm/15-sensitivity.md`` (planned)
"""

from __future__ import annotations

from typing import Any, Callable


def parametric_sweep(
    param_name: str,
    values: list[float],
    config: Any = None,
    solve_fn: Callable[[float, Any], dict] | None = None,
) -> list[dict]:
    """Run a parameter sweep, collecting one result dict per parameter value.

    Parameters
    ----------
    param_name : str
        Name of the parameter being varied (e.g. ``"carbon_price"``).
    values : list[float]
        Parameter values to sweep over.
    config : Any, optional
        Configuration object passed to ``solve_fn``.
    solve_fn : Callable[[float, Any], dict]
        Function ``(param_value, config) -> result_dict``.  The caller
        injects this — typically an API route that wraps the full
        investment + operation pipeline.

    Returns
    -------
    list[dict]
        One result dict per parameter value.  Each dict is augmented with
        ``"_param_name"`` and ``"_param_value"`` keys for traceability.
    """
    results: list[dict] = []
    for v in values:
        if solve_fn is None:
            result: dict = {}
        else:
            result = dict(solve_fn(v, config))
        result["_param_name"] = param_name
        result["_param_value"] = v
        results.append(result)
    return results
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_sensitivity.py -v --cov=thermanexus.analysis.sensitivity --cov-report=term-missing
```

Expected: 6 passed, coverage ≥ 90%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/analysis/sensitivity.py tests/test_sensitivity.py thermanexus/analysis/__init__.py
git commit -m "feat(analysis): add parametric sweep (sensitivity.py)"
```

---

### Task 7: `explain.py` — Dual Values → Engineering-Language Interpreter

**Files:**
- Create: `thermanexus/analysis/explain.py`
- Create: `tests/test_explain.py`

- [ ] **Step 1: Write failing tests**

```python
"""Tests for thermanexus.analysis.explain — dual-to-engineering interpreter."""

from thermanexus.analysis.explain import explain_binding_constraints


def _make_result(duals=None):
    return {"dual_values": duals or {}}


class TestExplainBindingConstraints:
    def test_empty_duals(self):
        result = _make_result({})
        explanations = explain_binding_constraints(result, config=None)
        assert isinstance(explanations, list)
        assert len(explanations) == 0

    def test_none_duals(self):
        result = _make_result(None)
        explanations = explain_binding_constraints(result, config=None)
        assert isinstance(explanations, list)
        assert len(explanations) == 0

    def test_binding_with_positive_dual(self):
        result = _make_result({"capacity_limit[coal_chp,0]": 42.0})
        explanations = explain_binding_constraints(result, config=None)
        assert len(explanations) >= 1
        assert any("42" in e for e in explanations)

    def test_non_binding_zero_dual(self):
        result = _make_result({"capacity_limit[coal_chp,0]": 0.0})
        explanations = explain_binding_constraints(result, config=None)
        # Zero dual → not binding → should be absent
        assert len(explanations) == 0

    def test_multiple_binding(self):
        result = _make_result({
            "capacity_limit[coal_chp,0]": 42.0,
            "thermal_balance[zone_0,5]": 15.0,
            "ramp[gas_boiler,3]": 0.0,
        })
        explanations = explain_binding_constraints(result, config=None)
        assert len(explanations) == 2  # only non-zero duals

    def test_output_is_list_of_strings(self):
        result = _make_result({"capacity_limit[coal_chp,0]": 10.0})
        explanations = explain_binding_constraints(result, config=None)
        for e in explanations:
            assert isinstance(e, str)
            assert len(e) > 0

    def test_no_dual_values_key(self):
        result = {}
        explanations = explain_binding_constraints(result, config=None)
        assert explanations == []
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_explain.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement `explain.py`**

```python
"""Dual value interpreter — translate binding constraints into engineering prose.

Pure function: accepts a result dict with dual_values, returns a list of
human-readable explanations.  Zero Pyomo dependency.  Consumed by the LLM
co-pilot (provides context for optimisation diagnosis) and the API layer.

The constraint name parsing uses the convention from
``thermanexus/optimization/constraints/``: names follow the pattern
``constraint_name[index1,index2]``.  The interpreter splits on ``[`` to
extract the constraint family and indices, then maps them to
engineering-language templates.

References
----------
- Constraint naming convention: ``docs/design/interface-contracts.md`` §4
- Dual value interpretation: ``docs/derivations/algorithm/16-explain.md`` (planned)
"""

from __future__ import annotations

from typing import Any

# Map constraint families to human-readable descriptions.
# The {index} placeholder is filled from the parsed constraint index.
_CONSTRAINT_TEMPLATES: dict[str, str] = {
    "capacity_limit": "容量约束 {index} 已达上限——增加该技术容量的边际价值为 {dual:.1f} 元",
    "thermal_balance": "热平衡约束 {index} 为紧——该时刻供需紧张的边际成本为 {dual:.1f} 元",
    "storage_dynamics": "储热动态约束 {index} 为紧——储热容量边际价值 {dual:.1f} 元",
    "network": "管网输配约束 {index} 为紧——扩容边际价值 {dual:.1f} 元",
    "ramp": "爬坡约束 {index} 为紧——灵活性边际价值 {dual:.1f} 元",
    "comfort": "舒适度约束 {index} 为紧——放宽温度界限的边际价值 {dual:.1f} 元",
    "emission": "排放约束 {index} 为紧——碳排放边际减排成本 {dual:.1f} 元/tCO₂",
}


def explain_binding_constraints(result: dict, config: Any = None) -> list[str]:
    """Translate non-zero dual values into engineering-language explanations.

    Parameters
    ----------
    result : dict
        May contain ``"dual_values"``: ``dict[str, float]`` mapping
        constraint names to dual values.  Only constraints with |dual| > 0
        are considered binding.
    config : Any, optional
        Reserved for future use (e.g. customising templates per scenario).

    Returns
    -------
    list[str]
        One explanation string per binding constraint, ordered by
        descending |dual| magnitude.
    """
    duals: dict[str, float] = result.get("dual_values") or {}
    if not duals:
        return []

    binding = [(name, val) for name, val in duals.items() if abs(val) > 1e-9]
    if not binding:
        return []

    # Sort by absolute dual value, descending
    binding.sort(key=lambda kv: abs(kv[1]), reverse=True)

    explanations: list[str] = []
    for name, dual_val in binding:
        # Parse constraint family and index from "family[index]" format
        if "[" in name:
            family, rest = name.split("[", 1)
            index = rest.rstrip("]")
        else:
            family = name
            index = ""

        template = _CONSTRAINT_TEMPLATES.get(
            family,
            "约束 {index} 为紧——边际价值 {dual:.1f} 元",
        )
        explanation = template.format(index=index, dual=abs(dual_val))
        explanations.append(explanation)

    return explanations
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_explain.py -v --cov=thermanexus.analysis.explain --cov-report=term-missing
```

Expected: 7 passed, coverage ≥ 90%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/analysis/explain.py tests/test_explain.py thermanexus/analysis/__init__.py
git commit -m "feat(analysis): add dual-to-engineering interpreter (explain.py)"
```

---

### Task 8: `capture.py` — MAC Curve + Heat Recovery Decomposition + Carbon Break-Even

**Files:**
- Create: `thermanexus/analysis/capture.py`
- Create: `tests/test_capture.py`

- [ ] **Step 1: Write failing tests**

```python
"""Tests for thermanexus.analysis.capture — carbon capture economics."""

import pytest

from thermanexus.analysis.capture import (
    MACCurve,
    carbon_break_even,
    heat_recovery_contribution,
    marginal_abatement_cost,
)


def _make_pareto_results():
    """Synthetic Pareto front: emission decreases, cost increases."""
    return [
        {"total_cost": 800_000, "total_emission_tco2": 10_000},
        {"total_cost": 820_000, "total_emission_tco2": 9_000},
        {"total_cost": 860_000, "total_emission_tco2": 8_000},
        {"total_cost": 920_000, "total_emission_tco2": 7_000},
        {"total_cost": 1_000_000, "total_emission_tco2": 6_000},
    ]


class TestMarginalAbatementCost:
    def test_mac_curve_length(self):
        mac = marginal_abatement_cost(_make_pareto_results())
        n = len(_make_pareto_results())
        assert len(mac.emission) == n - 1
        assert len(mac.mac) == n - 1

    def test_mac_positive(self):
        mac = marginal_abatement_cost(_make_pareto_results())
        for v in mac.mac:
            assert v > 0  # cost increases as emission decreases

    def test_mac_monotonic_increasing(self):
        """MAC should increase as we abate more (diminishing returns)."""
        mac = marginal_abatement_cost(_make_pareto_results())
        for i in range(len(mac.mac) - 1):
            assert mac.mac[i] <= mac.mac[i + 1] + 1e-9  # allow float noise

    def test_too_few_points(self):
        mac = marginal_abatement_cost([{"total_cost": 100, "total_emission_tco2": 50}])
        assert mac.emission == []
        assert mac.mac == []

    def test_dataclass_type(self):
        mac = marginal_abatement_cost(_make_pareto_results())
        assert isinstance(mac, MACCurve)


class TestCarbonBreakEven:
    def test_positive(self):
        capture_results = {"capex_annual": 200_000, "opex_annual": 50_000, "co2_captured_tpy": 5_000}
        economic_params = {"discount_rate": 0.05, "lifetime_years": 20}
        result = carbon_break_even(capture_results, economic_params)
        assert result > 0

    def test_zero_capture(self):
        capture_results = {"capex_annual": 200_000, "opex_annual": 50_000, "co2_captured_tpy": 0}
        economic_params = {"discount_rate": 0.05, "lifetime_years": 20}
        result = carbon_break_even(capture_results, economic_params)
        assert result == float("inf")


class TestHeatRecoveryContribution:
    def test_decomposition(self):
        with_cc = {"heat_output_mwh": 10_000, "heat_from_capture_mwh": 800}
        without_cc = {"heat_output_mwh": 9_500, "heat_from_capture_mwh": 0}
        result = heat_recovery_contribution(with_cc, without_cc)
        assert isinstance(result, dict)
        assert "net_heat_gain_mwh" in result
        assert result["net_heat_gain_mwh"] == pytest.approx(500.0)
        assert result["capture_heat_mwh"] == pytest.approx(800.0)
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_capture.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement `capture.py`**

```python
"""Carbon capture and storage (CCS) economic analysis.

Pure functions: accept result dicts, return dataclasses or floats.
Zero Pyomo dependency.  Consumed by API layer.

References
----------
- MAC curve methodology: ``docs/derivations/algorithm/17-mac-curve.md`` (planned)
- CCS heat integration: ``docs/derivations/physics/H1-carbon-capture.md`` (planned)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class MACCurve:
    """Marginal abatement cost curve.

    Attributes
    ----------
    emission : list[float]
        Emission levels [tCO₂], descending (from least to most abatement).
    mac : list[float]
        Marginal abatement cost at each emission level [CNY/tCO₂].
        Monotonically non-decreasing (diminishing returns to abatement).
    """

    emission: list[float]
    mac: list[float]


def marginal_abatement_cost(pareto_results: list[dict]) -> MACCurve:
    """Compute MAC curve from a Pareto front (cost vs emission).

    The Pareto front must be sorted by emission descending (cost ascending).
    MACᵢ = (costᵢ₊₁ − costᵢ) / (emissionᵢ − emissionᵢ₊₁) for each
    adjacent pair.

    Parameters
    ----------
    pareto_results : list[dict]
        Each dict must contain ``"total_cost"`` (float, CNY) and
        ``"total_emission_tco2"`` (float, tCO₂).  Sorted by emission
        descending.

    Returns
    -------
    MACCurve
    """
    n = len(pareto_results)
    if n < 2:
        return MACCurve(emission=[], mac=[])

    emission_vals: list[float] = []
    mac_vals: list[float] = []

    for i in range(n - 1):
        delta_e = pareto_results[i]["total_emission_tco2"] - pareto_results[i + 1]["total_emission_tco2"]
        delta_c = pareto_results[i + 1]["total_cost"] - pareto_results[i]["total_cost"]
        if delta_e <= 0:
            continue  # skip degenerate or flat segments
        mac_vals.append(delta_c / delta_e)
        emission_vals.append(pareto_results[i + 1]["total_emission_tco2"])

    return MACCurve(emission=emission_vals, mac=mac_vals)


def heat_recovery_contribution(
    results_with: dict, results_without: dict
) -> dict[str, float]:
    """Decompose the heat recovery contribution of carbon capture.

    Compares two scenarios — with and without CCS heat recovery — to
    quantify the net heat gain and the capture-originated heat fraction.

    Parameters
    ----------
    results_with : dict
        Must contain ``"heat_output_mwh"`` and ``"heat_from_capture_mwh"``.
    results_without : dict
        Must contain ``"heat_output_mwh"`` and ``"heat_from_capture_mwh"``.

    Returns
    -------
    dict[str, float]
        Keys: ``"net_heat_gain_mwh"``, ``"capture_heat_mwh"``,
        ``"base_heat_mwh"``.
    """
    heat_with = float(results_with["heat_output_mwh"])
    heat_without = float(results_without["heat_output_mwh"])
    capture_heat = float(results_with.get("heat_from_capture_mwh", 0.0))

    return {
        "net_heat_gain_mwh": heat_with - heat_without,
        "capture_heat_mwh": capture_heat,
        "base_heat_mwh": heat_without,
    }


def carbon_break_even(capture_results: dict, economic_params: dict) -> float:
    """Compute the CO₂ price at which CCS breaks even (NPV = 0).

    Simplification: annualised cost / annual CO₂ captured.

    Parameters
    ----------
    capture_results : dict
        Must contain ``"capex_annual"``, ``"opex_annual"`` (CNY),
        ``"co2_captured_tpy"`` (tCO₂/year).
    economic_params : dict
        Must contain ``"discount_rate"`` and ``"lifetime_years"``
        (reserved for future NPV expansion).

    Returns
    -------
    float
        Break-even carbon price [CNY/tCO₂].  ``float("inf")`` if zero
        capture.
    """
    annual_cost = float(capture_results["capex_annual"]) + float(capture_results["opex_annual"])
    captured = float(capture_results["co2_captured_tpy"])
    if captured <= 0:
        return float("inf")
    return annual_cost / captured
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_capture.py -v --cov=thermanexus.analysis.capture --cov-report=term-missing
```

Expected: 8 passed, coverage ≥ 90%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/analysis/capture.py tests/test_capture.py thermanexus/analysis/__init__.py
git commit -m "feat(analysis): add MAC curve, heat recovery, carbon break-even (capture.py)"
```

---

### Task 9: `exergy_storage.py` — TCES Grade-Time Matrix + Charging Penalty

**Files:**
- Create: `thermanexus/analysis/exergy_storage.py`
- Create: `tests/test_exergy_storage.py`

- [ ] **Step 1: Write failing tests**

```python
"""Tests for thermanexus.analysis.exergy_storage — TCES grade-time analysis."""

import numpy as np
import pytest

from thermanexus.analysis.exergy_storage import (
    GradeTimeMatrix,
    grade_time_map,
    high_grade_utilization,
    tces_charging_penalty,
)


def _make_dispatch():
    """24h dispatch with TCES and PTES storage."""
    return {
        "coal_chp": [100.0] * 24,
        "air_source_hp": [50.0] * 24,
        "solar_thermal": [0.0] * 8 + [30.0] * 8 + [0.0] * 8,
    }


def _make_dispatch_tces():
    return {
        "tces_charge_mw": [0.0] * 8 + [20.0] * 8 + [0.0] * 8,
        "tces_discharge_mw": [10.0] * 8 + [0.0] * 8 + [15.0] * 8,
    }


def _make_dispatch_ptes():
    return {
        "ptes_charge_mw": [0.0] * 12 + [15.0] * 6 + [0.0] * 6,
        "ptes_discharge_mw": [20.0] * 6 + [0.0] * 12 + [10.0] * 6,
    }


class TestGradeTimeMap:
    def test_returns_grade_time_matrix(self):
        dispatch = {
            "high_grade_output": [50.0] * 24,
            "medium_grade_output": [30.0] * 24,
            "low_grade_output": [20.0] * 24,
        }
        result = grade_time_map(dispatch)
        assert isinstance(result, GradeTimeMatrix)
        assert result.high_band.shape == (24,)
        assert result.medium_band.shape == (24,)
        assert result.low_band.shape == (24,)
        assert result.tces_charge.shape == (24,)

    def test_bands_sum_to_total(self):
        dispatch = {
            "high_grade_output": [50.0] * 24,
            "medium_grade_output": [30.0] * 24,
            "low_grade_output": [20.0] * 24,
        }
        result = grade_time_map(dispatch)
        total = result.high_band + result.medium_band + result.low_band
        np.testing.assert_allclose(total, np.full(24, 100.0))

    def test_all_bands_same_length(self):
        dispatch = {
            "high_grade_output": [10.0] * 12,
            "medium_grade_output": [5.0] * 12,
            "low_grade_output": [2.0] * 12,
        }
        result = grade_time_map(dispatch)
        n = len(dispatch["high_grade_output"])
        assert len(result.high_band) == n
        assert len(result.medium_band) == n
        assert len(result.low_band) == n


class TestTcesChargingPenalty:
    def test_returns_dict(self):
        result = tces_charging_penalty(_make_dispatch_tces(), _make_dispatch_ptes())
        assert isinstance(result, dict)
        assert "tces_charging_loss_mwh" in result
        assert "ptes_charging_loss_mwh" in result

    def test_penalty_nonnegative(self):
        result = tces_charging_penalty(_make_dispatch_tces(), _make_dispatch_ptes())
        assert result["tces_charging_loss_mwh"] >= 0
        assert result["ptes_charging_loss_mwh"] >= 0


class TestHighGradeUtilization:
    def test_utilization_in_range(self):
        dispatch = {"coal_chp": [100.0] * 24, "gas_boiler": [50.0] * 24}
        result = high_grade_utilization(dispatch, high_grade_ids=["coal_chp", "gas_boiler"])
        assert 0.0 <= result <= 1.0

    def test_no_high_grade(self):
        dispatch = {"solar_thermal": [10.0] * 24}
        result = high_grade_utilization(dispatch, high_grade_ids=["coal_chp"])
        assert result == 0.0
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_exergy_storage.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement `exergy_storage.py`**

```python
"""Thermochemical energy storage (TCES) grade-time analysis.

Pure functions: accept dispatch dicts, return dataclasses or floats.
Zero Pyomo dependency.  Consumed by API layer for storage diagnostics.

References
----------
- TCES grade-time model: ``docs/derivations/physics/G2-tces-grade-time.md`` (planned)
- Storage technology hierarchy: ``docs/design/key-assumptions.md`` § storage
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass
class GradeTimeMatrix:
    """Grade-time decomposition of thermal output.

    Each band is a 1-D array of length |T| representing the hourly
    thermal output at that temperature grade [MW].

    Attributes
    ----------
    high_band : np.ndarray
        Output from high-grade sources (≥90 °C), shape (T,).
    medium_band : np.ndarray
        Output from medium-grade sources (60–90 °C), shape (T,).
    low_band : np.ndarray
        Output from low-grade sources (≤60 °C), shape (T,).
    tces_charge : np.ndarray
        TCES charging power, shape (T,) — extracted from dispatch if
        present, otherwise zeros.
    """

    high_band: np.ndarray
    medium_band: np.ndarray
    low_band: np.ndarray
    tces_charge: np.ndarray


def grade_time_map(dispatch: dict) -> GradeTimeMatrix:
    """Construct the grade-time matrix from dispatch data.

    Parameters
    ----------
    dispatch : dict
        Must contain ``"high_grade_output"``, ``"medium_grade_output"``,
        ``"low_grade_output"`` (each ``list[float]``, MW).  May contain
        ``"tces_charge_mw"`` (``list[float]``) — defaults to zeros.

    Returns
    -------
    GradeTimeMatrix
    """
    high = np.asarray(dispatch.get("high_grade_output", []), dtype=float)
    medium = np.asarray(dispatch.get("medium_grade_output", []), dtype=float)
    low = np.asarray(dispatch.get("low_grade_output", []), dtype=float)
    tces = np.asarray(dispatch.get("tces_charge_mw", [0.0] * len(high)), dtype=float)
    return GradeTimeMatrix(
        high_band=high,
        medium_band=medium,
        low_band=low,
        tces_charge=tces,
    )


def tces_charging_penalty(
    dispatch_tces: dict, dispatch_ptes: dict
) -> dict[str, float]:
    """Compare TCES and PTES charging losses over the period.

    Charging loss = total charge energy − total discharge energy.
    This is a simplified estimate; RTE-based loss accounting is more
    precise but requires storage model parameters.

    Parameters
    ----------
    dispatch_tces : dict
        Must contain ``"tces_charge_mw"`` and ``"tces_discharge_mw"``
        (``list[float]``, MW).
    dispatch_ptes : dict
        Must contain ``"ptes_charge_mw"`` and ``"ptes_discharge_mw"``
        (``list[float]``, MW).

    Returns
    -------
    dict[str, float]
        Keys: ``"tces_charging_loss_mwh"``, ``"ptes_charging_loss_mwh"``,
        ``"tces_rte_estimate"``, ``"ptes_rte_estimate"``.
    """
    tces_charge = float(sum(dispatch_tces.get("tces_charge_mw", [])))
    tces_discharge = float(sum(dispatch_tces.get("tces_discharge_mw", [])))
    ptes_charge = float(sum(dispatch_ptes.get("ptes_charge_mw", [])))
    ptes_discharge = float(sum(dispatch_ptes.get("ptes_discharge_mw", [])))

    tces_loss = max(0.0, tces_charge - tces_discharge)
    ptes_loss = max(0.0, ptes_charge - ptes_discharge)

    return {
        "tces_charging_loss_mwh": tces_loss,
        "ptes_charging_loss_mwh": ptes_loss,
        "tces_rte_estimate": tces_discharge / tces_charge if tces_charge > 0 else 0.0,
        "ptes_rte_estimate": ptes_discharge / ptes_charge if ptes_charge > 0 else 0.0,
    }


def high_grade_utilization(
    dispatch: dict, high_grade_ids: list[str] | None = None
) -> float:
    """Fraction of total heat output from high-grade sources.

    Parameters
    ----------
    dispatch : dict[str, list[float]]
        Per-source hourly output [MW].
    high_grade_ids : list[str] or None
        Source IDs classified as high-grade (≥90 °C).  If ``None`` or
        empty, returns 0.0.

    Returns
    -------
    float
        High-grade utilisation fraction in [0, 1].
    """
    high_grade_ids = high_grade_ids or []
    total_all = sum(sum(v) for v in dispatch.values())
    if total_all <= 0:
        return 0.0
    total_high = sum(sum(dispatch[sid]) for sid in high_grade_ids if sid in dispatch)
    return total_high / total_all
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_exergy_storage.py -v --cov=thermanexus.analysis.exergy_storage --cov-report=term-missing
```

Expected: 7 passed, coverage ≥ 90%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/analysis/exergy_storage.py tests/test_exergy_storage.py thermanexus/analysis/__init__.py
git commit -m "feat(analysis): add TCES grade-time matrix, charging penalty, high-grade utilization (exergy_storage.py)"
```

---

### Task 10: `coupling_diagnostics.py` — Coupling Strength Coefficient

**Files:**
- Create: `thermanexus/analysis/coupling_diagnostics.py`
- Create: `tests/test_coupling_diagnostics.py`

- [ ] **Step 1: Write failing tests**

```python
"""Tests for thermanexus.analysis.coupling_diagnostics — coupling strength."""

import numpy as np
import pytest

from thermanexus.analysis.coupling_diagnostics import coupling_strength


class TestCouplingStrength:
    def test_positive_correlation(self):
        """When grade shadow price and electricity price move together."""
        lambda_grade = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
        electricity_price = np.array([10.0, 20.0, 30.0, 40.0, 50.0])
        report = coupling_strength(lambda_grade, electricity_price)
        assert report["pearson_r"] == pytest.approx(1.0, abs=0.01)

    def test_negative_correlation(self):
        lambda_grade = np.array([5.0, 4.0, 3.0, 2.0, 1.0])
        electricity_price = np.array([10.0, 20.0, 30.0, 40.0, 50.0])
        report = coupling_strength(lambda_grade, electricity_price)
        assert report["pearson_r"] == pytest.approx(-1.0, abs=0.01)

    def test_no_correlation(self):
        np.random.seed(42)
        x = np.random.randn(100)
        y = np.random.randn(100)
        report = coupling_strength(x, y)
        assert -0.3 < report["pearson_r"] < 0.3

    def test_coefficient_in_range(self):
        lambda_grade = np.array([1.0, 2.0, 1.5, 3.0, 2.5])
        electricity_price = np.array([0.5, 0.6, 0.4, 0.8, 0.7])
        report = coupling_strength(lambda_grade, electricity_price)
        assert -1.0 <= report["pearson_r"] <= 1.0
        assert -1.0 <= report["spearman_r"] <= 1.0

    def test_constant_input(self):
        x = np.array([1.0] * 10)
        y = np.array([2.0] * 10)
        report = coupling_strength(x, y)
        # Constant arrays produce NaN correlation → reported as 0.0
        assert report["pearson_r"] == 0.0

    def test_returns_dict_with_expected_keys(self):
        x = np.array([1.0, 2.0, 3.0])
        y = np.array([2.0, 4.0, 6.0])
        report = coupling_strength(x, y)
        assert "pearson_r" in report
        assert "spearman_r" in report
        assert "p_value" in report

    def test_length_mismatch_raises(self):
        x = np.array([1.0, 2.0, 3.0])
        y = np.array([1.0, 2.0])
        with pytest.raises(ValueError, match="same length"):
            coupling_strength(x, y)

    def test_too_few_points(self):
        x = np.array([1.0])
        y = np.array([2.0])
        report = coupling_strength(x, y)
        assert report["pearson_r"] == 0.0
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_coupling_diagnostics.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement `coupling_diagnostics.py`**

```python
"""Coupling strength diagnostics — grade shadow price vs electricity price.

Pure function: accepts numpy arrays, returns a dict.  Zero Pyomo dependency.
Consumed by API layer for multi-energy coupling analysis.

The coupling strength coefficient quantifies the statistical association
between the thermal-grade shadow price (dual of the thermal balance
constraint) and the time-of-use electricity price.  A strong positive
coupling indicates that thermal and electrical systems are tightly linked —
heat pump dispatch responds to electricity price signals.

References
----------
- Dual-price coupling: ``docs/derivations/algorithm/18-coupling.md`` (planned)
- Wirtz 2023 (NodeResponse dual-price decomposition)
"""

from __future__ import annotations

import numpy as np
from scipy import stats


def coupling_strength(
    lambda_grade: np.ndarray, electricity_price: np.ndarray
) -> dict[str, float]:
    """Compute coupling strength between grade shadow price and electricity price.

    Uses both Pearson (linear) and Spearman (monotonic) correlation.
    P-value from the Pearson test.

    Parameters
    ----------
    lambda_grade : np.ndarray
        Grade shadow price time series, shape (T,).  The dual value of
        the thermal balance constraint per timestep.
    electricity_price : np.ndarray
        TOU electricity price time series, shape (T,), [CNY/MWh].

    Returns
    -------
    dict[str, float]
        ``"pearson_r"`` — Pearson correlation coefficient in [−1, 1].
        ``"spearman_r"`` — Spearman rank correlation in [−1, 1].
        ``"p_value"`` — two-tailed p-value for Pearson r.

    Raises
    ------
    ValueError
        If the input arrays have different lengths.
    """
    x = np.asarray(lambda_grade, dtype=float).ravel()
    y = np.asarray(electricity_price, dtype=float).ravel()

    if len(x) != len(y):
        raise ValueError(
            f"Arrays must have the same length; got {len(x)} and {len(y)}"
        )

    if len(x) < 3:
        return {"pearson_r": 0.0, "spearman_r": 0.0, "p_value": 1.0}

    # Handle constant arrays (zero variance → correlation undefined)
    if np.std(x) < 1e-15 or np.std(y) < 1e-15:
        return {"pearson_r": 0.0, "spearman_r": 0.0, "p_value": 1.0}

    pearson_r, p_value = stats.pearsonr(x, y)
    spearman_r, _ = stats.spearmanr(x, y)

    return {
        "pearson_r": float(pearson_r),
        "spearman_r": float(spearman_r),
        "p_value": float(p_value),
    }
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_coupling_diagnostics.py -v --cov=thermanexus.analysis.coupling_diagnostics --cov-report=term-missing
```

Expected: 8 passed, coverage ≥ 90%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/analysis/coupling_diagnostics.py tests/test_coupling_diagnostics.py thermanexus/analysis/__init__.py
git commit -m "feat(analysis): add coupling strength coefficient (coupling_diagnostics.py)"
```

---

### Task 11: Finalize `__init__.py` with All Exports

**Files:**
- Modify: `thermanexus/analysis/__init__.py`

- [ ] **Step 1: Update `__init__.py` to export all implemented modules**

```python
"""Post-processing analysis — pure functions, zero Pyomo dependency.

All functions accept dict (isomorphic with SolveResult) + Config → float | dict | dataclass.
Consumed by api/ routes, frontend charts, and LLM co-pilot.

Implemented (10 modules, ~61 tests):
    decision.py              — Pareto front knee-point detection
    economics.py             — LCOH, cost breakdown
    emissions.py             — total emissions, emission intensity
    metrics.py               — capacity factor, renewable penetration, storage utilization
    comfort_quality.py       — comfort satisfaction, temperature volatility, overshoot
    exergy.py                — exergy efficiency by grade/tech/period
    sensitivity.py           — parametric sweep
    explain.py               — dual → engineering-language interpreter
    capture.py              — MAC curve, heat recovery decomposition, carbon break-even
    exergy_storage.py       — TCES grade-time matrix, charging penalty, high-grade utilisation
    coupling_diagnostics.py — coupling strength coefficient

References
----------
- Interface contracts: ``docs/design/interface-contracts.md`` §6
- Design spec: ``docs/superpowers/specs/2026-06-19-analysis-design.md``
"""

from thermanexus.analysis.capture import MACCurve, carbon_break_even, heat_recovery_contribution, marginal_abatement_cost
from thermanexus.analysis.comfort_quality import comfort_satisfaction_hours, overshoot_frequency, temperature_volatility
from thermanexus.analysis.coupling_diagnostics import coupling_strength
from thermanexus.analysis.decision import knee_point
from thermanexus.analysis.economics import CostBreakdown, cost_breakdown, levelized_cost_of_heat
from thermanexus.analysis.emissions import emission_intensity, total_emissions
from thermanexus.analysis.exergy import exergy_efficiency_by_grade, exergy_efficiency_by_period, exergy_efficiency_by_tech
from thermanexus.analysis.exergy_storage import GradeTimeMatrix, grade_time_map, high_grade_utilization, tces_charging_penalty
from thermanexus.analysis.explain import explain_binding_constraints
from thermanexus.analysis.metrics import capacity_factor, renewable_penetration, storage_utilization
from thermanexus.analysis.sensitivity import parametric_sweep

__all__ = [
    # decision
    "knee_point",
    # economics
    "CostBreakdown",
    "cost_breakdown",
    "levelized_cost_of_heat",
    # emissions
    "total_emissions",
    "emission_intensity",
    # metrics
    "capacity_factor",
    "renewable_penetration",
    "storage_utilization",
    # comfort_quality
    "comfort_satisfaction_hours",
    "temperature_volatility",
    "overshoot_frequency",
    # exergy
    "exergy_efficiency_by_grade",
    "exergy_efficiency_by_tech",
    "exergy_efficiency_by_period",
    # sensitivity
    "parametric_sweep",
    # explain
    "explain_binding_constraints",
    # capture
    "MACCurve",
    "marginal_abatement_cost",
    "heat_recovery_contribution",
    "carbon_break_even",
    # exergy_storage
    "GradeTimeMatrix",
    "grade_time_map",
    "tces_charging_penalty",
    "high_grade_utilization",
    # coupling_diagnostics
    "coupling_strength",
]
```

- [ ] **Step 2: Verify all imports resolve**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run python -c "from thermanexus.analysis import knee_point, CostBreakdown, cost_breakdown, levelized_cost_of_heat, total_emissions, emission_intensity, capacity_factor, renewable_penetration, storage_utilization, comfort_satisfaction_hours, temperature_volatility, overshoot_frequency, exergy_efficiency_by_grade, exergy_efficiency_by_tech, exergy_efficiency_by_period, parametric_sweep, explain_binding_constraints, MACCurve, marginal_abatement_cost, heat_recovery_contribution, carbon_break_even, GradeTimeMatrix, grade_time_map, tces_charging_penalty, high_grade_utilization, coupling_strength; print('All imports OK')"
```

Expected: `All imports OK`

- [ ] **Step 3: Run full test suite for analysis/**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_economics.py tests/test_emissions.py tests/test_metrics.py tests/test_comfort_quality.py tests/test_exergy.py tests/test_sensitivity.py tests/test_explain.py tests/test_capture.py tests/test_exergy_storage.py tests/test_coupling_diagnostics.py tests/test_decision.py -v --cov=thermanexus.analysis --cov-report=term-missing
```

Expected: All tests pass, coverage ≥ 90%

- [ ] **Step 4: Commit**

```bash
git add thermanexus/analysis/__init__.py
git commit -m "feat(analysis): finalize __init__.py with all 10 module exports"
```

---

## Dependency Note

`coupling_diagnostics.py` imports `scipy.stats` for `pearsonr` and `spearmanr`. Ensure `scipy` is in `pyproject.toml` dependencies. If not yet present:

```bash
uv add scipy
```

If adding scipy is undesirable, a NumPy-only implementation of Pearson correlation can replace it — ask before making the substitution.

---

## Self-Review Checklist

**1. Spec coverage:** Each section of the design spec maps to a task:
- §2 economics → Task 1
- §2 emissions → Task 2
- §2 metrics → Task 3
- §2 comfort_quality → Task 4
- §2 exergy → Task 5
- §2 sensitivity → Task 6
- §2 explain → Task 7
- §2 capture → Task 8
- §2 exergy_storage → Task 9
- §2 coupling_diagnostics → Task 10

**2. Placeholder scan:** No TODO, TBD, or "implement later" patterns. All code and tests are complete.

**3. Type consistency:**
- `CostBreakdown` fields match between implementation and `__init__.py`
- `GradeTimeMatrix` fields match between implementation and `__init__.py`  
- `MACCurve` fields match between implementation and `__init__.py`
- All function signatures in `__init__.py` docs match implementations
- Dict keys are consistent across modules (`"total_cost"`, `"total_heat_delivered_mwh"`, `"total_emission_tco2"`, etc.)

**4. Edge cases covered:**
- Zero heat delivered → ValueError (economics, emissions)
- Zero capacity → CF = 0 (metrics)
- Zero total output → penetration = 0 (metrics)
- Empty/constant arrays → safe defaults (coupling_diagnostics)
- Too few Pareto points → empty MAC (capture)
- Missing optional keys → safe defaults (all modules)
- None dual_values → empty list (explain)
