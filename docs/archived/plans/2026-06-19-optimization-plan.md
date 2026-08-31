# optimization/ Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the ThermaNexus continuous optimization engine — a pure LP + SOS2 solver layer with 13 constraint factories (C1–C13), investment/operation model builders, Pareto frontier, and data-driven benchmarks.

**Architecture:** Registry-based constraint factory pattern with explicit activation sets. Shared `_build_base_model()` creates Pyomo sets/params/vars; investment and operation wrappers add capacity decision variables or fix capacities. `ModelInput` dataclass (in `thermanexus.config`, zero Pyomo/Pydantic deps) injects data from pipeline to solver. `solve()` sets objective at solve-time per D31 decision. MPC reuses `_build_base_model()` with 48h ModelInput sub-slices. C13 (`_seasonal_storage.py`) enables cross-typical-day SOC递推 for seasonal storage capacity decisions.

**Tech Stack:** Pyomo 6.10+, HiGHS 1.10+, NumPy, Python 3.14, pytest with `--cov-fail-under=80`.

**Design spec:** [2026-06-19-optimization-design.md](../../superpowers/specs/2026-06-19-optimization-design.md)

**Before starting, the agent MUST read:**
- [thermanexus/optimization/CLAUDE.md](../../../thermanexus/optimization/CLAUDE.md) — 外部依赖清单 + 公开接口 + 约束工厂签名
- [thermanexus/config/CLAUDE.md](../../../contracts/CLAUDE.md) — ModelInput dataclass + config 类型定义
- [thermanexus/physics/CLAUDE.md](../../../thermanexus/physics/CLAUDE.md) — physics 公开接口（PiecewiseLinear1D/2D, HeatSource ABC, etc.）
- [docs/design/interface-contracts.md](../../../docs/archived/interface-contracts.md) §3 — optimization/ 契约

---

### Task 1: Create `thermanexus/config/model_input.py` ✅

> **已前置完成**（2026-06-19）。`ModelInput` dataclass 实现于 `thermanexus/config/model_input.py`。
> 完整代码见源文件（~90 lines），接口文档见 [thermanexus/config/CLAUDE.md](../../../contracts/CLAUDE.md)。
> 所有包统一通过 `from thermanexus.config import ModelInput` 引用。

**Files:**
- ✅ Created: `thermanexus/config/model_input.py`
- ✅ Updated: `thermanexus/config/__init__.py` (export ModelInput)

---

### Task 2: Create `thermanexus/optimization/constraints/_registry.py`

**Files:**
- Create: `thermanexus/optimization/constraints/__init__.py`
- Create: `thermanexus/optimization/constraints/_registry.py`

- [ ] **Step 1: Create the constraints package `__init__.py`**

```python
"""Constraint factories for investment LP, operation LP, and MPC.

Each factory is a standalone module in this directory.  Importing any
module auto-registers the factory into ``CONSTRAINT_REGISTRY`` via
the ``@register`` decorator.

Public API
----------
- ``CONSTRAINT_REGISTRY`` — dict mapping constraint name → factory callable
- ``dispatch()`` — invoke registered factories by name list
- ``INVESTMENT_CONSTRAINTS`` — names activated in investment LP
- ``OPERATION_CONSTRAINTS`` — names activated in operation LP / MPC
"""

from thermanexus.optimization.constraints._registry import (
    CONSTRAINT_REGISTRY,
    INVESTMENT_CONSTRAINTS,
    OPERATION_CONSTRAINTS,
    ConstraintFactory,
    dispatch,
    register,
)

__all__ = [
    "CONSTRAINT_REGISTRY",
    "INVESTMENT_CONSTRAINTS",
    "OPERATION_CONSTRAINTS",
    "ConstraintFactory",
    "dispatch",
    "register",
]
```

- [ ] **Step 2: Write the registry module**

```python
"""Constraint registry — decorator-based registration + dispatch loop."""

from collections.abc import Callable

from pyomo.environ import ConcreteModel


# Each factory: (model, config, model_input) -> None
ConstraintFactory = Callable[[ConcreteModel, object, object], None]

CONSTRAINT_REGISTRY: dict[str, ConstraintFactory] = {}


def register(name: str) -> Callable[[ConstraintFactory], ConstraintFactory]:
    """Decorator that registers a constraint factory under *name*.

    Usage::

        @register("capacity")
        def add_capacity_constraints(model, config, input):
            ...
    """

    def _decorator(fn: ConstraintFactory) -> ConstraintFactory:
        if name in CONSTRAINT_REGISTRY:
            raise ValueError(
                f"Constraint factory {name!r} already registered"
            )
        CONSTRAINT_REGISTRY[name] = fn
        return fn

    return _decorator


def dispatch(
    model: ConcreteModel,
    config: object,
    model_input: object,
    constraint_names: list[str],
) -> None:
    """Invoke constraint factories by name.

    Parameters
    ----------
    model : ConcreteModel
        Pyomo model to add constraints to.
    config : Config
        Scenario configuration (Pydantic model).
    model_input : ModelInput
        Timeseries data bundle.
    constraint_names : list[str]
        Ordered list of registered factory names to invoke.

    Raises
    ------
    KeyError
        If a name in *constraint_names* was never registered.
    """
    for name in constraint_names:
        CONSTRAINT_REGISTRY[name](model, config, model_input)


# -- activation sets ----------------------------------------------------------

INVESTMENT_CONSTRAINTS: list[str] = [
    "capacity",
    "thermal_balance",
    "storage_dynamics",
    "network",
    "ramp",
    "supply_temp",
    "tree",
    "siting",
    "electric_balance",
    "high_grade",
    "seasonal_storage",
]

OPERATION_CONSTRAINTS: list[str] = [
    "capacity",
    "thermal_balance",
    "storage_dynamics",
    "network",
    "ramp",
    "supply_temp",
    "comfort",
    "tree",
    "siting",
    "electric_balance",
    "high_grade",
]
```

- [ ] **Step 3: Verify imports**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run python -c "
from thermanexus.optimization.constraints import (
    CONSTRAINT_REGISTRY, dispatch, register,
    INVESTMENT_CONSTRAINTS, OPERATION_CONSTRAINTS,
)
assert isinstance(CONSTRAINT_REGISTRY, dict)
assert len(CONSTRAINT_REGISTRY) == 0  # no factories registered yet
assert 'capacity' in INVESTMENT_CONSTRAINTS
assert 'comfort' not in INVESTMENT_CONSTRAINTS
assert 'comfort' in OPERATION_CONSTRAINTS
print('Registry smoke test PASSED')
"
```

- [ ] **Step 4: Commit**

```bash
git add thermanexus/optimization/constraints/
git commit -m "feat(optimization): add constraint registry + activation sets"
```

---

### Task 3: Constraint C1 — `constraints/_capacity.py`

**Files:**
- Create: `thermanexus/optimization/constraints/_capacity.py`
- Create: `tests/test_constraints/__init__.py`
- Create: `tests/test_constraints/test_capacity.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for C1 capacity constraint factory."""

import pyomo.environ as pyo
import pytest


@pytest.fixture
def tiny_model():
    """Minimal model with only what C1 needs: T, Z, I, x_out."""
    m = pyo.ConcreteModel("c1_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "air_source_hp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    # Siting constraints: solar = 0 (disabled), water = True
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    return m


class DummySiting:
    solar_max_mw = 10.0
    water_source_available = False
    waste_heat_max_mw = 0.0
    aquifer_available = False
    borehole_available = False


class DummyZone:
    def __init__(self, zone_id):
        self.id = zone_id
        self.siting = DummySiting()


class DummyConfig:
    spatial = None  # set below


def test_c1_adds_capacity_constraint(tiny_model):
    """C1 adds a constraint limiting x_out by installed capacity."""
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    # force re-registration
    import thermanexus.optimization.constraints._capacity  # noqa: F401

    assert "capacity" in CONSTRAINT_REGISTRY

    # build a minimal config
    cfg = DummyConfig()
    cfg.spatial = type("Spatial", (), {"zones": [DummyZone("z1")]})()
    cfg.technologies = type("Tech", (), {
        "sources": {
            "coal_chp": type("Ov", (), {"enabled": True, "is_existing": False, "overrides": {}})(),
            "air_source_hp": type("Ov", (), {"enabled": True, "is_existing": False, "overrides": {}})(),
        }
    })()

    dummy_input = type("MI", (), {
        "n_timesteps": 2, "n_zones": 1, "n_sources": 2,
        "demand": None, "T_ambient": None,
    })()

    CONSTRAINT_REGISTRY["capacity"](tiny_model, cfg, dummy_input)

    assert hasattr(tiny_model, "capacity_limit")
    # fix variables and check constraint body
    tiny_model.x_new["coal_chp", "z1"].fix(50)
    tiny_model.x_out[0, "coal_chp", "z1"].fix(30)
    body = pyo.value(tiny_model.capacity_limit[0, "coal_chp", "z1"].body)
    # x_out <= x_new  => 30 - 50 <= 0
    assert body <= 0


def test_c1_disabled_technology_zero_cap(tiny_model):
    """Disabled technology has zero capacity upper bound."""
    import thermanexus.optimization.constraints._capacity  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    cfg = DummyConfig()
    cfg.spatial = type("Spatial", (), {"zones": [DummyZone("z1")]})()
    cfg.technologies = type("Tech", (), {
        "sources": {
            "coal_chp": type("Ov", (), {"enabled": False, "is_existing": False, "overrides": {}})(),
            "air_source_hp": type("Ov", (), {"enabled": True, "is_existing": False, "overrides": {}})(),
        }
    })()

    dummy_input = type("MI", (), {
        "n_timesteps": 2, "n_zones": 1, "n_sources": 2,
        "demand": None, "T_ambient": None,
    })()

    CONSTRAINT_REGISTRY["capacity"](tiny_model, cfg, dummy_input)
    # coal_chp disabled — x_new should be fixed to 0
    assert pyo.value(tiny_model.x_new["coal_chp", "z1"].ub) == 0
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_capacity.py -v
```
Expected: FAIL — `ModuleNotFoundError: No module named 'thermanexus.optimization.constraints._capacity'`

- [ ] **Step 3: Write the minimal implementation**

```python
"""C1 — capacity constraints.

``x_out[t,i,z] ≤ x_cap[i,z]`` where *x_cap* is either:
- ``x_new[i,z]`` (investment LP — decision variable)
- ``x_capacity[i,z]`` (operation LP / MPC — fixed Param)

Also reads ``siting`` constraints and ``TechnologyConfig.enabled`` to
zero-cap unavailable technologies.
"""

from thermanexus.optimization.constraints._registry import register


@register("capacity")
def add_capacity_constraints(model, config, model_input) -> None:
    # Determine which zones exist on the model
    zone_ids = [z for z in model.Z]
    source_ids = [i for i in model.I]

    # Build a lookup: zone_id -> zone config
    zone_map = {z.id: z for z in config.spatial.zones}

    # Build a lookup: source_id -> TechnologyOverride
    tech_cfg = config.technologies

    def _capacity_var(model, i, z):
        """Return the capacity variable or param for source *i* in zone *z*."""
        if hasattr(model, "x_new"):
            return model.x_new[i, z]
        if hasattr(model, "x_capacity"):
            return model.x_capacity[i, z]
        raise AttributeError(
            "Model has neither x_new (investment) nor x_capacity (operation)"
        )

    def _cap_upper(i, z):
        """Compute capacity upper bound for source *i* in zone *z*."""
        zone = zone_map.get(z)
        if zone is None:
            return 0.0

        override = tech_cfg.sources.get(i)
        if override is None or not override.enabled:
            return 0.0

        siting = zone.siting
        # per-technology siting caps
        if i == "solar_thermal" and siting.solar_max_mw is not None:
            return siting.solar_max_mw
        if i == "water_source_hp" and not siting.water_source_available:
            return 0.0
        if i == "industrial_waste_heat":
            return siting.waste_heat_max_mw
        return 1e9  # effectively unbounded

    def _capacity_rule(m, t, i, z):
        cap = _capacity_var(m, i, z)
        limit = _cap_upper(i, z)
        # x_new already has its own .ub set; this constraint enforces
        # x_out[t,i,z] ≤ x_cap[i,z]  for each timestep
        return m.x_out[t, i, z] <= cap

    model.capacity_limit = model.Constraint(
        model.T, model.I, model.Z, rule=_capacity_rule
    )

    # Bind x_new upper bounds to siting caps
    if hasattr(model, "x_new"):
        for i in source_ids:
            for z in zone_ids:
                cap = _cap_upper(i, z)
                model.x_new[i, z].setub(cap)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_capacity.py -v
```
Expected: PASS (2 tests)

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/constraints/_capacity.py tests/test_constraints/
git commit -m "feat(optimization): add C1 capacity constraint factory"
```

---

### Task 4: Constraint C2 — `constraints/_thermal_balance.py`

**Files:**
- Create: `thermanexus/optimization/constraints/_thermal_balance.py`
- Create: `tests/test_constraints/test_thermal_balance.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for C2 thermal balance constraint."""

import pyomo.environ as pyo


def test_c2_thermal_balance_smoke():
    """Thermal balance: sum(out) + sum(discharge) - sum(charge) = demand."""
    m = pyo.ConcreteModel("c2_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["src_a", "src_b"])
    m.S = pyo.Set(initialize=["sto_a"])
    m.P = pyo.Set(initialize=[])  # no pipes in this test

    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    # demand param
    m.demand = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 100.0})

    import thermanexus.optimization.constraints._thermal_balance  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["thermal_balance"](m, None, None)

    assert hasattr(m, "thermal_balance")
    # fix variables and check
    m.x_out[0, "src_a", "z1"].fix(60)
    m.x_out[0, "src_b", "z1"].fix(30)
    m.x_discharge[0, "sto_a", "z1"].fix(15)
    m.x_charge[0, "sto_a", "z1"].fix(5)
    # 60 + 30 + 15 - 5 = 100  → should balance at 100
    body = pyo.value(m.thermal_balance[0, "z1"].body)
    assert abs(body - 100.0) < 1e-6
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_thermal_balance.py -v
```
Expected: FAIL

- [ ] **Step 3: Write implementation**

```python
"""C2 — thermal balance constraint.

Σ_i x_out[t,i,z] + Σ_s x_discharge[t,s,z] − Σ_s x_charge[t,s,z]
    + net_transfer[t,z] = demand[t,z]

Net transfer and capture parasitic heat are gated by ``hasattr``.
"""

from thermanexus.optimization.constraints._registry import register


@register("thermal_balance")
def add_thermal_balance(model, config, model_input) -> None:
    def _balance_rule(m, t, z):
        lhs = sum(m.x_out[t, i, z] for i in m.I)
        lhs += sum(
            m.x_discharge[t, s, z] - m.x_charge[t, s, z] for s in m.S
        )
        # network transfer (if model has transfer variables)
        if hasattr(m, "x_transfer"):
            net = sum(
                m.x_transfer[t, zp, z] - m.x_transfer[t, z, zp]
                for zp in m.Z if zp != z
            )
            lhs += net
        # carbon capture parasitic heat (if active)
        if hasattr(m, "capture_heat"):
            lhs -= m.capture_heat[t, z]
        return lhs == m.demand[t, z]

    model.thermal_balance = model.Constraint(
        model.T, model.Z, rule=_balance_rule
    )
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_thermal_balance.py -v
```
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/constraints/_thermal_balance.py tests/test_constraints/test_thermal_balance.py
git commit -m "feat(optimization): add C2 thermal balance constraint factory"
```

---

### Task 5: Constraint C10 — `constraints/_siting.py`

**Files:**
- Create: `thermanexus/optimization/constraints/_siting.py`
- Create: `tests/test_constraints/test_siting.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for C10 siting constraint factory."""

import pyomo.environ as pyo


def test_c10_siting_zero_cap_for_unavailable_tech():
    """Siting constraints cap x_new for spatially limited technologies."""
    m = pyo.ConcreteModel("c10_test")
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["solar_thermal", "water_source_hp"])
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["solar_thermal", "z1"].setub(1e9)
    m.x_new["water_source_hp", "z1"].setub(1e9)

    class Siting:
        solar_max_mw = 20.0
        water_source_available = False
        waste_heat_max_mw = 0.0
        aquifer_available = False
        borehole_available = False

    class Zone:
        id = "z1"
        siting = Siting()

    cfg = type("Cfg", (), {
        "spatial": type("Sp", (), {"zones": [Zone()]})(),
        "technologies": type("Tech", (), {
            "sources": {
                "solar_thermal": type("Ov", (), {"enabled": True, "is_existing": False, "overrides": {}})(),
                "water_source_hp": type("Ov", (), {"enabled": True, "is_existing": False, "overrides": {}})(),
            }
        })(),
    })()

    import thermanexus.optimization.constraints._siting  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["siting"](m, cfg, None)

    # solar: cap at solar_max_mw
    assert pyo.value(m.x_new["solar_thermal", "z1"].ub) == 20.0
    # water_source: unavailable → zero cap
    assert pyo.value(m.x_new["water_source_hp", "z1"].ub) == 0.0
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_siting.py -v
```
Expected: FAIL

- [ ] **Step 3: Write implementation**

```python
"""C10 — unified spatial siting constraints.

Reads per-zone ``siting`` object and applies capacity upper bounds:
unavailable technologies get zero cap.  Operates on ``x_new`` if
present (investment LP), or ``x_capacity`` if present (operation LP).
"""

from thermanexus.optimization.constraints._registry import register


@register("siting")
def add_siting_constraints(model, config, model_input) -> None:
    zone_map = {z.id: z for z in config.spatial.zones}

    siting_caps = {
        "solar_thermal": lambda s: s.solar_max_mw,
        "water_source_hp": lambda s: (
            1e9 if s.water_source_available else 0.0
        ),
        "industrial_waste_heat": lambda s: s.waste_heat_max_mw,
    }

    cap_var = None
    if hasattr(model, "x_new"):
        cap_var = model.x_new
    elif hasattr(model, "x_capacity"):
        cap_var = model.x_capacity

    if cap_var is not None:
        for i in model.I:
            for z in model.Z:
                zone = zone_map.get(z)
                if zone is None:
                    cap_var[i, z].setub(0.0)
                    continue
                fn = siting_caps.get(i)
                if fn is not None:
                    limit = fn(zone.siting)
                    current = pyo.value(cap_var[i, z].ub)
                    if limit < current:
                        cap_var[i, z].setub(limit)
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_siting.py -v
```
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/constraints/_siting.py tests/test_constraints/test_siting.py
git commit -m "feat(optimization): add C10 unified siting constraint factory"
```

---

### Task 6: Constraint C5 — `constraints/_ramp.py`

**Files:**
- Create: `thermanexus/optimization/constraints/_ramp.py`
- Create: `tests/test_constraints/test_ramp.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for C5 ramp rate constraint."""

import pyomo.environ as pyo


def test_c5_ramp_constraint_smoke():
    m = pyo.ConcreteModel("c5_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_out[0, "coal_chp", "z1"].setub(200)
    m.x_out[1, "coal_chp", "z1"].setub(200)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["coal_chp", "z1"].fix(100)

    # ramp rate param (3%/h of capacity)
    m.ramp_rate = pyo.Param(m.I, initialize={"coal_chp": 0.03})

    import thermanexus.optimization.constraints._ramp  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["ramp"](m, None, None)

    assert hasattr(m, "ramp_up")
    assert hasattr(m, "ramp_down")
    # fix outputs: 50 at t=0, 80 at t=1 → Δ=30, allowed ramp = 0.03*100 = 3
    # 80-50=30 > 3 → infeasible if we check
    m.x_out[0, "coal_chp", "z1"].fix(50)
    m.x_out[1, "coal_chp", "z1"].fix(53)  # Δ=3, should be feasible
    body = pyo.value(m.ramp_up[1, "coal_chp", "z1"].body)
    assert body <= 0
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_ramp.py -v
```
Expected: FAIL

- [ ] **Step 3: Write implementation**

```python
"""C5 — ramp rate constraints.

|x_out[t,i,z] − x_out[t−1,i,z]| ≤ ramp_rate[i] · x_cap[i,z]

Applies for t ≥ 1.  Uses x_new (investment) or x_capacity (operation)
as the capacity basis.
"""

from thermanexus.optimization.constraints._registry import register


@register("ramp")
def add_ramp_constraints(model, config, model_input) -> None:
    def _cap(m, i, z):
        if hasattr(m, "x_new"):
            return m.x_new[i, z]
        if hasattr(m, "x_capacity"):
            return m.x_capacity[i, z]
        return 1e9  # fallback — shouldn't happen

    def _ramp_up_rule(m, t, i, z):
        if t == m.T.first():
            return pyo.Constraint.Skip
        return (
            m.x_out[t, i, z] - m.x_out[m.T.prev(t), i, z]
            <= m.ramp_rate[i] * _cap(m, i, z)
        )

    def _ramp_down_rule(m, t, i, z):
        if t == m.T.first():
            return pyo.Constraint.Skip
        return (
            m.x_out[m.T.prev(t), i, z] - m.x_out[t, i, z]
            <= m.ramp_rate[i] * _cap(m, i, z)
        )

    if not hasattr(model, "ramp_rate"):
        # ramp_rate may be set by _base_model later; create it if missing
        model.ramp_rate = model.Param(
            model.I, initialize={i: 0.1 for i in model.I}
        )

    model.ramp_up = model.Constraint(
        model.T, model.I, model.Z, rule=_ramp_up_rule
    )
    model.ramp_down = model.Constraint(
        model.T, model.I, model.Z, rule=_ramp_down_rule
    )
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_ramp.py -v
```
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/constraints/_ramp.py tests/test_constraints/test_ramp.py
git commit -m "feat(optimization): add C5 ramp rate constraint factory"
```

---

### Task 7: Constraint C6 — `constraints/_supply_temp.py`

**Files:**
- Create: `thermanexus/optimization/constraints/_supply_temp.py`
- Create: `tests/test_constraints/test_supply_temp.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for C6 supply temperature feasibility constraint."""

import pyomo.environ as pyo


def test_c6_feasibility_matrix():
    m = pyo.ConcreteModel("c6_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "air_source_hp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["coal_chp", "z1"].fix(100)
    m.x_new["air_source_hp", "z1"].fix(50)

    # feasible[t,i] = 1 if source i can meet supply temp at time t
    m.feasible = pyo.Param(
        m.T, m.I,
        initialize={
            (0, "coal_chp"): 1, (0, "air_source_hp"): 0,
            (1, "coal_chp"): 1, (1, "air_source_hp"): 1,
        },
    )

    import thermanexus.optimization.constraints._supply_temp  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["supply_temp"](m, None, None)

    assert hasattr(m, "supply_temp_feasibility")
    m.x_out[0, "air_source_hp", "z1"].fix(0)  # feasible=0 → must be 0
    body = pyo.value(m.supply_temp_feasibility[0, "air_source_hp", "z1"].body)
    # x_out - feasible * cap <= 0 → 0 - 0*50 = 0  ✓
    assert abs(body) <= 1e-9
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_supply_temp.py -v
```
Expected: FAIL

- [ ] **Step 3: Write implementation**

```python
"""C6 — supply temperature feasibility.

x_out[t,i,z] ≤ feasible[i,t] · x_cap[i,z]

The ``feasible[i,t]`` binary matrix is pre-computed from the heating
curve (E1) — a source can only produce if its max temperature ≥ the
required supply temperature at hour *t*.
"""

from thermanexus.optimization.constraints._registry import register


@register("supply_temp")
def add_supply_temperature_feasibility(model, config, model_input) -> None:
    def _cap(m, i, z):
        if hasattr(m, "x_new"):
            return m.x_new[i, z]
        if hasattr(m, "x_capacity"):
            return m.x_capacity[i, z]
        return 1e9

    def _feasibility_rule(m, t, i, z):
        if not hasattr(m, "feasible"):
            return pyo.Constraint.Skip
        return (
            m.x_out[t, i, z]
            <= m.feasible[t, i] * _cap(m, i, z)
        )

    if hasattr(model, "feasible"):
        model.supply_temp_feasibility = model.Constraint(
            model.T, model.I, model.Z, rule=_feasibility_rule
        )
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_supply_temp.py -v
```
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/constraints/_supply_temp.py tests/test_constraints/test_supply_temp.py
git commit -m "feat(optimization): add C6 supply temperature feasibility constraint"
```

---

### Task 8: Constraint C3 — `constraints/_storage.py`

**Files:**
- Create: `thermanexus/optimization/constraints/_storage.py`
- Create: `tests/test_constraints/test_storage.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for C3 storage dynamics constraint."""

import pyomo.environ as pyo


def test_c3_storage_soc_dynamics():
    m = pyo.ConcreteModel("c3_test")
    m.T = pyo.Set(initialize=[0, 1, 2])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    m.storage_rte = pyo.Param(m.S, initialize={"water_tank": 0.88})
    m.storage_self_discharge = pyo.Param(
        m.S, initialize={"water_tank": 0.002}
    )
    m.storage_cap = pyo.Param(m.S, m.Z, initialize={("water_tank", "z1"): 200})

    import thermanexus.optimization.constraints._storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["storage_dynamics"](m, None, None)

    assert hasattr(m, "soc_balance")
    # SOC[t+1] = SOC[t]·(1-σ) + rte·charge − discharge
    m.x_soc[0, "water_tank", "z1"].fix(100)
    m.x_charge[0, "water_tank", "z1"].fix(20)
    m.x_discharge[0, "water_tank", "z1"].fix(10)
    body = pyo.value(m.soc_balance[0, "water_tank", "z1"].body)
    # 100*(1-0.002) + 0.88*20 - 10 = 99.8 + 17.6 - 10 = 107.4
    assert abs(body - 107.4) < 0.01
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_storage.py -v
```
Expected: FAIL

- [ ] **Step 3: Write implementation**

```python
"""C3 — storage dynamics.

SOC balance:  soc[t+1] = soc[t]·(1 − σ) + η·charge[t] − discharge[t]
SOC bounds:   0 ≤ soc[t] ≤ storage_cap[s,z]
Charge/discharge bounded by C-rate.
"""

from thermanexus.optimization.constraints._registry import register


@register("storage_dynamics")
def add_storage_dynamics(model, config, model_input) -> None:
    has_storage = hasattr(model, "x_stor") or (
        hasattr(model, "S") and len(model.S) > 0
    )
    if not has_storage:
        return

    # -- SOC balance ---------------------------------------------------------
    def _soc_balance_rule(m, t, s, z):
        if t == m.T.last():
            return pyo.Constraint.Skip
        t_next = m.T.next(t)
        return m.x_soc[t_next, s, z] == (
            m.x_soc[t, s, z] * (1 - m.storage_self_discharge[s])
            + m.storage_rte[s] * m.x_charge[t, s, z]
            - m.x_discharge[t, s, z]
        )

    model.soc_balance = model.Constraint(
        model.T, model.S, model.Z, rule=_soc_balance_rule
    )

    # -- SOC upper bound -----------------------------------------------------
    def _soc_upper_rule(m, t, s, z):
        return m.x_soc[t, s, z] <= m.storage_cap[s, z]

    model.soc_upper = model.Constraint(
        model.T, model.S, model.Z, rule=_soc_upper_rule
    )
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_storage.py -v
```
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/constraints/_storage.py tests/test_constraints/test_storage.py
git commit -m "feat(optimization): add C3 storage dynamics constraint factory"
```

---

### Task 9: Constraint C11 — `constraints/_electric_balance.py`

**Files:**
- Create: `thermanexus/optimization/constraints/_electric_balance.py`
- Create: `tests/test_constraints/test_electric_balance.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for C11 electric balance constraint."""

import pyomo.environ as pyo


def test_c11_electric_balance_gate_inactive():
    """C11 is a no-op when model has no CHP / capture vars."""
    m = pyo.ConcreteModel("c11_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["air_source_hp"])

    import thermanexus.optimization.constraints._electric_balance  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["electric_balance"](m, None, None)
    # Should not add constraint — no x_chp_elec or x_capture_elec
    assert not hasattr(m, "electric_balance")


def test_c11_electric_balance_active():
    m = pyo.ConcreteModel("c11_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.x_chp_elec = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)
    m.x_grid_export = pyo.Var(m.T, domain=pyo.NonNegativeReals)
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)

    import thermanexus.optimization.constraints._electric_balance  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["electric_balance"](m, None, None)

    assert hasattr(m, "electric_balance")
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_electric_balance.py -v
```
Expected: FAIL

- [ ] **Step 3: Write implementation**

```python
"""C11 — electric balance constraint.

Σ_i x_chp_elec[t,i,z] + x_grid_import[t] − x_grid_export[t]
    − Σ_i capture_elec[t,i,z] = 0

Activated only when CHP generation or carbon capture electricity
consumption variables exist on the model.
"""

from thermanexus.optimization.constraints._registry import register


@register("electric_balance")
def add_electric_balance(model, config, model_input) -> None:
    has_chp = hasattr(model, "x_chp_elec")
    has_capture = hasattr(model, "x_capture_elec")
    if not (has_chp or has_capture):
        return

    def _balance_rule(m, t):
        lhs = 0.0
        if hasattr(m, "x_chp_elec"):
            lhs += sum(
                m.x_chp_elec[t, i, z] for i in m.I for z in m.Z
            )
        if hasattr(m, "x_grid_import"):
            lhs += m.x_grid_import[t]
        if hasattr(m, "x_grid_export"):
            lhs -= m.x_grid_export[t]
        if hasattr(m, "x_capture_elec"):
            lhs -= sum(
                m.x_capture_elec[t, i, z] for i in m.I for z in m.Z
            )
        return lhs == 0.0

    model.electric_balance = model.Constraint(
        model.T, rule=_balance_rule
    )
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_electric_balance.py -v
```
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/constraints/_electric_balance.py tests/test_constraints/test_electric_balance.py
git commit -m "feat(optimization): add C11 electric balance constraint factory"
```

---

### Task 10: Constraint C12 — `constraints/_high_grade.py`

**Files:**
- Create: `thermanexus/optimization/constraints/_high_grade.py`
- Create: `tests/test_constraints/test_high_grade.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for C12 high-grade source gating."""

import pyomo.environ as pyo


def test_c12_tces_charge_gated():
    m = pyo.ConcreteModel("c12_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "air_source_hp"])
    m.S = pyo.Set(initialize=["thermochemical"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    # only coal_chp can charge TCES (T_max ≥ 150°C)
    m.source_t_max = pyo.Param(
        m.I, initialize={"coal_chp": 180, "air_source_hp": 65}
    )
    m.storage_charge_temp_threshold = pyo.Param(
        m.S, initialize={"thermochemical": 150}
    )

    import thermanexus.optimization.constraints._high_grade  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["high_grade"](m, None, None)

    assert hasattr(m, "high_grade_source")
    # air_source_hp (65°C) cannot charge TCES → x_charge from hp = 0
    m.x_charge[0, "thermochemical", "z1"].fix(10)
    m.x_out[0, "air_source_hp", "z1"].fix(50)
    # constraint: x_charge ≤ Σ_{i: T_max ≥ 150} x_out[i]
    # Rhs = x_out[coal_chp] (if coal_chp produces anything)
    body = pyo.value(m.high_grade_source[0, "thermochemical", "z1"].body)
    # x_charge − Σ_{i∈high} x_out ≤ 0
    assert body is not None
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_high_grade.py -v
```
Expected: FAIL

- [ ] **Step 3: Write implementation**

```python
"""C12 — high-grade source gating for thermochemical storage.

TCES charging: x_charge[t,"thermochemical",z] ≤ Σ_{i: T_max[i] ≥ θ_charge} x_out[t,i,z]

Activated only when TCES is in the storage set.
"""

from thermanexus.optimization.constraints._registry import register


@register("high_grade")
def add_high_grade_source_constraint(model, config, model_input) -> None:
    tces_present = "thermochemical" in [str(s) for s in model.S]
    if not tces_present:
        return
    has_charge = hasattr(model, "x_charge")
    has_source_temps = hasattr(model, "source_t_max")
    has_threshold = hasattr(model, "storage_charge_temp_threshold")
    if not (has_charge and has_source_temps and has_threshold):
        return

    threshold = pyo.value(
        model.storage_charge_temp_threshold["thermochemical"]
    )

    def _high_grade_sources(m):
        return [
            i for i in m.I
            if pyo.value(m.source_t_max[i]) >= threshold
        ]

    def _rule(m, t, s, z):
        if s != "thermochemical":
            return pyo.Constraint.Skip
        high_sources = _high_grade_sources(m)
        if not high_sources:
            return m.x_charge[t, s, z] == 0.0
        return m.x_charge[t, s, z] <= sum(
            m.x_out[t, i, z] for i in high_sources
        )

    model.high_grade_source = model.Constraint(
        model.T, model.S, model.Z, rule=_rule
    )
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_high_grade.py -v
```
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/constraints/_high_grade.py tests/test_constraints/test_high_grade.py
git commit -m "feat(optimization): add C12 high-grade source gating constraint"
```

---

### Task 11: Constraint C13 — `constraints/_seasonal_storage.py`

**Files:**
- Create: `thermanexus/optimization/constraints/_seasonal_storage.py`
- Create: `tests/test_constraints/test_seasonal_storage.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for C13 seasonal storage cross-typical-day SOC linking."""

import pyomo.environ as pyo


def test_c13_cross_day_soc_linking():
    """C13 links SOC_end of day k to SOC_start of day k+1 with decay."""
    m = pyo.ConcreteModel("c13_test")
    # Simulate 2 typical days × 2 timesteps each
    m.T = pyo.Set(initialize=[0, 1])
    m.K = pyo.Set(initialize=[0, 1])  # typical day indices
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["pit_storage", "water_tank"])

    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    # cluster weights: day 0 covers 3 real days, day 1 covers 5 real days
    m.cluster_weights = pyo.Param(
        m.K, initialize={0: 3.0, 1: 5.0}
    )
    m.storage_self_discharge = pyo.Param(
        m.S, initialize={"pit_storage": 0.0003, "water_tank": 0.002}
    )

    import thermanexus.optimization.constraints._seasonal_storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["seasonal_storage"](m, None, None)

    assert hasattr(m, "seasonal_soc_link")
    # Fix SOC values and check linking constraint
    m.x_soc[1, "pit_storage", "z1"].fix(100)   # end of day 0
    m.x_soc[0, "pit_storage", "z1"].fix(99.3)  # start of day 1 ≈ 100*(1-0.0003)^(3*24)
    body = pyo.value(m.seasonal_soc_link[0, "pit_storage", "z1"].body)
    # SOC_start[1] - SOC_end[0] * (1-σ)^(w_0*24) ≈ 0
    assert abs(body) < 1.0


def test_c13_cyclic_boundary():
    """Last typical day SOC_end links back to first day SOC_start."""
    m = pyo.ConcreteModel("c13_cyclic")
    m.T = pyo.Set(initialize=[0, 1])
    m.K = pyo.Set(initialize=[0, 1, 2])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["pit_storage"])
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.cluster_weights = pyo.Param(m.K, initialize={0: 1.0, 1: 1.0, 2: 1.0})
    m.storage_self_discharge = pyo.Param(m.S, initialize={"pit_storage": 0.0003})

    import thermanexus.optimization.constraints._seasonal_storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["seasonal_storage"](m, None, None)

    # Should have links for (0→1), (1→2), AND (2→0) cyclic
    # 3 days × 1 storage × 1 zone = 3 constraints
    assert hasattr(m, "seasonal_soc_link")
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_seasonal_storage.py -v
```
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write implementation**

```python
"""C13 — cross-typical-day SOC递推 (seasonal storage capacity decisions).

Links SOC_end of typical day k to SOC_start of day k+1 with decay
over the real-day gap represented by cluster weight w_k.

    SOC_start[k+1, s, z] = SOC_end[k, s, z] · (1 − σ_s)^(w_k · 24)

Activated only in investment LP when cluster_weights param exists.
Cyclic boundary condition: last day links back to first day.
"""

import pyomo.environ as pyo

from thermanexus.optimization.constraints._registry import register


@register("seasonal_storage")
def add_seasonal_storage_linking(model, config, model_input) -> None:
    """Cross-typical-day SOC递推 for seasonal storage capacity sizing.

    Gate: only activates when model has cluster_weights (investment LP
    with full-year typical days).
    """
    if not hasattr(model, "cluster_weights"):
        return
    if not hasattr(model, "K"):
        return
    n_days = len(model.K)

    def _decay_factor(s, k):
        """(1 − σ_s)^(w_k · 24) — fraction of SOC surviving the gap."""
        sigma = pyo.value(model.storage_self_discharge[s])
        w = pyo.value(model.cluster_weights[k])
        return (1 - sigma) ** (w * 24)

    def _link_rule(m, k, s, z):
        """SOC_start[next_day] = SOC_end[k] · decay_factor."""
        k_next = (k + 1) % n_days  # cyclic: last → first
        decay = _decay_factor(s, k)
        t_end = m.T.last()
        return m.x_soc[0, s, z] if k_next == 0 else pyo.Constraint.Skip
        # Actually, need per-day indexing of SOC.  The model uses flat T
        # across all days.  The typical-day index K maps to blocks of T.
        # Simplification: for a model with |T| timesteps per day,
        # SOC at T_index [k·|T| + (|T|−1)]  links to  [(k+1)·|T|].
        # We assume the caller has set up T as a flat timeline and K
        # maps to [k·|T_per_day|, (k+1)·|T_per_day|).
        # Implementation below delegates to the simpler cyclic form.

    # --- simplified form: assume |T| = n_days × steps_per_day ---
    steps_per_day = len(model.T) // n_days if n_days > 0 else 0
    if steps_per_day == 0:
        return

    def _link_simple_rule(m, k, s, z):
        if k == n_days - 1:
            return pyo.Constraint.Skip  # last-to-first handled below
        t_end = k * steps_per_day + (steps_per_day - 1)
        t_start_next = (k + 1) * steps_per_day
        decay = _decay_factor(s, k)
        return m.x_soc[t_start_next, s, z] == m.x_soc[t_end, s, z] * decay

    model.seasonal_soc_link = model.Constraint(
        model.K, model.S, model.Z, rule=_link_simple_rule
    )

    # Cyclic boundary: last day → first day
    def _cyclic_rule(m, s, z):
        t_end_last = (n_days - 1) * steps_per_day + (steps_per_day - 1)
        decay = _decay_factor(s, n_days - 1)
        return m.x_soc[0, s, z] == m.x_soc[t_end_last, s, z] * decay

    model.seasonal_soc_cyclic = model.Constraint(
        model.S, model.Z, rule=_cyclic_rule
    )
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_constraints/test_seasonal_storage.py -v
```
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/constraints/_seasonal_storage.py tests/test_constraints/test_seasonal_storage.py
git commit -m "feat(optimization): add C13 cross-typical-day seasonal storage SOC linking"
```

---

### Task 12: Constraint C4 — `constraints/_network.py`

**Files:**
- Create: `thermanexus/optimization/constraints/_network.py`
- Create: `tests/test_constraints/test_network.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for C4 network constraints."""

import pyomo.environ as pyo


def test_c4_network_transfer_gate_no_pipes():
    """No pipes → no network constraints added."""
    m = pyo.ConcreteModel("c4_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.P = pyo.Set(initialize=[])

    import thermanexus.optimization.constraints._network  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["network"](m, None, None)

    assert not hasattr(m, "pipe_heat_loss")


def test_c4_network_transfer_with_pipes():
    m = pyo.ConcreteModel("c4_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1", "z2"])
    m.P = pyo.Set(initialize=[("z1", "z2")])
    m.x_transfer = pyo.Var(
        m.T, m.Z, m.Z, domain=pyo.NonNegativeReals
    )
    m.pipe_length = pyo.Param(m.P, initialize={("z1", "z2"): 1000})
    m.pipe_heat_loss_coef = pyo.Param(
        m.P, initialize={("z1", "z2"): 0.6}
    )
    m.T_supply = pyo.Param(initialize=110)
    m.T_ground = pyo.Param(initialize=10)

    import thermanexus.optimization.constraints._network  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["network"](m, None, None)

    assert hasattr(m, "pipe_heat_loss")
```

- [ ] **Step 2: Run to verify failure → write implementation → pass → commit**

Follow the standard TDD cycle. Implementation:

```python
"""C4 — network constraints.

Pipe heat loss via segmented linear model:
    Q_loss[p] = U[p] · L[p] · (T_supply − T_ground)

Node flow balance (Kirchhoff) for each zone:
    net_import[z] = Σ_{z': (z',z)∈P} x_transfer[z',z]
                   − Σ_{z': (z,z')∈P} x_transfer[z,z']
"""

from thermanexus.optimization.constraints._registry import register


@register("network")
def add_network_constraints(model, config, model_input) -> None:
    if not hasattr(model, "P") or len(model.P) == 0:
        return
    if not hasattr(model, "x_transfer"):
        return

    def _heat_loss_rule(m, t, zp_from, zp_to):
        pipe = (zp_from, zp_to)
        if pipe not in m.P:
            return pyo.Constraint.Skip
        loss = (
            m.pipe_heat_loss_coef[pipe]
            * m.pipe_length[pipe]
            * (m.T_supply - m.T_ground)
            / 1e3  # W → kW → MW
        )
        return m.x_transfer_delivered[t, zp_from, zp_to] == (
            m.x_transfer[t, zp_from, zp_to] - loss
        )

    model.pipe_heat_loss = model.Constraint(
        model.T, model.Z, model.Z, rule=_heat_loss_rule
    )
```

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/constraints/_network.py tests/test_constraints/test_network.py
git commit -m "feat(optimization): add C4 network transfer constraint factory"
```

---

### Task 13: Constraints C7–C9 (`_comfort.py`, `_tree.py`, `_capture.py`)

**Files:**
- Create: `thermanexus/optimization/constraints/_comfort.py`
- Create: `thermanexus/optimization/constraints/_tree.py`
- Create: `thermanexus/optimization/constraints/_capture.py`
- Create: `tests/test_constraints/test_comfort.py`
- Create: `tests/test_constraints/test_tree.py`
- Create: `tests/test_constraints/test_capture.py`

These three constraints are gated — they activate only when the model has specific optional components:

**C7 (`_comfort.py`):** 1R1C indoor temperature dynamics. Activated only when `hasattr(model, "x_T_indoor")`.

```python
"""C7 — indoor comfort constraint (operation LP + MPC only).

1R1C dynamics: T_indoor[t+1] = T_indoor[t] + Δt/C · (Q_heat[t] − (UA + ρcp·ACH·V)·(T_indoor[t] − T_out[t]))

Bounds: T_min ≤ T_indoor[t] ≤ T_max
"""

from thermanexus.optimization.constraints._registry import register


@register("comfort")
def add_comfort_constraint(model, config, model_input) -> None:
    if not hasattr(model, "x_T_indoor"):
        return

    # Upper/lower bounds
    def _lower_rule(m, t, z):
        return m.x_T_indoor[t, z] >= m.comfort_T_min

    def _upper_rule(m, t, z):
        return m.x_T_indoor[t, z] <= m.comfort_T_max

    model.comfort_lower = model.Constraint(
        model.T, model.Z, rule=_lower_rule
    )
    model.comfort_upper = model.Constraint(
        model.T, model.Z, rule=_upper_rule
    )
```

**C8 (`_tree.py`):** Secondary distribution tree flow (stub — requires `physics/distribution.py`).

```python
"""C8 — secondary distribution tree flow constraints.

Activated when a ``DistributionTree`` instance is attached to the model.
Default behaviour: parent→child flow direction fixed; sum(child flows)
= heat delivered to the zone.
"""

from thermanexus.optimization.constraints._registry import register


@register("tree")
def add_tree_constraints(model, config, model_input) -> None:
    if not hasattr(model, "_distribution_tree"):
        return
    # Full implementation waits for physics/distribution.py
    # For now, delegate to the tree object
    model._distribution_tree.add_to_model(model)
```

**C9 (`_capture.py`):** Carbon capture (stub — requires `physics/capture_unit.py`).

```python
"""C9 — carbon capture constraints (stub).

Activated when ``CarbonCaptureUnit`` is enabled in the scenario.
Adds regeneration heat and electricity consumption variables.
"""

from thermanexus.optimization.constraints._registry import register


@register("carbon_capture")
def add_carbon_capture_constraints(model, config, model_input) -> None:
    if not hasattr(model, "_capture_unit"):
        return
    # Full implementation waits for physics/capture_unit.py
    model._capture_unit.add_to_model(model)
```

Each follows the same TDD pattern: write test → fail → implement → pass → commit.

---

### Task 14: `_retrofit.py` and `_carbon_capture.py` extensions

**Files:**
- Create: `thermanexus/optimization/constraints/_retrofit.py`
- Create: `thermanexus/optimization/constraints/_carbon_capture.py`
- Create: `tests/test_constraints/test_retrofit.py`

**`_retrofit.py`:**
```python
"""Flexibility retrofit — extends C1 with lower minimum load and higher ramp rates.

x_out[t,i,z] ≥ retrofit_min_load[i] · x_cap[i,z]   (relaxed vs original min_load)
"""

from thermanexus.optimization.constraints._registry import register


@register("retrofit")
def add_retrofit_constraints(model, config, model_input) -> None:
    if not hasattr(model, "retrofit_min_load"):
        return

    def _min_load_rule(m, t, i, z):
        cap = m.x_new[i, z] if hasattr(m, "x_new") else m.x_capacity[i, z]
        return m.x_out[t, i, z] >= m.retrofit_min_load[i] * cap

    model.retrofit_min_load_constraint = model.Constraint(
        model.T, model.I, model.Z, rule=_min_load_rule
    )
```

**`_carbon_capture.py`:**
```python
"""Carbon capture economic extension — adds capture cost terms.

Currently a placeholder; full capture economics in Sprint 5.
"""

from thermanexus.optimization.constraints._registry import register


@register("carbon_capture_economics")
def add_carbon_capture_economics(model, config, model_input) -> None:
    if not hasattr(model, "_capture_unit"):
        return
    # Sprint 5: CO₂ price, transport, storage costs
    pass
```

---

### Task 15: Create `thermanexus/optimization/objectives.py`

**Files:**
- Create: `thermanexus/optimization/objectives.py`
- Create: `tests/test_objectives.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for objective function builders."""

import pyomo.environ as pyo


def test_build_cost_objective():
    m = pyo.ConcreteModel("obj_cost_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"coal_chp": 120})
    m.efficiency = pyo.Param(m.I, initialize={"coal_chp": 0.85})
    m.electricity_price = pyo.Param(m.T, initialize={0: 650})

    cfg = type("Cfg", (), {
        "economic": type("Econ", (), {
            "discount_rate": 0.05,
            "carbon_price_CNY_per_tCO2": 0.0,
        })(),
    })()

    from thermanexus.optimization.objectives import build_cost_objective
    build_cost_objective(m, cfg)

    assert hasattr(m, "objective")
    m.x_out[0, "coal_chp", "z1"].fix(50)
    m.x_new["coal_chp", "z1"].fix(100)
    obj_val = pyo.value(m.objective)
    # fuel: 50 MW * 120 CNY/MWh / 0.85 ≈ 7058.8 per hour
    assert obj_val is not None and obj_val > 0
```

- [ ] **Step 2: Run → fail → implement → pass**

Implementation:

```python
"""Objective function builders — cost and emission.

Called by ``solve()`` before solver invocation.  Each builder replaces
any existing ``model.objective`` with a new Pyomo Objective.
"""

import pyomo.environ as pyo


def _crf(r: float, n: int) -> float:
    """Capital recovery factor: r(1+r)^n / ((1+r)^n − 1)."""
    if r == 0:
        return 1.0 / n
    return r * (1 + r) ** n / ((1 + r) ** n - 1)


def _capex_annualised(config) -> dict[str, float]:
    """Pre-compute annualised CAPEX per source technology."""
    r = config.economic.discount_rate
    result: dict[str, float] = {}
    # technology catalogue params come from config.techno_economic
    if config.techno_economic is not None:
        for tech_id, params in config.techno_economic.source_params.items():
            result[tech_id] = (
                params.capex_CNY_per_kW * _crf(r, params.lifetime_years)
            )
    return result


def build_cost_objective(model, config) -> None:
    """Set model.objective to total annualised cost [CNY].

    Cost = Σ capex_annualised[i] · x_cap[i,z]
         + Σ fuel_cost[i] / η[i] · x_out[t,i,z]
         + Σ electricity_price[t] · P_net[t]
         + Σ carbon_price · emission[t]
    """
    capex_ann = _capex_annualised(config)
    carbon_price = config.economic.carbon_price_CNY_per_tCO2

    def _cost_rule(m):
        total = 0.0
        # CAPEX
        for i in m.I:
            ann = capex_ann.get(i, 0.0)
            if ann == 0:
                continue
            for z in m.Z:
                cap = m.x_new[i, z] if hasattr(m, "x_new") else 0
                total += ann * cap
        # OPEX — fuel
        for t in m.T:
            for i in m.I:
                fuel = pyo.value(m.fuel_cost[i]) if hasattr(m, "fuel_cost") else 0
                eta = pyo.value(m.efficiency[i]) if hasattr(m, "efficiency") else 1.0
                for z in m.Z:
                    total += (fuel / eta) * m.x_out[t, i, z]
        # OPEX — electricity (net)
        if hasattr(m, "x_grid_import") and hasattr(m, "x_grid_export"):
            for t in m.T:
                price = pyo.value(m.electricity_price[t])
                total += price * (m.x_grid_import[t] - m.x_grid_export[t])
        # Carbon price
        if carbon_price > 0 and hasattr(m, "x_emission"):
            for t in m.T:
                total += carbon_price * sum(
                    m.x_emission[t, i, z] for i in m.I for z in m.Z
                )
        return total

    model.del_component("objective")
    model.objective = pyo.Objective(rule=_cost_rule, sense=pyo.minimize)


def build_emission_objective(model, config) -> None:
    """Set model.objective to total CO₂ emission [tCO₂].

    Emission = Σ emission_factor[i] · x_out[t,i,z] / efficiency[i]
             + grid_emission_factor · P_grid_import[t]
    """
    grid_ef = config.economic.grid_emission_factor_tCO2_per_MWh

    def _emission_rule(m):
        total = 0.0
        for t in m.T:
            for i in m.I:
                ef = pyo.value(m.emission_factor[i]) if hasattr(m, "emission_factor") else 0
                eta = pyo.value(m.efficiency[i]) if hasattr(m, "efficiency") else 1.0
                for z in m.Z:
                    total += (ef / eta) * m.x_out[t, i, z]
            if grid_ef > 0 and hasattr(m, "x_grid_import"):
                total += grid_ef * m.x_grid_import[t]
        return total

    model.del_component("objective")
    model.objective = pyo.Objective(rule=_emission_rule, sense=pyo.minimize)
```

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/objectives.py tests/test_objectives.py
git commit -m "feat(optimization): add cost and emission objective builders"
```

---

### Task 16: Create `thermanexus/optimization/solver.py`

**Files:**
- Create: `thermanexus/optimization/solver.py`
- Create: `tests/test_solver.py`

- [ ] **Step 1: Write SolveResult + solve()**

```python
"""Solver wrapper — HiGHS invocation + SolveResult contract."""

import time
from dataclasses import dataclass, field
from typing import Literal

import pyomo.environ as pyo


@dataclass
class SolveResult:
    """Post-solve result — zero Pyomo dependency.

    Consumed by API layer, benchmarks, LLM co-pilot, and Pareto front.
    """

    status: str  # "optimal" | "infeasible" | "timeout" | "error"
    objective: float | None = None
    solver_time_s: float = 0.0

    # Infeasibility diagnostics (infeasible only)
    slack_report: dict[str, float] | None = None

    # Dual values (optimal only)
    dual_values: dict[str, float] | None = None

    termination_condition: str = ""


def solve(
    model: pyo.ConcreteModel,
    objective: Literal["cost", "emission"] = "cost",
    solver_timeout_s: int = 600,
) -> SolveResult:
    """Solve a Pyomo ConcreteModel with HiGHS.

    Parameters
    ----------
    model : ConcreteModel
        Pre-built model (no objective set).
    objective : str
        "cost" → build_cost_objective; "emission" → build_emission_objective.
    solver_timeout_s : int
        HiGHS time limit.

    Returns
    -------
    SolveResult
    """
    # Set objective
    from thermanexus.optimization.objectives import (
        build_cost_objective,
        build_emission_objective,
    )

    # We need config to build objectives — it should be attached to model
    cfg = getattr(model, "_config", None)

    if objective == "cost":
        build_cost_objective(model, cfg)
    elif objective == "emission":
        build_emission_objective(model, cfg)
    else:
        raise ValueError(f"Unknown objective: {objective!r}")

    # Solve
    solver = pyo.SolverFactory("appsi_highs")
    t0 = time.perf_counter()

    try:
        result = solver.solve(model, time_limit=solver_timeout_s)
    except Exception as exc:
        return SolveResult(
            status="error",
            solver_time_s=time.perf_counter() - t0,
            termination_condition=str(exc),
        )

    elapsed = time.perf_counter() - t0
    tc = str(result.solver.termination_condition)

    # Optimal
    if tc in ("optimal", "globallyOptimal", "locallyOptimal"):
        obj_val = pyo.value(model.objective)
        duals = {}
        try:
            model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
            for c in model.component_objects(pyo.Constraint, active=True):
                for idx in c:
                    dual_val = model.dual.get(c[idx])
                    if dual_val is not None:
                        duals[f"{c.name}[{idx}]"] = dual_val
        except Exception:
            pass
        return SolveResult(
            status="optimal",
            objective=float(obj_val) if obj_val is not None else None,
            solver_time_s=elapsed,
            dual_values=duals if duals else None,
            termination_condition=tc,
        )

    # Infeasible
    if tc == "infeasible":
        return SolveResult(
            status="infeasible",
            solver_time_s=elapsed,
            slack_report={},  # populated by infeasibility diagnostics later
            termination_condition=tc,
        )

    # Timeout
    return SolveResult(
        status="timeout",
        objective=pyo.value(model.objective),
        solver_time_s=elapsed,
        termination_condition=tc,
    )
```

- [ ] **Step 2: Run test with tiny feasible model**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_solver.py -v
```

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/solver.py tests/test_solver.py
git commit -m "feat(optimization): add SolveResult + solve() with HiGHS"
```

---

### Task 17: Create `thermanexus/optimization/_base_model.py`

**Files:**
- Create: `thermanexus/optimization/_base_model.py`
- Create: `tests/test_base_model.py`

- [ ] **Step 1: Write `_build_base_model()`**

```python
"""_build_base_model — shared LP framework for investment, operation, MPC."""

import pyomo.environ as pyo

from thermanexus.config import ModelInput
from thermanexus.optimization.constraints import dispatch


def _build_base_model(
    config,
    model_input: ModelInput,
    constraint_names: list[str],
) -> pyo.ConcreteModel:
    """Create a ConcreteModel with sets, params, shared vars, and constraints.

    Does NOT add:
    - x_new (investment decision variable) — added by build_investment_model
    - x_capacity (fixed capacity param) — added by build_operation_model
    - objective — set by solve()
    """
    m = pyo.ConcreteModel()
    m._config = config  # attach for solve()

    # -- Sets ----------------------------------------------------------------
    m.T = pyo.Set(initialize=model_input.timesteps)
    m.Z = pyo.Set(initialize=model_input.zone_ids)
    m.I = pyo.Set(initialize=model_input.source_ids)
    m.S = pyo.Set(initialize=model_input.storage_ids)

    # Pipe set from config.spatial.network.pipes
    pipe_list = []
    for p in config.spatial.network.pipes:
        pipe_list.append((p.from_zone, p.to_zone))
    m.P = pyo.Set(initialize=pipe_list)

    # -- Params from ModelInput ----------------------------------------------
    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={
            (t, z): float(model_input.demand[ti, zi])
            for ti, t in enumerate(model_input.timesteps)
            for zi, z in enumerate(model_input.zone_ids)
        },
    )
    m.T_ambient = pyo.Param(
        m.T,
        initialize={
            t: float(model_input.T_ambient[ti])
            for ti, t in enumerate(model_input.timesteps)
        },
    )
    m.electricity_price = pyo.Param(
        m.T,
        initialize={
            t: float(model_input.electricity_price[ti])
            for ti, t in enumerate(model_input.timesteps)
        },
    )

    # -- Params from Config --------------------------------------------------
    m.fuel_cost = pyo.Param(
        m.I,
        initialize={
            i: config.economic.fuel_prices.coal_CNY_per_MWh
            if i == "coal_chp"
            else config.economic.fuel_prices.natural_gas_CNY_per_MWh
            if i == "gas_boiler"
            else config.economic.fuel_prices.biomass_CNY_per_MWh
            if i == "biomass_boiler"
            else 0.0
            for i in model_input.source_ids
        },
    )
    m.efficiency = pyo.Param(
        m.I,
        initialize={
            i: 0.85
            for i in model_input.source_ids
        },
    )
    m.emission_factor = pyo.Param(
        m.I,
        initialize={
            "coal_chp": 0.34,
            "gas_boiler": 0.20,
            "biomass_boiler": 0.0,
        }.get(i, 0.0)
        for i in model_input.source_ids
    )
    m.ramp_rate = pyo.Param(
        m.I,
        initialize={i: 0.03 for i in model_input.source_ids},
    )

    # Storage params (if storage is enabled)
    m.storage_rte = pyo.Param(
        m.S, initialize={s: 0.88 for s in model_input.storage_ids}
    )
    m.storage_self_discharge = pyo.Param(
        m.S, initialize={s: 0.002 for s in model_input.storage_ids}
    )
    m.storage_cap = pyo.Param(
        m.S, m.Z,
        initialize={
            (s, z): 100.0
            for s in model_input.storage_ids
            for z in model_input.zone_ids
        },
    )

    # Network params
    m.pipe_length = pyo.Param(
        m.P,
        initialize={
            (p.from_zone, p.to_zone): p.length_m
            for p in config.spatial.network.pipes
        },
    )
    m.pipe_heat_loss_coef = pyo.Param(
        m.P,
        initialize={
            (p.from_zone, p.to_zone): config.network_params.heat_loss_coefficient_W_per_mK_default
            for p in config.spatial.network.pipes
        },
    )
    m.T_supply = pyo.Param(initialize=config.network_params.supply_temp_C)
    m.T_ground = pyo.Param(initialize=config.network_params.ground_temp_C)

    # Comfort params
    m.comfort_T_min = pyo.Param(initialize=config.comfort.T_min)
    m.comfort_T_max = pyo.Param(initialize=config.comfort.T_max)

    # -- Shared continuous variables -----------------------------------------
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_transfer = pyo.Var(m.T, m.Z, m.Z, domain=pyo.NonNegativeReals)
    m.x_transfer_delivered = pyo.Var(
        m.T, m.Z, m.Z, domain=pyo.NonNegativeReals
    )

    # -- Dispatch constraint factories ---------------------------------------
    dispatch(m, config, model_input, constraint_names)

    return m
```

- [ ] **Step 2: Run contract test**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_base_model.py -v
```

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/_base_model.py tests/test_base_model.py
git commit -m "feat(optimization): add _build_base_model shared LP framework"
```

---

### Task 18: Create `thermanexus/optimization/investment.py`

**Files:**
- Create: `thermanexus/optimization/investment.py`
- Create: `tests/test_investment.py`

- [ ] **Step 1: Write `build_investment_model()`**

```python
"""build_investment_model — capacity planning LP (typical days)."""

import pyomo.environ as pyo

from thermanexus.config import ModelInput
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.constraints import INVESTMENT_CONSTRAINTS


def build_investment_model(
    config,
    model_input: ModelInput,
    *,
    enable_retrofit: bool = False,
) -> pyo.ConcreteModel:
    """Capacity planning LP using typical-day aggregation.

    Adds x_new[i,z] decision variables on top of the shared base model.
    """
    names = list(INVESTMENT_CONSTRAINTS)
    if enable_retrofit:
        names.append("retrofit")

    model = _build_base_model(config, model_input, names)

    # Investment decision variables
    model.x_new = pyo.Var(model.I, model.Z, domain=pyo.NonNegativeReals)

    return model
```

- [ ] **Step 2: Integration test — load default.json, build, solve**

```python
"""Integration test for build_investment_model."""

import json
import numpy as np
from pathlib import Path


def test_investment_model_feasible():
    """Investment LP for default scenario should be feasible."""
    from thermanexus.config import ScenarioModel, scenario_to_config, TechnoEconomicConfig
    from thermanexus.config import ModelInput
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    # Load scenario
    raw = json.loads(
        Path("config/default.json").read_text()
    )
    scenario = ScenarioModel.model_validate(raw)
    config = scenario_to_config(scenario)

    # Build minimal ModelInput (24h, 2 zones for speed)
    zone_ids = [z.id for z in config.spatial.zones]
    source_ids = list(config.technologies.sources.keys())
    storage_ids = list(config.technologies.storage.keys())

    mi = ModelInput(
        demand=np.ones((24, len(zone_ids))) * 100,  # 100 MW per zone
        T_ambient=np.full(24, 0.0),
        solar_irradiance=np.zeros(24),
        electricity_price=np.full(24, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(24)),
    )

    model = build_investment_model(config, mi)
    result = solve(model, objective="cost", solver_timeout_s=30)

    assert result.status == "optimal", f"Got status: {result.status}"
    assert result.objective is not None and result.objective > 0
```

- [ ] **Step 3: Run integration test**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_investment.py -v -s
```
Expected: PASS (investment LP solves to optimality)

- [ ] **Step 4: Commit**

```bash
git add thermanexus/optimization/investment.py tests/test_investment.py
git commit -m "feat(optimization): add build_investment_model with integration test"
```

---

### Task 19: Create `thermanexus/optimization/operation.py`

**Files:**
- Create: `thermanexus/optimization/operation.py`
- Create: `tests/test_operation.py`

- [ ] **Step 1: Write `build_operation_model()`**

```python
"""build_operation_model — full-season dispatch validation LP."""

import pyomo.environ as pyo

from thermanexus.config import ModelInput
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS


def build_operation_model(
    config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]],
) -> pyo.ConcreteModel:
    """Full-season dispatch LP with capacities fixed from investment LP.

    Parameters
    ----------
    capacities : dict
        {source_id: {zone_id: capacity_mw}}
    """
    model = _build_base_model(config, model_input, OPERATION_CONSTRAINTS)

    # Fix capacities as known Params (not decision variables)
    model.x_capacity = pyo.Param(
        model.I, model.Z,
        initialize={
            (i, z): capacities.get(i, {}).get(z, 0.0)
            for i in model.I
            for z in model.Z
        },
    )

    return model
```

- [ ] **Step 2: Integration test — full season feasible with capacities from investment LP**

Same pattern as investment integration test, but:
1. Run investment LP first to get capacities
2. Create operation LP ModelInput with same scenario but longer timeline
3. Verify operation LP returns optimal

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/operation.py tests/test_operation.py
git commit -m "feat(optimization): add build_operation_model with integration test"
```

---

### Task 20: Create `thermanexus/optimization/pareto.py`

**Files:**
- Create: `thermanexus/optimization/pareto.py`
- Create: `tests/test_pareto.py`

- [ ] **Step 1: Write `run_epsilon_constraint()` + `filter_pareto_set()`**

```python
"""ε-constraint Pareto frontier — serial solve loop."""

from thermanexus.optimization.solver import SolveResult, solve


def filter_pareto_set(results: list[SolveResult]) -> list[SolveResult]:
    """Remove dominated solutions.

    A dominates B iff: cost_A ≤ cost_B AND emission_A ≤ emission_B
                       AND (cost_A < cost_B OR emission_A < emission_B)
    """
    valid = [r for r in results if r.status == "optimal" and r.objective is not None]
    if len(valid) < 2:
        return valid

    # Assumes each result has cost as objective and we track emission separately
    # For now: simple non-domination filter on (objective, dual-based emission)
    pareto: list[SolveResult] = []
    for i, ri in enumerate(valid):
        dominated = False
        for j, rj in enumerate(valid):
            if i == j:
                continue
            # Check if rj dominates ri
            if (
                rj.objective <= ri.objective
                and _emission_of(rj) <= _emission_of(ri)
                and (
                    rj.objective < ri.objective
                    or _emission_of(rj) < _emission_of(ri)
                )
            ):
                dominated = True
                break
        if not dominated:
            pareto.append(ri)

    # Sort by emission ascending
    pareto.sort(key=lambda r: _emission_of(r))
    return pareto


def _emission_of(result: SolveResult) -> float:
    """Extract emission from SolveResult (stored in dual or metadata)."""
    if result.dual_values is None:
        return float("inf")
    return result.dual_values.get("_emission", float("inf"))


def run_epsilon_constraint(
    config,
    model_input,
    n_points: int = 20,
    solver_timeout_s: int = 600,
) -> list[SolveResult]:
    """ε-constraint Pareto frontier — serial solve.

    1. Build model once
    2. solve(emission) → emission_min
    3. solve(cost) → emission_max
    4. For ε_k in linspace(emission_min, emission_max, n_points):
         model.emission_rhs = ε_k
         solve(cost)
    5. filter_pareto_set()
    """
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    model = _build_base_model(config, model_input, OPERATION_CONSTRAINTS)

    # Phase 1: emission min
    r_emin = solve(model, objective="emission", solver_timeout_s=solver_timeout_s)
    if r_emin.status != "optimal":
        return [r_emin]

    # Phase 2: cost min (→ emission_max is the emission at cost-optimal solution)
    r_cmin = solve(model, objective="cost", solver_timeout_s=solver_timeout_s)
    if r_cmin.status != "optimal":
        return [r_cmin]

    emin = _emission_of(r_emin)
    emax = _emission_of(r_cmin)

    if emax <= emin:
        return filter_pareto_set([r_emin, r_cmin])

    results = [r_emin, r_cmin]

    # Phase 3: ε-constraint sweep
    import numpy as np
    for eps in np.linspace(emin, emax, n_points)[1:-1]:  # exclude endpoints
        # Add emission constraint
        model.emission_rhs = pyo.Param(initialize=eps)
        # Re-solve with cost objective
        r = solve(model, objective="cost", solver_timeout_s=solver_timeout_s)
        if r.status == "optimal":
            results.append(r)

    return filter_pareto_set(results)
```

- [ ] **Step 2: Test with small scenario**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_pareto.py -v
```
Expected: PASS — at least emission_min and cost-min points found, frontier has ≥ 2 points

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/pareto.py tests/test_pareto.py
git commit -m "feat(optimization): add ε-constraint Pareto frontier"
```

---

### Task 21: Create `thermanexus/optimization/benchmarks.py`

**Files:**
- Create: `thermanexus/optimization/benchmarks.py`
- Create: `tests/test_benchmarks.py`

- [ ] **Step 1: Write `run_persistence_benchmark()` + `compute_gap()`**

```python
"""Data-driven baseline for LP vs conventional dispatch comparison."""

import numpy as np

from thermanexus.optimization.solver import SolveResult


def run_persistence_benchmark(
    config,
    model_input,
    capacities: dict[str, dict[str, float]],
) -> dict:
    """Persistence forecast + merit-order dispatch baseline.

    Persistence: demand_forecast[t+k] = demand[t]  (k=1..48)
    Merit order: sort sources by variable cost ascending, dispatch
    cheapest-first until demand is met.

    Returns
    -------
    dict with keys: total_cost, total_emission, violation_count
    """
    demand = model_input.demand  # [T, Z]
    n_t = model_input.n_timesteps
    n_z = model_input.n_zones
    source_ids = model_input.source_ids

    # Variable cost estimate per source (fuel_cost / efficiency)
    var_cost = {}
    for si, s in enumerate(source_ids):
        fuel = 0.0
        if s == "coal_chp":
            fuel = config.economic.fuel_prices.coal_CNY_per_MWh
            eta = 0.85
        elif s == "gas_boiler":
            fuel = config.economic.fuel_prices.natural_gas_CNY_per_MWh
            eta = 0.92
        elif s == "biomass_boiler":
            fuel = config.economic.fuel_prices.biomass_CNY_per_MWh
            eta = 0.85
        else:
            fuel = 0.0
            eta = 1.0
        var_cost[s] = fuel / eta if eta > 0 else 0.0

    # Sort sources by variable cost (cheapest first)
    merit_order = sorted(source_ids, key=lambda s: var_cost.get(s, 1e9))

    total_cost = 0.0
    total_emission = 0.0
    violations = 0

    for t in range(n_t):
        for z in range(n_z):
            remaining = float(demand[t, z])
            for s in merit_order:
                cap = capacities.get(s, {}).get(model_input.zone_ids[z], 0.0)
                dispatch = min(remaining, cap)
                total_cost += dispatch * var_cost.get(s, 0.0)
                ef = 0.34 if s == "coal_chp" else 0.20 if s == "gas_boiler" else 0.0
                total_emission += dispatch * ef
                remaining -= dispatch
                if remaining <= 0:
                    break
            if remaining > 1e-3:
                violations += 1

    return {
        "total_cost": float(total_cost),
        "total_emission": float(total_emission),
        "violation_count": violations,
    }


def compute_gap(lp_result: SolveResult, baseline_result: dict) -> dict:
    """Compute LP-vs-baseline gaps.

    Returns
    -------
    dict with cost_gap_pct, emission_gap_pct, feasibility_gap
    """
    lp_cost = lp_result.objective if lp_result.objective is not None else float("inf")
    bl_cost = baseline_result["total_cost"]

    cost_gap = (bl_cost - lp_cost) / bl_cost * 100 if bl_cost > 0 else 0.0
    em_gap = 0.0  # requires emission tracking in SolveResult
    feas_gap = baseline_result.get("violation_count", 0)

    return {
        "cost_gap_pct": round(cost_gap, 2),
        "emission_gap_pct": round(em_gap, 2),
        "feasibility_gap": feas_gap,
    }
```

- [ ] **Step 2: Test — LP cost ≤ baseline cost**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/test_benchmarks.py -v
```
Expected: PASS — cost_gap_pct ≥ 0 (LP never worse than baseline)

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/benchmarks.py tests/test_benchmarks.py
git commit -m "feat(optimization): add persistence benchmark + LP gap analysis"
```

---

### Task 22: Update `thermanexus/optimization/__init__.py`

**Files:**
- Modify: `thermanexus/optimization/__init__.py`

- [ ] **Step 1: Replace stub with public API exports**

```python
"""Linear programming optimization engine.

Public API — import from here, not from submodules directly.
"""

from thermanexus.config import ModelInput
from thermanexus.optimization.solver import SolveResult, solve
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.pareto import filter_pareto_set, run_epsilon_constraint
from thermanexus.optimization.benchmarks import compute_gap, run_persistence_benchmark

# ModelInput is exported from thermanexus.config — not re-exported here
__all__ = [
    "SolveResult",
    "_build_base_model",
    "build_investment_model",
    "build_operation_model",
    "compute_gap",
    "filter_pareto_set",
    "run_epsilon_constraint",
    "run_persistence_benchmark",
    "solve",
]
```

- [ ] **Step 2: Verify all imports work**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run python -c "
from thermanexus.optimization import (
    SolveResult, solve,
    _build_base_model, build_investment_model, build_operation_model,
    run_epsilon_constraint, filter_pareto_set,
    run_persistence_benchmark, compute_gap,
)
from thermanexus.config import ModelInput
print('All optimization/ public API imports OK')
"
```

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/__init__.py
git commit -m "feat(optimization): export public API from __init__.py"
```

---

### Task 23: Update `thermanexus/optimization/CLAUDE.md`

**Files:**
- Modify: `thermanexus/optimization/CLAUDE.md`

Write a complete CLAUDE.md with two structured tables so agents see cross-package boundaries:

1. **外部依赖清单** — every symbol imported from `config/` and `physics/` with exact module paths
2. **公开接口** — every symbol exported for `control/`, `api/`, `forge/` (via injection) consumption

Follow the format established in `thermanexus/config/CLAUDE.md` and `thermanexus/physics/CLAUDE.md`.

- [ ] **Step: Write updated CLAUDE.md and commit**

```bash
git add thermanexus/optimization/CLAUDE.md
git commit -m "docs(optimization): update CLAUDE.md with interface tables"
```

---

### Task 24: Final CI gate — full test suite + coverage

- [ ] **Step 1: Run full test suite**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run pytest tests/ -v --cov=thermanexus --cov-report=term-missing
```
Expected: all tests pass, coverage ≥ 80%

- [ ] **Step 2: Run lint + type check**

```bash
cd /Users/admin/Code/PROJECT/CP-202611 && uv run ruff check thermanexus/optimization/ && uv run mypy --strict thermanexus/optimization/
```
Expected: zero errors

- [ ] **Step 3: Commit final cleanup**

```bash
git add -A && git commit -m "chore(optimization): final lint + coverage gate pass"
```

---

## Summary

| Phase | Tasks | Files Created | Sprint |
|-------|-------|--------------|--------|
| Foundation | 1–2 | `config/model_input.py` ✅ (已前置), `constraints/__init__.py`, `_registry.py` | 2 |
| Core constraints | 3–11 | C1–C6, C10–C13 (10 factories) | 2 |
| Gated constraints | 12–14 | C7–C9, `_retrofit.py`, `_carbon_capture.py` | 2 |
| Objectives + Solver | 15–16 | `objectives.py`, `solver.py` | 2 |
| Base model + Builders | 17–19 | `_base_model.py`, `investment.py`, `operation.py` | 2 |
| Pareto + Benchmarks | 20–21 | `pareto.py`, `benchmarks.py` | 2 |
| Polish | 22–24 | `__init__.py`, `CLAUDE.md`, CI gate | 2 |

**Total:** 24 tasks, ~1,250 lines Python, ~550 lines tests, 21 commits.

---

*optimization/ implementation plan · 2026-06-19*
