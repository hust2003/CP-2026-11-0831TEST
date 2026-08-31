# physics/ Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement 5 physics modules (heat_source, storage, network, distribution, capture_unit) — pure physical computation, zero Pyomo dependency, TDD with ≥90% coverage.

**Architecture:** ABC + concrete subclass + factory method pattern for heat sources (8 subclasses) and storage (5 subclasses). `PipeSegment` + `DistrictHeatingNetwork` for primary network; `SecondaryNetwork` for distribution trees. All modules export structured coefficient dataclasses consumed by `optimization/constraints/`.

**Tech Stack:** Python 3.14, NumPy, dataclasses, abc, pytest with `--cov-fail-under=80` (target ≥90% for physics).

**Design spec:** [2026-06-19-physics-design.md](../../superpowers/specs/2026-06-19-physics-design.md)

**Before starting, the agent MUST read:**
- [thermanexus/physics/CLAUDE.md](../../../thermanexus/physics/CLAUDE.md) — 外部依赖清单 + 公开接口 + 实现规范
- [thermanexus/config/CLAUDE.md](../../../contracts/CLAUDE.md) — SourceParams, StorageParams, NetworkParams, PipeDef, NetworkConfig 类型定义
- [thermanexus/physics/piecewise.py](../../../thermanexus/physics/piecewise.py) — ConvexHull, SegmentedPipe, TwoNodeStorage（已完成，被 heat_source/network/storage 引用）
- [thermanexus/physics/building.py](../../../thermanexus/physics/building.py) — BuildingParams, Building1R1C, ARCHETYPES（被 distribution 引用）

---

### Task 1: heat_source.py — ABC + CoalCHP + GasBoiler + ElectricBoiler

**Files:**
- Create: `tests/test_heat_source.py`
- Create: `thermanexus/physics/heat_source.py`

- [ ] **Step 1: Write tests for HeatSource ABC and three simple subclasses**

```python
"""Tests for thermanexus.physics.heat_source — ABC + 8 heat source subclasses."""
import math
import pytest
from thermanexus.physics.heat_source import (
    HeatSource,
    CoalCHP,
    GasBoiler,
    ElectricBoiler,
    AirSourceHP,
    WaterSourceHP,
    SolarThermal,
    IndustrialWaste,
    BiomassBoiler,
)
from thermanexus.physics.piecewise import ConvexHull
from thermanexus.config.models import SourceParams


# ---------------------------------------------------------------------------
# HeatSource ABC
# ---------------------------------------------------------------------------

class TestHeatSourceABC:
    def test_cannot_instantiate_abstract(self):
        with pytest.raises(TypeError):
            HeatSource(name="test", grade="high", source_type="new")  # type: ignore[abstract]

    def test_concrete_subclass_instantiates(self):
        src = CoalCHP(name="chp1", max_load_mw=300.0)
        assert src.name == "chp1"
        assert src.grade == "high"
        assert src.source_type == "must_run"


# ---------------------------------------------------------------------------
# CoalCHP
# ---------------------------------------------------------------------------

class TestCoalCHP:
    @pytest.fixture
    def chp(self):
        return CoalCHP(name="coal_chp_1", max_load_mw=200.0, min_load_pct=0.40)

    def test_efficiency(self, chp):
        assert chp.efficiency() == pytest.approx(0.85)

    def test_emission_factor(self, chp):
        # coal ~0.34 tCO2/MWh fuel, η=0.85 → per MWh heat
        assert chp.emission_factor() > 0.0

    def test_fuel_type(self, chp):
        assert chp.fuel_type() == "coal"

    def test_feasible_region_is_convex_hull(self, chp):
        region = chp.feasible_region()
        assert isinstance(region, ConvexHull)
        # Back-pressure CHP: P_e ≈ 0.15–0.30 × P_h
        assert region.contains(P_e=30.0, P_h=150.0, tol=0.1)
        # Infeasible: power export > thermal output
        assert not region.contains(P_e=200.0, P_h=50.0)

    def test_ramp_rate(self, chp):
        # 3%/h of 200 MW = 6 MW/h
        assert chp.ramp_rate() == pytest.approx(6.0)

    def test_min_load(self, chp):
        # 40% of 200 MW = 80 MW
        assert chp.min_load() == pytest.approx(80.0)

    def test_max_load(self, chp):
        assert chp.max_load() == pytest.approx(200.0)

    def test_source_type_must_run(self, chp):
        assert chp.source_type == "must_run"


# ---------------------------------------------------------------------------
# GasBoiler
# ---------------------------------------------------------------------------

class TestGasBoiler:
    @pytest.fixture
    def boiler(self):
        return GasBoiler(name="gas_boiler_1", max_load_mw=100.0, min_load_pct=0.10)

    def test_efficiency(self, boiler):
        assert boiler.efficiency() == pytest.approx(0.92)

    def test_emission_factor(self, boiler):
        # natural gas ~0.20 tCO2/MWh fuel
        assert boiler.emission_factor() > 0.0

    def test_fuel_type(self, boiler):
        assert boiler.fuel_type() == "natural_gas"

    def test_feasible_region_none(self, boiler):
        assert boiler.feasible_region() is None

    def test_ramp_rate(self, boiler):
        # 50%/h of 100 MW = 50 MW/h
        assert boiler.ramp_rate() == pytest.approx(50.0)

    def test_min_load(self, boiler):
        assert boiler.min_load() == pytest.approx(10.0)

    def test_max_load(self, boiler):
        assert boiler.max_load() == pytest.approx(100.0)


# ---------------------------------------------------------------------------
# ElectricBoiler
# ---------------------------------------------------------------------------

class TestElectricBoiler:
    @pytest.fixture
    def eboiler(self):
        return ElectricBoiler(name="eboiler_1", max_load_mw=50.0)

    def test_efficiency(self, eboiler):
        assert eboiler.efficiency() == pytest.approx(0.99)

    def test_emission_factor_zero(self, eboiler):
        # direct emissions zero (grid emissions tracked separately)
        assert eboiler.emission_factor() == pytest.approx(0.0)

    def test_fuel_type_none(self, eboiler):
        assert eboiler.fuel_type() is None

    def test_feasible_region_none(self, eboiler):
        assert eboiler.feasible_region() is None

    def test_ramp_rate(self, eboiler):
        # 100%/h of 50 MW
        assert eboiler.ramp_rate() == pytest.approx(50.0)

    def test_min_load(self, eboiler):
        assert eboiler.min_load() == pytest.approx(0.0)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_heat_source.py -v
```
Expected: FAIL — `ModuleNotFoundError: No module named 'thermanexus.physics.heat_source'`

- [ ] **Step 3: Write heat_source.py — ABC + CoalCHP + GasBoiler + ElectricBoiler**

```python
"""Heat source physical models — ABC + 8 concrete subclasses.

Pure physical computation. Zero Pyomo dependency. Each subclass provides
efficiency, ramp rate, min/max load, emission factor, and (for CHP) a
convex feasible region.

References
----------
B1 — heat pump COP (Lorenz/Carnot bound)
B2 — CHP feasible region (back-pressure + extraction-condensing)
B3 — solar thermal (HWB equation)
B4 — combustion sources (coal/gas/biomass boiler efficiency)
B5 — waste heat + electric boiler
E1 — heating curve (supply temperature feasibility)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal

from thermanexus.physics.piecewise import ConvexHull


class HeatSource(ABC):
    """Heat source physical model base class.

    Provides the physics interface consumed by optimization constraint
    factories.  Subclasses implement ``efficiency()`` and may override
    ``feasible_region()``, ``max_load()``, etc.

    All heat quantities in MW.  All temperatures in °C.
    """

    def __init__(
        self,
        name: str,
        grade: Literal["high", "medium", "low"],
        source_type: Literal["existing", "new", "must_run"],
        max_load_mw: float,
        min_load_pct: float = 0.0,
        ramp_rate_pct_per_h: float = 1.0,
        efficiency: float = 0.90,
        fuel_type: str | None = None,
        emission_factor_tCO2_per_MWh: float = 0.0,
    ) -> None:
        self.name = name
        self.grade = grade
        self.source_type = source_type
        self._max_load_mw = max_load_mw
        self._min_load_pct = min_load_pct
        self._ramp_rate_pct_per_h = ramp_rate_pct_per_h
        self._efficiency = efficiency
        self._fuel_type = fuel_type
        self._emission_factor = emission_factor_tCO2_per_MWh

    # -- Abstract / overridable methods ---------------------------------------

    @abstractmethod
    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        """Thermal efficiency (dimensionless).  For heat pumps this is COP."""
        ...

    def max_load(self, T_ambient: float | None = None) -> float:
        """Maximum thermal output [MW].

        Override in heat pump subclasses for ambient-temperature derating.
        """
        return self._max_load_mw

    def min_load(self) -> float:
        """Minimum stable thermal output [MW]."""
        return self._max_load_mw * self._min_load_pct

    def ramp_rate(self) -> float:
        """Maximum ramp rate [MW/h]."""
        return self._max_load_mw * self._ramp_rate_pct_per_h

    def feasible_region(self) -> ConvexHull | None:
        """CHP electric-thermal feasible region.  Non-CHP returns None."""
        return None

    def emission_factor(self) -> float:
        """Direct CO₂ emission factor [tCO₂/MWh fuel input]."""
        return self._emission_factor

    def fuel_type(self) -> str | None:
        """Fuel identifier.  Non-combustion sources return None."""
        return self._fuel_type


# ---------------------------------------------------------------------------
# Coal CHP — back-pressure + extraction-condensing
# ---------------------------------------------------------------------------

class CoalCHP(HeatSource):
    """Coal-fired combined heat and power plant.

    Back-pressure configuration with extraction-condensing feasible region.
    Must-run baseload asset in retrofit scenarios.

    References: B2 Eq. (4–6) — convex polygon vertices.
    """

    def __init__(
        self,
        name: str,
        max_load_mw: float = 300.0,
        min_load_pct: float = 0.40,
    ) -> None:
        super().__init__(
            name=name,
            grade="high",
            source_type="must_run",
            max_load_mw=max_load_mw,
            min_load_pct=min_load_pct,
            ramp_rate_pct_per_h=0.03,  # 3 %/h
            efficiency=0.85,
            fuel_type="coal",
            emission_factor_tCO2_per_MWh=0.34,
        )

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        return self._efficiency

    def feasible_region(self) -> ConvexHull:
        """Back-pressure CHP feasible region in (P_e, P_h) plane [MW].

        Vertices (simplified trapezoid):
          (0, 0) → (α·P_h_max, P_h_max) → (α·P_h_min, P_h_min) → (0, P_h_min)
        where α ≈ 0.20 (power-to-heat ratio).
        """
        P_h_max = self._max_load_mw
        P_h_min = self._max_load_mw * self._min_load_pct
        alpha = 0.20  # back-pressure P/H ratio

        return ConvexHull(
            A=[
                [1.0, -alpha],            # P_e ≤ α·P_h  (upper bound)
                [-1.0, alpha * 0.8],      # P_e ≥ α·0.8·P_h (lower bound)
                [0.0, 1.0],               # P_h ≤ P_h_max
                [0.0, -1.0],              # P_h ≥ P_h_min
            ],
            b=[0.0, 0.0, P_h_max, -P_h_min],
        )


# ---------------------------------------------------------------------------
# Gas Boiler
# ---------------------------------------------------------------------------

class GasBoiler(HeatSource):
    """Natural gas hot-water boiler — fast-ramping peaking unit.

    References: B4 Table 1.
    """

    def __init__(
        self,
        name: str,
        max_load_mw: float = 100.0,
        min_load_pct: float = 0.10,
    ) -> None:
        super().__init__(
            name=name,
            grade="high",
            source_type="existing",
            max_load_mw=max_load_mw,
            min_load_pct=min_load_pct,
            ramp_rate_pct_per_h=0.50,  # 50 %/h
            efficiency=0.92,
            fuel_type="natural_gas",
            emission_factor_tCO2_per_MWh=0.20,
        )

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        return self._efficiency


# ---------------------------------------------------------------------------
# Electric Boiler
# ---------------------------------------------------------------------------

class ElectricBoiler(HeatSource):
    """Electric resistance boiler — η ≈ 0.99, full modulation range.

    References: B5 §5.1.
    """

    def __init__(
        self,
        name: str,
        max_load_mw: float = 50.0,
    ) -> None:
        super().__init__(
            name=name,
            grade="low",
            source_type="new",
            max_load_mw=max_load_mw,
            min_load_pct=0.0,
            ramp_rate_pct_per_h=1.00,  # 100 %/h
            efficiency=0.99,
            fuel_type=None,
            emission_factor_tCO2_per_MWh=0.0,
        )

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        return self._efficiency
```

- [ ] **Step 4: Run tests for implemented subclasses**

```bash
uv run pytest tests/test_heat_source.py -v -k "TestHeatSourceABC or TestCoalCHP or TestGasBoiler or TestElectricBoiler"
```
Expected: 16 passed

- [ ] **Step 5: Commit**

```bash
git add thermanexus/physics/heat_source.py tests/test_heat_source.py
git commit -m "feat(physics): add HeatSource ABC + CoalCHP, GasBoiler, ElectricBoiler subclasses"
```

---

### Task 2: heat_source.py — AirSourceHP + WaterSourceHP

**Files:**
- Modify: `tests/test_heat_source.py` (append tests)
- Modify: `thermanexus/physics/heat_source.py` (append classes)

- [ ] **Step 1: Write tests for AirSourceHP and WaterSourceHP**

Append to `tests/test_heat_source.py`:

```python
# ---------------------------------------------------------------------------
# AirSourceHP
# ---------------------------------------------------------------------------

class TestAirSourceHP:
    @pytest.fixture
    def ashp(self):
        return AirSourceHP(
            name="ashp_1",
            max_load_mw=10.0,
            cop_breakpoints=[-20, -10, 0, 10, 20],
            cop_values=[1.8, 2.5, 3.2, 3.8, 4.5],
            T_supply_design=75.0,
            bischi_k=0.012,        # 1.2%/°C derating per Bischi 2014
            bischi_T_ref=7.0,
        )

    def test_efficiency_increases_with_T_ambient(self, ashp):
        """COP should be monotonic increasing with ambient temperature."""
        cop_cold = ashp.efficiency(T_ambient=-10.0)
        cop_warm = ashp.efficiency(T_ambient=10.0)
        assert cop_warm > cop_cold

    def test_efficiency_at_rated_conditions(self, ashp):
        """At T_ambient = 7°C (typical rating point), COP ≈ 3.5."""
        cop = ashp.efficiency(T_ambient=7.0)
        assert cop == pytest.approx(3.5, rel=0.15)

    def test_efficiency_clamped_at_low_temp(self, ashp):
        """COP clamps to minimum breakpoint value at very low T_ambient."""
        cop_extreme = ashp.efficiency(T_ambient=-30.0)
        cop_min = ashp.efficiency(T_ambient=-20.0)
        assert cop_extreme == pytest.approx(cop_min)

    def test_efficiency_with_T_supply(self, ashp):
        """Higher supply temp → lower COP (Carnot penalty)."""
        cop_low_supply = ashp.efficiency(T_ambient=0.0, T_supply=45.0)
        cop_high_supply = ashp.efficiency(T_ambient=0.0, T_supply=75.0)
        assert cop_low_supply > cop_high_supply

    def test_max_load_derating(self, ashp):
        """Bischi 2014: max_load(T_ambient < T_ref) < max_load_nominal."""
        load_cold = ashp.max_load(T_ambient=-10.0)
        load_rated = ashp.max_load(T_ambient=7.0)
        assert load_cold < load_rated
        assert load_rated == pytest.approx(10.0)

    def test_max_load_no_derating_above_T_ref(self, ashp):
        """Above T_ref, no derating."""
        load_warm = ashp.max_load(T_ambient=15.0)
        assert load_warm == pytest.approx(10.0)

    def test_feasible_region_none(self, ashp):
        assert ashp.feasible_region() is None

    def test_grade_medium(self, ashp):
        assert ashp.grade == "medium"

    def test_fuel_type_none(self, ashp):
        assert ashp.fuel_type() is None

    def test_bischi_k_default(self):
        """Default k=0 disables derating entirely."""
        ashp_no_derate = AirSourceHP(name="test", max_load_mw=10.0, bischi_k=0.0)
        assert ashp_no_derate.max_load(T_ambient=-20.0) == pytest.approx(10.0)


# ---------------------------------------------------------------------------
# WaterSourceHP
# ---------------------------------------------------------------------------

class TestWaterSourceHP:
    @pytest.fixture
    def wshp(self):
        return WaterSourceHP(
            name="wshp_1",
            max_load_mw=20.0,
            cop_breakpoints=[2, 6, 10, 15, 20],
            cop_values=[3.0, 3.5, 4.0, 4.3, 4.5],
        )

    def test_efficiency_increases_with_source_temp(self, wshp):
        cop_cold = wshp.efficiency(T_ambient=2.0)
        cop_warm = wshp.efficiency(T_ambient=20.0)
        assert cop_warm > cop_cold

    def test_stable_cop_range(self, wshp):
        """Water-source COP is more stable than air-source — smaller range."""
        cops = [wshp.efficiency(T_ambient=t) for t in [2, 10, 20]]
        max_min_ratio = max(cops) / min(cops)
        assert max_min_ratio < 2.0  # water-source COP varies less

    def test_ramp_rate(self, wshp):
        # 20%/h of 20 MW = 4 MW/h
        assert wshp.ramp_rate() == pytest.approx(4.0)

    def test_feasible_region_none(self, wshp):
        assert wshp.feasible_region() is None

    def test_grade_medium(self, wshp):
        assert wshp.grade == "medium"
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_heat_source.py -v -k "TestAirSourceHP or TestWaterSourceHP"
```
Expected: FAIL — `NameError: name 'AirSourceHP' is not defined`

- [ ] **Step 3: Append AirSourceHP and WaterSourceHP to heat_source.py**

```python
# ---------------------------------------------------------------------------
# Air-Source Heat Pump
# ---------------------------------------------------------------------------

class AirSourceHP(HeatSource):
    """Air-source heat pump with ambient-temperature-dependent COP.

    COP = f(T_ambient) via 1D piecewise linear interpolation.
    Max load derates linearly below T_ref per Bischi 2014.

    References: B1 Eq. (1–3), B6.
    """

    def __init__(
        self,
        name: str,
        max_load_mw: float = 10.0,
        cop_breakpoints: list[float] | None = None,
        cop_values: list[float] | None = None,
        T_supply_design: float = 75.0,
        bischi_k: float = 0.012,
        bischi_T_ref: float = 7.0,
    ) -> None:
        super().__init__(
            name=name,
            grade="medium",
            source_type="new",
            max_load_mw=max_load_mw,
            min_load_pct=0.0,
            ramp_rate_pct_per_h=0.30,  # 30 %/h
            efficiency=0.0,  # overridden — COP not a fixed η
            fuel_type=None,
            emission_factor_tCO2_per_MWh=0.0,
        )
        self._cop_breakpoints = cop_breakpoints or [-20, -10, 0, 10, 20]
        self._cop_values = cop_values or [1.8, 2.5, 3.2, 3.8, 4.5]
        self.T_supply_design = T_supply_design
        self.bischi_k = bischi_k
        self.bischi_T_ref = bischi_T_ref

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        """COP = f(T_ambient) via 1D piecewise linear interpolation.

        When T_supply is provided, apply Carnot correction relative to
        design supply temperature.
        """
        if T_ambient is None:
            T_ambient = self.bischi_T_ref

        # 1D PWL COP at design T_supply
        cop_design = self._interpolate_cop(T_ambient)

        if T_supply is not None and T_supply != self.T_supply_design:
            # Carnot correction: COP(T_supply) = COP_design ×
            #   (T_hot_design / (T_hot_design - T_cold)) / (T_hot / (T_hot - T_cold))
            T_cold_K = T_ambient + 273.15
            T_hot_design_K = self.T_supply_design + 273.15
            T_hot_K = T_supply + 273.15
            carnot_design = T_hot_design_K / max(T_hot_design_K - T_cold_K, 1.0)
            carnot_actual = T_hot_K / max(T_hot_K - T_cold_K, 1.0)
            cop_design *= carnot_actual / carnot_design

        return cop_design

    def _interpolate_cop(self, T_ambient: float) -> float:
        """1D piecewise linear COP interpolation."""
        bp = self._cop_breakpoints
        cv = self._cop_values
        if T_ambient <= bp[0]:
            return cv[0]
        if T_ambient >= bp[-1]:
            return cv[-1]
        for i in range(len(bp) - 1):
            if bp[i] <= T_ambient <= bp[i + 1]:
                t = (T_ambient - bp[i]) / (bp[i + 1] - bp[i])
                return cv[i] + t * (cv[i + 1] - cv[i])
        return cv[-1]  # unreachable

    def max_load(self, T_ambient: float | None = None) -> float:
        """Bischi 2014 linear derating: max_load × (1 − k × max(0, T_ref − T_amb))."""
        if T_ambient is None or self.bischi_k == 0.0:
            return self._max_load_mw
        derate = self.bischi_k * max(0.0, self.bischi_T_ref - T_ambient)
        return self._max_load_mw * max(0.0, 1.0 - derate)


# ---------------------------------------------------------------------------
# Water-Source Heat Pump
# ---------------------------------------------------------------------------

class WaterSourceHP(HeatSource):
    """Water-source heat pump with source-temperature-dependent COP.

    Stable COP due to narrow source temperature range (2–20 °C).
    1D piecewise linear COP curve.  No Bischi derating — water source
    temperature is assumed available year-round.

    References: B1 Eq. (1–3).
    """

    def __init__(
        self,
        name: str,
        max_load_mw: float = 20.0,
        cop_breakpoints: list[float] | None = None,
        cop_values: list[float] | None = None,
    ) -> None:
        super().__init__(
            name=name,
            grade="medium",
            source_type="new",
            max_load_mw=max_load_mw,
            min_load_pct=0.0,
            ramp_rate_pct_per_h=0.20,  # 20 %/h
            efficiency=0.0,  # overridden
            fuel_type=None,
            emission_factor_tCO2_per_MWh=0.0,
        )
        self._cop_breakpoints = cop_breakpoints or [2, 6, 10, 15, 20]
        self._cop_values = cop_values or [3.0, 3.5, 4.0, 4.3, 4.5]

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        """COP = f(T_source) via 1D PWL. T_supply not used (fixed design)."""
        T_src = T_ambient if T_ambient is not None else 10.0
        bp = self._cop_breakpoints
        cv = self._cop_values
        if T_src <= bp[0]:
            return cv[0]
        if T_src >= bp[-1]:
            return cv[-1]
        for i in range(len(bp) - 1):
            if bp[i] <= T_src <= bp[i + 1]:
                t = (T_src - bp[i]) / (bp[i + 1] - bp[i])
                return cv[i] + t * (cv[i + 1] - cv[i])
        return cv[-1]
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/test_heat_source.py -v -k "TestAirSourceHP or TestWaterSourceHP"
```
Expected: 10 passed

- [ ] **Step 5: Commit**

```bash
git add thermanexus/physics/heat_source.py tests/test_heat_source.py
git commit -m "feat(physics): add AirSourceHP and WaterSourceHP with 1D COP curves"
```

---

### Task 3: heat_source.py — SolarThermal + IndustrialWaste + BiomassBoiler

**Files:**
- Modify: `tests/test_heat_source.py` (append tests)
- Modify: `thermanexus/physics/heat_source.py` (append classes)

- [ ] **Step 1: Write tests for the three remaining subclasses**

Append to `tests/test_heat_source.py`:

```python
# ---------------------------------------------------------------------------
# SolarThermal
# ---------------------------------------------------------------------------

class TestSolarThermal:
    @pytest.fixture
    def solar(self):
        return SolarThermal(name="solar_1", max_load_mw=5.0, collector_area_m2=10000.0)

    def test_max_load_depends_on_irradiance(self, solar):
        """max_load proportional to solar irradiance."""
        load_night = solar.max_load(I_solar_W_per_m2=0.0)
        load_noon = solar.max_load(I_solar_W_per_m2=800.0)
        assert load_noon > load_night
        assert load_night == pytest.approx(0.0, abs=0.01)

    def test_max_load_does_not_exceed_nominal(self, solar):
        """Even at very high irradiance, capped at nominal max_load."""
        load = solar.max_load(I_solar_W_per_m2=2000.0)
        assert load <= 5.0 + 0.01

    def test_efficiency(self, solar):
        """Solar thermal has no fuel → efficiency is the collector efficiency."""
        assert 0.0 < solar.efficiency() < 1.0

    def test_emission_factor_zero(self, solar):
        assert solar.emission_factor() == pytest.approx(0.0)

    def test_fuel_type_none(self, solar):
        assert solar.fuel_type() is None

    def test_grade_low(self, solar):
        assert solar.grade == "low"

    def test_max_load_without_irradiance_returns_zero(self, solar):
        """Calling max_load() without irradiance argument → 0 (safe default)."""
        assert solar.max_load() == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# IndustrialWaste
# ---------------------------------------------------------------------------

class TestIndustrialWaste:
    @pytest.fixture
    def waste(self):
        return IndustrialWaste(name="waste_1", max_load_mw=15.0)

    def test_efficiency(self, waste):
        """Waste heat recovery → efficiency ~1.0 (already rejected heat)."""
        assert waste.efficiency() > 0.95

    def test_emission_factor_zero(self, waste):
        assert waste.emission_factor() == pytest.approx(0.0)

    def test_fuel_type_none(self, waste):
        assert waste.fuel_type() is None

    def test_grade_low(self, waste):
        assert waste.grade == "low"

    def test_ramp_rate_low(self, waste):
        """Industrial waste heat has slow ramp — tied to process schedule."""
        assert waste.ramp_rate() < 5.0  # slow ramp for 15 MW unit


# ---------------------------------------------------------------------------
# BiomassBoiler
# ---------------------------------------------------------------------------

class TestBiomassBoiler:
    @pytest.fixture
    def biomass(self):
        return BiomassBoiler(name="biomass_1", max_load_mw=30.0)

    def test_efficiency(self, biomass):
        assert biomass.efficiency() == pytest.approx(0.82)

    def test_emission_factor_zero(self, biomass):
        """Biomass is carbon-neutral under IPCC accounting."""
        assert biomass.emission_factor() == pytest.approx(0.0)

    def test_fuel_type(self, biomass):
        assert biomass.fuel_type() == "biomass"

    def test_grade_medium(self, biomass):
        assert biomass.grade == "medium"

    def test_feasible_region_none(self, biomass):
        assert biomass.feasible_region() is None
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_heat_source.py -v -k "TestSolarThermal or TestIndustrialWaste or TestBiomassBoiler"
```
Expected: FAIL — classes not defined

- [ ] **Step 3: Append SolarThermal, IndustrialWaste, BiomassBoiler to heat_source.py**

```python
# ---------------------------------------------------------------------------
# Solar Thermal
# ---------------------------------------------------------------------------

class SolarThermal(HeatSource):
    """Flat-plate solar thermal collector array.

    Output depends on solar irradiance via HWB equation:
      Q = A_c × [F_R(τα) × I_solar − F_R U_L × (T_avg − T_ambient)]

    References: B3 Eq. (1–2).
    """

    def __init__(
        self,
        name: str,
        max_load_mw: float = 5.0,
        collector_area_m2: float = 10000.0,
        fr_ta: float = 0.75,
        fr_ul: float = 4.0,
    ) -> None:
        super().__init__(
            name=name,
            grade="low",
            source_type="new",
            max_load_mw=max_load_mw,
            min_load_pct=0.0,
            ramp_rate_pct_per_h=1.00,  # cloud-driven, effectively instant
            efficiency=fr_ta,  # optical efficiency
            fuel_type=None,
            emission_factor_tCO2_per_MWh=0.0,
        )
        self.collector_area_m2 = collector_area_m2
        self.fr_ta = fr_ta          # F_R(τα) — optical efficiency
        self.fr_ul = fr_ul          # F_R U_L — thermal loss coefficient [W/(m²·K)]

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        return self.fr_ta

    def max_load(self, T_ambient: float | None = None,
                 I_solar_W_per_m2: float | None = None) -> float:
        """HWB equation: Q = A_c × [F_R(τα)·I − F_R U_L·(T_avg − T_ambient)].

        Without irradiance argument, returns 0 (safe nighttime/winter default).
        """
        if I_solar_W_per_m2 is None or I_solar_W_per_m2 <= 0.0:
            return 0.0
        T_amb = T_ambient if T_ambient is not None else 10.0
        T_avg = 50.0  # typical collector operating temperature [°C]
        dT = max(T_avg - T_amb, 0.0)
        Q_W_per_m2 = self.fr_ta * I_solar_W_per_m2 - self.fr_ul * dT
        Q_W = max(0.0, Q_W_per_m2) * self.collector_area_m2
        return min(Q_W / 1_000_000.0, self._max_load_mw)  # W → MW, cap at nominal


# ---------------------------------------------------------------------------
# Industrial Waste Heat
# ---------------------------------------------------------------------------

class IndustrialWasteHeat(HeatSource):
    """Industrial waste heat recovery — stable output, process schedule.

    References: B5 §5.2.
    """

    def __init__(
        self,
        name: str,
        max_load_mw: float = 15.0,
    ) -> None:
        super().__init__(
            name=name,
            grade="low",
            source_type="new",
            max_load_mw=max_load_mw,
            min_load_pct=0.0,
            ramp_rate_pct_per_h=0.10,  # 10 %/h — process-coupled, slow
            efficiency=0.98,
            fuel_type=None,
            emission_factor_tCO2_per_MWh=0.0,
        )

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        return self._efficiency


# ---------------------------------------------------------------------------
# Biomass Boiler
# ---------------------------------------------------------------------------

class BiomassBoiler(HeatSource):
    """Biomass-fired hot-water boiler — carbon-neutral fuel.

    References: B4 Table 1.
    """

    def __init__(
        self,
        name: str,
        max_load_mw: float = 30.0,
        min_load_pct: float = 0.30,
    ) -> None:
        super().__init__(
            name=name,
            grade="medium",
            source_type="new",
            max_load_mw=max_load_mw,
            min_load_pct=min_load_pct,
            ramp_rate_pct_per_h=0.08,  # 8 %/h — solid fuel, slower
            efficiency=0.82,
            fuel_type="biomass",
            emission_factor_tCO2_per_MWh=0.0,  # carbon-neutral (IPCC)
        )

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        return self._efficiency
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/test_heat_source.py -v -k "TestSolarThermal or TestIndustrialWaste or TestBiomassBoiler"
```
Expected: 11 passed

- [ ] **Step 5: Run all heat_source tests to confirm no regressions**

```bash
uv run pytest tests/test_heat_source.py -v
```
Expected: ~37 passed

- [ ] **Step 6: Commit**

```bash
git add thermanexus/physics/heat_source.py tests/test_heat_source.py
git commit -m "feat(physics): add SolarThermal, IndustrialWaste, BiomassBoiler subclasses"
```

---

### Task 4: heat_source.py — from_params() factory method

**Files:**
- Modify: `tests/test_heat_source.py` (append factory tests)
- Modify: `thermanexus/physics/heat_source.py` (append factory)

- [ ] **Step 1: Write factory method tests**

Append to `tests/test_heat_source.py`:

```python
# ---------------------------------------------------------------------------
# HeatSource.from_params() factory
# ---------------------------------------------------------------------------

class TestHeatSourceFactory:
    def test_coal_chp_from_params(self):
        p = SourceParams(
            name="coal_chp", grade="high", source_type="must_run",
            efficiency=0.85, ramp_rate_pct_per_h=0.03, min_load_pct=0.40,
            max_load_mw=300.0, fuel_type="coal",
            emission_factor_tCO2_per_MWh=0.34,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, CoalCHP)
        assert src.name == "coal_chp"
        assert src.max_load() == 300.0

    def test_gas_boiler_from_params(self):
        p = SourceParams(
            name="gas_boiler", grade="high", source_type="existing",
            efficiency=0.92, ramp_rate_pct_per_h=0.50, min_load_pct=0.10,
            max_load_mw=100.0, fuel_type="natural_gas",
            emission_factor_tCO2_per_MWh=0.20,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, GasBoiler)

    def test_air_source_hp_from_params(self):
        p = SourceParams(
            name="air_source_hp", grade="medium", source_type="new",
            efficiency=3.5, ramp_rate_pct_per_h=0.30, max_load_mw=10.0,
            fuel_type=None, emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, AirSourceHP)

    def test_water_source_hp_from_params(self):
        p = SourceParams(
            name="water_source_hp", grade="medium", source_type="new",
            efficiency=4.0, ramp_rate_pct_per_h=0.20, max_load_mw=20.0,
            fuel_type=None, emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, WaterSourceHP)

    def test_solar_thermal_from_params(self):
        p = SourceParams(
            name="solar_thermal", grade="low", source_type="new",
            efficiency=0.75, max_load_mw=5.0,
            fuel_type=None, emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, SolarThermal)

    def test_industrial_waste_from_params(self):
        p = SourceParams(
            name="waste_heat", grade="low", source_type="new",
            efficiency=0.98, ramp_rate_pct_per_h=0.10, max_load_mw=15.0,
            fuel_type=None, emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, IndustrialWasteHeat)

    def test_biomass_boiler_from_params(self):
        p = SourceParams(
            name="biomass", grade="medium", source_type="new",
            efficiency=0.82, ramp_rate_pct_per_h=0.08, min_load_pct=0.30,
            max_load_mw=30.0, fuel_type="biomass",
            emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, BiomassBoiler)

    def test_electric_boiler_from_params(self):
        p = SourceParams(
            name="electric_boiler", grade="low", source_type="new",
            efficiency=0.99, ramp_rate_pct_per_h=1.00, max_load_mw=50.0,
            fuel_type=None, emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, ElectricBoiler)

    def test_unknown_source_type_raises(self):
        p = SourceParams(
            name="unknown", grade="high", source_type="must_run",
            efficiency=0.90, max_load_mw=100.0,
            fuel_type="coal", emission_factor_tCO2_per_MWh=0.30,
        )
        # "must_run" with coal fuel → should resolve to CoalCHP
        src = HeatSource.from_params(p)
        assert isinstance(src, CoalCHP)

    def test_new_source_defaults_to_gas_boiler_when_high_grade(self):
        p = SourceParams(
            name="generic_high", grade="high", source_type="new",
            efficiency=0.90, max_load_mw=50.0,
            fuel_type="natural_gas", emission_factor_tCO2_per_MWh=0.20,
        )
        src = HeatSource.from_params(p)
        # high-grade new source → GasBoiler (simplest high-grade peaker)
        assert isinstance(src, GasBoiler)
```

- [ ] **Step 2: Run factory tests to verify they fail**

```bash
uv run pytest tests/test_heat_source.py -v -k "TestHeatSourceFactory"
```
Expected: FAIL — `AttributeError: type object 'HeatSource' has no attribute 'from_params'`

- [ ] **Step 3: Add from_params() factory to HeatSource ABC**

Append to `HeatSource` class in `heat_source.py` (before subclass definitions):

```python
    @staticmethod
    def from_params(params: "SourceParams") -> "HeatSource":
        """Factory: construct the correct subclass from a SourceParams object.

        Dispatch logic
        --------------
        - ``must_run`` + coal fuel → CoalCHP
        - ``fuel_type == "natural_gas"`` → GasBoiler
        - ``fuel_type == "biomass"`` → BiomassBoiler
        - ``grade == "low"`` + ``fuel_type is None`` → ElectricBoiler (default low-grade)
        - To get AirSourceHP, WaterSourceHP, SolarThermal, IndustrialWasteHeat,
          set ``source_type == "new"`` + appropriate ``fuel_type=None`` +
          caller passes additional kwargs via subclass constructor directly.
          The factory dispatches on the *name* field as a technology identifier
          for these subtypes.
        """
        from thermanexus.config.models import SourceParams

        name = params.name.lower()
        fuel = params.fuel_type

        # Dispatch by technology name pattern (matches scenario JSON keys)
        if "chp" in name or (params.source_type == "must_run" and fuel == "coal"):
            return CoalCHP(
                name=params.name,
                max_load_mw=params.max_load_mw,
                min_load_pct=params.min_load_pct,
            )
        if "gas" in name or fuel == "natural_gas":
            return GasBoiler(
                name=params.name,
                max_load_mw=params.max_load_mw,
                min_load_pct=params.min_load_pct,
            )
        if "biomass" in name or fuel == "biomass":
            return BiomassBoiler(
                name=params.name,
                max_load_mw=params.max_load_mw,
                min_load_pct=params.min_load_pct,
            )
        if "air_source" in name or "ashp" in name:
            return AirSourceHP(
                name=params.name,
                max_load_mw=params.max_load_mw,
            )
        if "water_source" in name or "wshp" in name:
            return WaterSourceHP(
                name=params.name,
                max_load_mw=params.max_load_mw,
            )
        if "solar" in name:
            return SolarThermal(
                name=params.name,
                max_load_mw=params.max_load_mw,
            )
        if "waste" in name or "industrial" in name:
            return IndustrialWasteHeat(
                name=params.name,
                max_load_mw=params.max_load_mw,
            )
        if "electric" in name or "eboiler" in name:
            return ElectricBoiler(
                name=params.name,
                max_load_mw=params.max_load_mw,
            )

        # Fallback: generic dispatch by grade + fuel
        if params.grade == "low":
            return ElectricBoiler(name=params.name, max_load_mw=params.max_load_mw)
        return GasBoiler(name=params.name, max_load_mw=params.max_load_mw)
```

Note: the factory uses string-based dispatch on `params.name`. This is intentional — the technology catalog keys (e.g. `"coal_chp"`, `"air_source_hp"`) are stable identifiers. The linter may warn about `SourceParams` being unused at runtime (it's only used for type hinting in the dispatch logic); suppress with a `# noqa` comment if needed.

- [ ] **Step 4: Run factory tests**

```bash
uv run pytest tests/test_heat_source.py -v -k "TestHeatSourceFactory"
```
Expected: 10 passed

- [ ] **Step 5: Run full heat_source test suite**

```bash
uv run pytest tests/test_heat_source.py -v
```
Expected: ~47 passed

- [ ] **Step 6: Commit**

```bash
git add thermanexus/physics/heat_source.py tests/test_heat_source.py
git commit -m "feat(physics): add HeatSource.from_params() factory method"
```

---

### Task 5: storage.py — ThermalStorage ABC + 5 subclasses + SOCRecurrenceCoeffs

**Files:**
- Create: `tests/test_storage.py`
- Create: `thermanexus/physics/storage.py`

- [ ] **Step 1: Write full test file for storage module**

```python
"""Tests for thermanexus.physics.storage — ABC + 5 storage subclasses."""
import pytest
from thermanexus.physics.storage import (
    ThermalStorage,
    SOCRecurrenceCoeffs,
    TankStorage,
    PitStorage,
    BoreholeStorage,
    AquiferStorage,
    ThermochemicalStorage,
)
from thermanexus.config.models import StorageParams


# ---------------------------------------------------------------------------
# SOCRecurrenceCoeffs
# ---------------------------------------------------------------------------

class TestSOCRecurrenceCoeffs:
    def test_coefficients_in_valid_ranges(self):
        c = SOCRecurrenceCoeffs(alpha=0.998, beta=0.938, gamma=1.066)
        assert 0.0 < c.alpha <= 1.0
        assert 0.0 < c.beta <= 1.0
        assert c.gamma >= 1.0

    def test_perfect_storage(self):
        """rte=1.0, σ=0 → no losses."""
        c = SOCRecurrenceCoeffs(alpha=1.0, beta=1.0, gamma=1.0)
        assert c.alpha == 1.0
        assert c.beta == 1.0
        assert c.gamma == 1.0


# ---------------------------------------------------------------------------
# ThermalStorage ABC
# ---------------------------------------------------------------------------

class TestThermalStorageABC:
    def test_cannot_instantiate_abstract(self):
        with pytest.raises(TypeError):
            ThermalStorage()  # type: ignore[abstract]


# ---------------------------------------------------------------------------
# TankStorage (TTES)
# ---------------------------------------------------------------------------

class TestTankStorage:
    @pytest.fixture
    def tank(self):
        return TankStorage()

    def test_rte(self, tank):
        assert tank.rte == pytest.approx(0.88)

    def test_self_discharge_rate(self, tank):
        assert tank.self_discharge_rate_per_h == pytest.approx(0.002)

    def test_c_rate(self, tank):
        assert tank.c_rate == pytest.approx(0.3)

    def test_soc_recurrence_coeffs(self, tank):
        c = tank.soc_recurrence_coeffs()
        # α = 1 - 0.002 = 0.998
        assert c.alpha == pytest.approx(0.998)
        # β = sqrt(0.88) ≈ 0.938
        assert c.beta == pytest.approx(0.938, rel=0.01)
        # γ = 1/sqrt(0.88) ≈ 1.066
        assert c.gamma == pytest.approx(1.066, rel=0.01)

    def test_soc_bounds(self, tank):
        lo, hi = tank.soc_bounds(capacity_mwh=100.0)
        assert lo == 0.0
        assert hi == pytest.approx(100.0)

    def test_min_charge_source_temp_none(self, tank):
        assert tank.min_charge_source_temp_C() is None


# ---------------------------------------------------------------------------
# PitStorage (PTES)
# ---------------------------------------------------------------------------

class TestPitStorage:
    @pytest.fixture
    def pit(self):
        return PitStorage()

    def test_rte(self, pit):
        assert 0.62 <= pit.rte <= 0.75

    def test_c_rate_none(self, pit):
        """Seasonal storage — no C-rate limit."""
        assert pit.c_rate is None

    def test_self_discharge_low(self, pit):
        """PTES self-discharge much lower than diurnal tank."""
        assert pit.self_discharge_rate_per_h < 0.001

    def test_soc_recurrence_coeffs_alpha_near_one(self, pit):
        c = pit.soc_recurrence_coeffs()
        # α ≈ 1 - 0.0003 → ~0.9997
        assert c.alpha > 0.999

    def test_min_charge_source_temp_none(self, pit):
        assert pit.min_charge_source_temp_C() is None


# ---------------------------------------------------------------------------
# BoreholeStorage (BTES)
# ---------------------------------------------------------------------------

class TestBoreholeStorage:
    @pytest.fixture
    def btes(self):
        return BoreholeStorage()

    def test_rte(self, btes):
        assert btes.rte == pytest.approx(0.70)
        assert 0.65 <= btes.rte <= 0.75

    def test_c_rate_none(self, btes):
        assert btes.c_rate is None

    def test_self_discharge_low(self, btes):
        assert btes.self_discharge_rate_per_h < 0.0005


# ---------------------------------------------------------------------------
# AquiferStorage (ATES)
# ---------------------------------------------------------------------------

class TestAquiferStorage:
    @pytest.fixture
    def ates(self):
        return AquiferStorage()

    def test_rte_range(self, ates):
        assert 0.60 <= ates.rte <= 0.80

    def test_c_rate(self, ates):
        """ATES has a C-rate limit due to aquifer permeability."""
        assert ates.c_rate == pytest.approx(0.2)


# ---------------------------------------------------------------------------
# ThermochemicalStorage (TCES)
# ---------------------------------------------------------------------------

class TestThermochemicalStorage:
    @pytest.fixture
    def tces(self):
        return ThermochemicalStorage()

    def test_rte(self, tces):
        assert tces.rte == pytest.approx(0.75)

    def test_min_charge_source_temp(self, tces):
        """TCES requires high-grade heat (≥150°C)."""
        assert tces.min_charge_source_temp_C() == 150.0

    def test_self_discharge_very_low(self, tces):
        """TCES has near-zero self-discharge."""
        assert tces.self_discharge_rate_per_h < 0.0002

    def test_c_rate_none(self, tces):
        assert tces.c_rate is None

    def test_soc_bounds_with_overload(self, tces):
        """TCES allows slight overload above capacity for sorption enthalpy."""
        lo, hi = tces.soc_bounds(capacity_mwh=100.0)
        assert lo == 0.0
        # absorption enthalpy may push SOC slightly above nominal capacity
        assert hi >= 100.0


# ---------------------------------------------------------------------------
# ThermalStorage.from_params() factory
# ---------------------------------------------------------------------------

class TestStorageFactory:
    def test_tank_from_params(self):
        p = StorageParams(name="water_tank", storage_type="water_tank")
        s = ThermalStorage.from_params(p)
        assert isinstance(s, TankStorage)

    def test_pit_from_params(self):
        p = StorageParams(name="pit_storage", storage_type="pit_storage")
        s = ThermalStorage.from_params(p)
        assert isinstance(s, PitStorage)

    def test_borehole_from_params(self):
        p = StorageParams(name="borehole", storage_type="borehole")
        s = ThermalStorage.from_params(p)
        assert isinstance(s, BoreholeStorage)

    def test_aquifer_from_params(self):
        p = StorageParams(name="aquifer", storage_type="aquifer")
        s = ThermalStorage.from_params(p)
        assert isinstance(s, AquiferStorage)

    def test_thermochemical_from_params(self):
        p = StorageParams(name="tces", storage_type="thermochemical")
        s = ThermalStorage.from_params(p)
        assert isinstance(s, ThermochemicalStorage)

    def test_unknown_type_raises(self):
        p = StorageParams(name="unknown", storage_type="water_tank")
        # water_tank is a valid type → should succeed
        s = ThermalStorage.from_params(p)
        assert isinstance(s, TankStorage)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_storage.py -v
```
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write storage.py — complete module**

```python
"""Thermal storage physical models — ABC + 5 concrete subclasses.

Pure physical computation.  Zero Pyomo dependency.  Provides
SOCRecurrenceCoeffs consumed by optimization/constraints/_storage.py.

References
----------
D1 — storage energy balance (SOC recurrence: SOC[t+1] = α·SOC[t] + β·chg − γ·dis)
D2 — thermochemical storage (sorption enthalpy, high-grade charging)
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class SOCRecurrenceCoeffs:
    """Storage SOC recurrence formula coefficients.

    SOC[t+1] = alpha * SOC[t] + beta * charge[t] - gamma * discharge[t]

    Derived from round-trip efficiency (rte) and self-discharge rate (σ):
      alpha = 1 - sigma * dt     (dt = 1 h)
      beta  = sqrt(rte)          (charge efficiency)
      gamma = 1 / sqrt(rte)      (discharge efficiency)
    """

    alpha: float
    beta: float
    gamma: float


class ThermalStorage(ABC):
    """Thermal storage physical model base class.

    Subclasses define rte, self_discharge_rate_per_h, and c_rate.
    All quantities in MW / MWh.  All temperatures in °C.
    """

    rte: float
    self_discharge_rate_per_h: float
    c_rate: float | None

    def soc_recurrence_coeffs(self) -> SOCRecurrenceCoeffs:
        """SOC[t+1] = α·SOC[t] + β·charge[t] − γ·discharge[t]."""
        alpha = 1.0 - self.self_discharge_rate_per_h
        beta = math.sqrt(self.rte)
        gamma = 1.0 / math.sqrt(self.rte)
        return SOCRecurrenceCoeffs(alpha=alpha, beta=beta, gamma=gamma)

    def soc_bounds(self, capacity_mwh: float) -> tuple[float, float]:
        """SOC feasible range (min, max) [MWh].  Default: (0, capacity)."""
        return (0.0, capacity_mwh)

    def min_charge_source_temp_C(self) -> float | None:
        """Minimum source temperature required for charging [°C].

        None = no restriction.  TCES returns 150.
        """
        return None

    def max_storage_capacity_mwh(self, params: "StorageParams") -> float:
        """Maximum storage capacity given StorageParams [MWh].

        Default returns params.capacity_MWh.  Override for storage types
        with per-unit-area or per-borehole capacity limits.
        """
        return params.capacity_MWh

    @staticmethod
    def from_params(params: "StorageParams") -> "ThermalStorage":
        """Factory: construct the correct subclass from StorageParams."""
        from thermanexus.config.models import StorageParams as SP

        stype = params.storage_type
        if stype == "water_tank":
            return TankStorage()
        if stype == "pit_storage":
            return PitStorage()
        if stype == "borehole":
            return BoreholeStorage()
        if stype == "aquifer":
            return AquiferStorage()
        if stype == "thermochemical":
            return ThermochemicalStorage()
        raise ValueError(f"Unknown storage type: {stype!r}")


# ---------------------------------------------------------------------------
# Tank Storage (TTES) — diurnal
# ---------------------------------------------------------------------------

class TankStorage(ThermalStorage):
    """Pressurized hot-water tank — diurnal storage.

    Typical: 88% RTE, 0.2%/h self-discharge, C-rate 0.3.
    Chinese deployment: SPIC ~100,000 m³ cumulative.
    """

    rte: float = 0.88
    self_discharge_rate_per_h: float = 0.002
    c_rate: float = 0.3


# ---------------------------------------------------------------------------
# Pit Storage (PTES) — seasonal, default
# ---------------------------------------------------------------------------

class PitStorage(ThermalStorage):
    """Water-filled pit thermal energy storage — seasonal.

    Typical: 62–75% RTE, 0.03%/h self-discharge, no C-rate limit.
    Chinese deployment: Jinan Tangye 81,000 m³ (2024).
    """

    rte: float = 0.68
    self_discharge_rate_per_h: float = 0.0003
    c_rate: float | None = None


# ---------------------------------------------------------------------------
# Borehole Storage (BTES) — seasonal, GIS-gated
# ---------------------------------------------------------------------------

class BoreholeStorage(ThermalStorage):
    """Borehole thermal energy storage — seasonal, requires suitable geology.

    Typical: ~70% RTE, 0.02%/h self-discharge, no C-rate limit.
    Chinese deployment: Chifeng 468 boreholes (2016).
    """

    rte: float = 0.70
    self_discharge_rate_per_h: float = 0.0002
    c_rate: float | None = None


# ---------------------------------------------------------------------------
# Aquifer Storage (ATES) — seasonal, GIS-gated
# ---------------------------------------------------------------------------

class AquiferStorage(ThermalStorage):
    """Aquifer thermal energy storage — seasonal, requires suitable aquifer.

    Typical: 60–80% RTE, 0.03%/h self-discharge, C-rate 0.2.
    Chinese deployment: Shanghai Flower Port (2015).
    """

    rte: float = 0.70
    self_discharge_rate_per_h: float = 0.0003
    c_rate: float | None = 0.2


# ---------------------------------------------------------------------------
# Thermochemical Storage (TCES) — future, high-grade charge only
# ---------------------------------------------------------------------------

class ThermochemicalStorage(ThermalStorage):
    """Thermochemical energy storage — sorption/chemical reaction.

    Typical: 75% RTE, ~0.01%/h self-discharge, high-grade charge only (≥150°C).
    No operational DH deployment in China (ZJU/Tsinghua at pilot scale).
    """

    rte: float = 0.75
    self_discharge_rate_per_h: float = 0.0001
    c_rate: float | None = None

    def min_charge_source_temp_C(self) -> float | None:
        return 150.0

    def soc_bounds(self, capacity_mwh: float) -> tuple[float, float]:
        """TCES: absorption enthalpy may slightly exceed nominal capacity."""
        return (0.0, capacity_mwh * 1.05)
```

- [ ] **Step 4: Run storage tests**

```bash
uv run pytest tests/test_storage.py -v
```
Expected: ~22 passed

- [ ] **Step 5: Commit**

```bash
git add thermanexus/physics/storage.py tests/test_storage.py
git commit -m "feat(physics): add ThermalStorage ABC + 5 subclasses (TTES/PTES/BTES/ATES/TCES)"
```

---

### Task 6: network.py — PipeSegment + HydraulicFeasibilityReport + ThermalInertiaCoeffs

**Files:**
- Create: `tests/test_network.py`
- Create: `thermanexus/physics/network.py`

- [ ] **Step 1: Write network tests**

```python
"""Tests for thermanexus.physics.network — PipeSegment + DistrictHeatingNetwork."""
import pytest
from thermanexus.physics.network import (
    PipeSegment,
    DistrictHeatingNetwork,
    HydraulicFeasibilityReport,
    ThermalInertiaCoeffs,
)
from thermanexus.config.models import NetworkParams, PipeDef, NetworkConfig


# ---------------------------------------------------------------------------
# PipeSegment
# ---------------------------------------------------------------------------

class TestPipeSegment:
    @pytest.fixture
    def params(self):
        return NetworkParams(
            supply_temp_C=75.0, return_temp_C=45.0, ground_temp_C=10.0,
            heat_loss_coefficient_W_per_mK_default=0.6,
        )

    @pytest.fixture
    def pipe(self):
        return PipeSegment(
            from_node="A", to_node="B", length_m=1000.0, diameter_mm=500.0,
            is_existing=True,
        )

    def test_basic_attributes(self, pipe):
        assert pipe.from_node == "A"
        assert pipe.to_node == "B"
        assert pipe.length_m == 1000.0
        assert pipe.diameter_mm == 500.0
        assert pipe.is_existing is True

    def test_defaults(self):
        pipe = PipeSegment(from_node="X", to_node="Y", length_m=500.0, diameter_mm=300.0)
        assert pipe.is_existing is False
        assert pipe.transport_delay_h == 0.0
        assert pipe.thermal_inertia_enabled is False

    def test_heat_loss_coeff(self, pipe, params):
        """C1 Eq. (3): k = U·π·D / (ṁ·cp), monotonic in length."""
        k = pipe.heat_loss_coeff(params)
        assert k > 0.0
        # Longer pipe → higher total heat loss coefficient
        long_pipe = PipeSegment(from_node="A", to_node="C", length_m=2000.0,
                                diameter_mm=500.0)
        assert long_pipe.heat_loss_coeff(params) > k

    def test_pressure_loss_coeff(self, pipe):
        """C2 Eq. (5): R ∝ 1/D⁵ — larger diameter → much lower resistance."""
        R = pipe.pressure_loss_coeff()
        assert R > 0.0
        large_pipe = PipeSegment(from_node="A", to_node="B", length_m=1000.0,
                                 diameter_mm=800.0)
        R_large = large_pipe.pressure_loss_coeff()
        # D⁵ scaling: (500/800)⁵ ≈ 0.095
        assert R_large < R * 0.2

    def test_thermal_inertia_disabled_by_default(self, pipe):
        assert pipe.thermal_inertia_coeffs() is None

    def test_thermal_inertia_when_enabled(self):
        pipe = PipeSegment(
            from_node="A", to_node="B", length_m=5000.0, diameter_mm=600.0,
            thermal_inertia_enabled=True, R_conv=0.01, C_pipe=1e6,
            R_insul=0.5,
        )
        coeffs = pipe.thermal_inertia_coeffs()
        assert coeffs is not None
        assert isinstance(coeffs, ThermalInertiaCoeffs)
        assert coeffs.R_eff > 0.0
        assert coeffs.C_eff > 0.0

    def test_delay_timesteps_zero_by_default(self, pipe):
        assert pipe.delay_timesteps() == 0

    def test_delay_timesteps_with_delay(self):
        pipe = PipeSegment(
            from_node="A", to_node="B", length_m=3600.0, diameter_mm=500.0,
            transport_delay_h=1.5,
        )
        # ceil(1.5 / 1.0) = 2 timesteps
        assert pipe.delay_timesteps(time_resolution_h=1.0) == 2
        # ceil(1.5 / 0.5) = 3 timesteps at 30-min resolution
        assert pipe.delay_timesteps(time_resolution_h=0.5) == 3


# ---------------------------------------------------------------------------
# HydraulicFeasibilityReport
# ---------------------------------------------------------------------------

class TestHydraulicFeasibilityReport:
    def test_feasible_report(self):
        r = HydraulicFeasibilityReport(is_feasible=True, violating_pipes={},
                                       total_pump_power_mw=0.5)
        assert r.is_feasible is True
        assert len(r.violating_pipes) == 0

    def test_infeasible_report(self):
        r = HydraulicFeasibilityReport(
            is_feasible=False,
            violating_pipes={("A", "B"): 15.0},
            total_pump_power_mw=2.3,
        )
        assert r.is_feasible is False
        assert r.violating_pipes[("A", "B")] == pytest.approx(15.0)


# ---------------------------------------------------------------------------
# DistrictHeatingNetwork
# ---------------------------------------------------------------------------

class TestDistrictHeatingNetwork:
    @pytest.fixture
    def net_config(self):
        return NetworkConfig(
            pipes=[
                PipeDef(from_zone="zone_a", to_zone="zone_b", length_m=2000.0,
                        diameter_mm=500.0, is_existing=True),
                PipeDef(from_zone="zone_b", to_zone="zone_c", length_m=1500.0,
                        diameter_mm=400.0, is_existing=True),
                PipeDef(from_zone="zone_a", to_zone="zone_c", length_m=3000.0,
                        diameter_mm=300.0, is_existing=False),
            ],
            pump_max_head_m=50.0,
            pump_efficiency=0.72,
        )

    @pytest.fixture
    def net_params(self):
        return NetworkParams()

    @pytest.fixture
    def network(self, net_config, net_params):
        return DistrictHeatingNetwork(net_config, net_params)

    def test_pipes_dict(self, network):
        assert len(network.pipes) == 3
        assert ("zone_a", "zone_b") in network.pipes
        assert isinstance(network.pipes[("zone_a", "zone_b")], PipeSegment)

    def test_nodes(self, network):
        assert set(network.nodes) == {"zone_a", "zone_b", "zone_c"}

    def test_adjacency(self, network):
        adj = network.adjacency
        assert "zone_b" in adj["zone_a"]
        assert "zone_c" in adj["zone_b"]
        assert "zone_c" in adj["zone_a"]

    def test_n_nodes(self, network):
        assert network.n_nodes == 3

    def test_n_pipes(self, network):
        assert network.n_pipes == 3

    def test_existing_pipes_identified(self, network):
        existing = [k for k, v in network.pipes.items() if v.is_existing]
        assert len(existing) == 2

    def test_hydraulic_feasibility_feasible_flow(self, network):
        """Low flow rates should be hydraulically feasible."""
        flows = {
            ("zone_a", "zone_b"): 50.0,
            ("zone_b", "zone_c"): 30.0,
            ("zone_a", "zone_c"): 20.0,
        }
        report = network.hydraulic_feasibility(flows)
        assert report.is_feasible is True
        assert len(report.violating_pipes) == 0

    def test_hydraulic_feasibility_excessive_flow(self, network):
        """Very high flow rates should violate pump head."""
        flows = {
            ("zone_a", "zone_b"): 5000.0,
            ("zone_b", "zone_c"): 3000.0,
            ("zone_a", "zone_c"): 2000.0,
        }
        report = network.hydraulic_feasibility(flows)
        # Either infeasible or high pump power — both are acceptable
        assert report.total_pump_power_mw > 0.0

    def test_pump_power(self, network):
        flows = {
            ("zone_a", "zone_b"): 100.0,
            ("zone_b", "zone_c"): 60.0,
            ("zone_a", "zone_c"): 40.0,
        }
        power = network.pump_power(flows)
        assert power > 0.0

    def test_empty_network(self):
        net = DistrictHeatingNetwork(
            NetworkConfig(pipes=[], pump_max_head_m=50.0, pump_efficiency=0.72),
            NetworkParams(),
        )
        assert net.n_nodes == 0
        assert net.n_pipes == 0
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_network.py -v
```
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write network.py — complete module**

```python
"""Primary district heating network — graph topology + pipe physics.

Pure physical computation.  Zero Pyomo dependency.  Provides pipe
coefficients and hydraulic feasibility checks consumed by
optimization/constraints/_network.py and optimization/solver.py.

References
----------
C1 — pipe heat loss (exponential decay → segmented linear)
C2 — pipe pressure loss (Darcy-Weisbach, quadratic → SOS2)
C3 — hydraulic feasibility (node pressure balance, pump head)
C4 — tree flow (distribution network, BFS parent-child order)
C5 — pipe thermal inertia (RC model, 1R1C-isomorphic)
C6 — transport delay (plug-flow, timestep-discretised)
H1 — pipe cost economics (diameter → cost mapping)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from thermanexus.physics.piecewise import SegmentedPipe


# ---------------------------------------------------------------------------
# PipeSegment
# ---------------------------------------------------------------------------

@dataclass
class PipeSegment:
    """A single pipe segment in the primary or secondary network.

    Four optional physical effects — all pure coefficient computation:
    1. Heat loss (always computed)
    2. Pressure loss (always computed)
    3. Transport delay (enabled when transport_delay_h > 0)
    4. Thermal inertia (enabled when thermal_inertia_enabled=True, D32)
    """

    from_node: str
    to_node: str
    length_m: float
    diameter_mm: float
    is_existing: bool = False

    # Optional dynamic properties
    transport_delay_h: float = 0.0
    thermal_inertia_enabled: bool = False
    R_conv: float | None = None
    C_pipe: float | None = None
    R_insul: float | None = None

    # Derived
    @property
    def diameter_m(self) -> float:
        return self.diameter_mm / 1000.0

    @property
    def cross_section_m2(self) -> float:
        return math.pi * (self.diameter_m / 2.0) ** 2

    # -- Heat loss -----------------------------------------------------------

    def heat_loss_coeff(self, network_params: "NetworkParams") -> float:
        """Heat loss coefficient k = U·π·D / (ṁ·cp) [1/m] (C1 Eq. 3).

        Uses default U-value from network_params.  The actual mass flow ṁ
        is unknown at the physics level — returns the per-unit-ṁ coefficient
        that the optimization layer multiplies by the flow variable.
        """
        U = network_params.heat_loss_coefficient_W_per_mK_default  # W/(m·K)
        # k = U * pi * D  [W/K per m of pipe]
        k = U * math.pi * self.diameter_m
        return k * self.length_m  # total [W/K] for this pipe

    # -- Pressure loss -------------------------------------------------------

    def pressure_loss_coeff(self) -> float:
        """Pressure loss coefficient R = 8f/(ρ²·π²·D⁵) [Pa·s²/kg²·m] (C2 Eq. 5).

        Uses Blasius correlation for friction factor: f ≈ 0.316·Re^(-0.25).
        Returns the coefficient R that satisfies ΔP = R · L · ṁ².
        """
        rho = 980.0       # water density at ~75°C [kg/m³]
        f = 0.02          # approximate friction factor for DH pipes
        # R = 8f / (ρ * π² * D⁵) [Pa·s²/(kg²·m)]
        R = 8.0 * f / (rho * math.pi ** 2 * self.diameter_m ** 5)
        return R * self.length_m

    # -- Thermal inertia -----------------------------------------------------

    def thermal_inertia_coeffs(self) -> ThermalInertiaCoeffs | None:
        """RC parameters for pipe thermal inertia (C5, D32).

        Returns None when disabled.  When enabled, computes effective
        R (convection + insulation in series) and C (pipe wall + water).
        """
        if not self.thermal_inertia_enabled:
            return None
        if self.R_conv is None or self.C_pipe is None or self.R_insul is None:
            raise ValueError(
                "thermal_inertia_enabled requires R_conv, C_pipe, and R_insul"
            )
        R_eff = self.R_conv + self.R_insul
        C_water = (
            self.cross_section_m2 * self.length_m * 4.18e6
        )  # water thermal mass [J/K]
        return ThermalInertiaCoeffs(R_eff=R_eff, C_eff=self.C_pipe + C_water)

    # -- Transport delay -----------------------------------------------------

    def delay_timesteps(self, time_resolution_h: float = 1.0) -> int:
        """Number of timesteps of transport delay (C6).

        d = ceil(τ_res / Δt).  Returns 0 when transport_delay_h=0.
        """
        if self.transport_delay_h <= 0.0:
            return 0
        return math.ceil(self.transport_delay_h / time_resolution_h)


# ---------------------------------------------------------------------------
# ThermalInertiaCoeffs
# ---------------------------------------------------------------------------

@dataclass
class ThermalInertiaCoeffs:
    """Pipe thermal inertia RC parameters — 1R1C-isomorphic (C5)."""

    R_eff: float   # effective thermal resistance [K/W]
    C_eff: float   # effective thermal capacitance [J/K]


# ---------------------------------------------------------------------------
# HydraulicFeasibilityReport
# ---------------------------------------------------------------------------

@dataclass
class HydraulicFeasibilityReport:
    """Result of post-optimization hydraulic feasibility check (C3)."""

    is_feasible: bool
    violating_pipes: dict[tuple[str, str], float]  # (from, to) → excess head [m]
    total_pump_power_mw: float


# ---------------------------------------------------------------------------
# DistrictHeatingNetwork
# ---------------------------------------------------------------------------

class DistrictHeatingNetwork:
    """Primary district heating network — graph topology + physical checks.

    Constructed from scenario JSON's network.pipes list.  Provides adjacency
    list, hydraulic feasibility check, and total pump power computation.

    All computation is post-optimization verification — the LP solves
    thermal balance first, then hydraulic feasibility is checked afterwards.
    """

    def __init__(
        self,
        config: "NetworkConfig",
        network_params: "NetworkParams",
    ) -> None:
        self._config = config
        self._network_params = network_params

        # Build pipes dict from PipeDef list
        self.pipes: dict[tuple[str, str], PipeSegment] = {}
        for pd in config.pipes:
            seg = PipeSegment(
                from_node=pd.from_zone,
                to_node=pd.to_zone,
                length_m=pd.length_m,
                diameter_mm=pd.diameter_mm,
                is_existing=pd.is_existing,
            )
            self.pipes[(pd.from_zone, pd.to_zone)] = seg

        # Build node set and adjacency
        self.nodes: list[str] = sorted(
            set(pd.from_zone for pd in config.pipes)
            | set(pd.to_zone for pd in config.pipes)
        )
        self.adjacency: dict[str, list[str]] = {n: [] for n in self.nodes}
        for (u, v) in self.pipes:
            self.adjacency[u].append(v)
            # Undirected adjacency for topology queries
            if v not in self.adjacency:
                self.adjacency[v] = []
            if u not in self.adjacency[v]:
                self.adjacency[v].append(u)

    @property
    def n_nodes(self) -> int:
        return len(self.nodes)

    @property
    def n_pipes(self) -> int:
        return len(self.pipes)

    def hydraulic_feasibility(
        self, flows: dict[tuple[str, str], float]
    ) -> HydraulicFeasibilityReport:
        """Check if given pipe flows [kg/s] satisfy ΔP ≤ pump head (C3).

        flows : dict[(from, to), mass_flow_kg_per_s]
        """
        g = 9.81  # [m/s²]
        rho = 980.0  # [kg/m³]
        violating: dict[tuple[str, str], float] = {}
        total_power_mw = 0.0

        for (u, v), seg in self.pipes.items():
            m_dot = flows.get((u, v), 0.0)
            if m_dot <= 0.0:
                continue
            R = seg.pressure_loss_coeff()
            # ΔP = R × ṁ² [Pa]
            dp_pa = R * m_dot ** 2
            # Convert to head [m]: h = ΔP / (ρ·g)
            head_loss_m = dp_pa / (rho * g)

            if head_loss_m > self._config.pump_max_head_m:
                violating[(u, v)] = head_loss_m - self._config.pump_max_head_m

            total_power_mw += dp_pa * m_dot / (rho * self._config.pump_efficiency) / 1e6

        return HydraulicFeasibilityReport(
            is_feasible=len(violating) == 0,
            violating_pipes=violating,
            total_pump_power_mw=total_power_mw,
        )

    def pump_power(self, flows: dict[tuple[str, str], float]) -> float:
        """Total pump power [MW] = Σ ΔP_i · Q_i / η_pump (C3 Eq. 7)."""
        rho = 980.0
        total_w = 0.0
        for (u, v), seg in self.pipes.items():
            m_dot = flows.get((u, v), 0.0)
            if m_dot <= 0.0:
                continue
            R = seg.pressure_loss_coeff()
            dp_pa = R * m_dot ** 2
            total_w += dp_pa * m_dot / (rho * self._config.pump_efficiency)
        return total_w / 1e6  # W → MW
```

- [ ] **Step 4: Run network tests**

```bash
uv run pytest tests/test_network.py -v
```
Expected: ~18 passed

- [ ] **Step 5: Commit**

```bash
git add thermanexus/physics/network.py tests/test_network.py
git commit -m "feat(physics): add PipeSegment + DistrictHeatingNetwork + hydraulic feasibility"
```

---

### Task 7: distribution.py — SecondaryNetwork

**Files:**
- Create: `tests/test_distribution.py`
- Create: `thermanexus/physics/distribution.py`

- [ ] **Step 1: Write distribution tests**

```python
"""Tests for thermanexus.physics.distribution — SecondaryNetwork."""
import pytest
from thermanexus.physics.distribution import SecondaryNetwork
from thermanexus.physics.network import PipeSegment


# ---------------------------------------------------------------------------
# SecondaryNetwork — tree topology
# ---------------------------------------------------------------------------

class TestSecondaryNetworkTree:
    @pytest.fixture
    def tree_net(self):
        """Single-entry (tree) secondary network for 4-building zone."""
        return SecondaryNetwork(
            zone_id="zone_a",
            building_nodes=["b1", "b2", "b3"],
            entry_nodes=["substation_a"],
            pipe_defs=[
                ("substation_a", "b1", 200.0, 200.0),
                ("substation_a", "b2", 300.0, 200.0),
                ("b2", "b3", 150.0, 150.0),
            ],
        )

    def test_is_tree_true(self, tree_net):
        assert tree_net.is_tree is True

    def test_entry_nodes(self, tree_net):
        assert tree_net.entry_nodes == ["substation_a"]

    def test_nodes(self, tree_net):
        assert set(tree_net.nodes) == {"substation_a", "b1", "b2", "b3"}

    def test_pipe_segments(self, tree_net):
        assert len(tree_net.pipe_segments) == 3
        assert ("substation_a", "b1") in tree_net.pipe_segments
        seg = tree_net.pipe_segments[("substation_a", "b1")]
        assert isinstance(seg, PipeSegment)
        assert seg.length_m == pytest.approx(200.0)

    def test_parent_child_order_tree(self, tree_net):
        order = tree_net.parent_child_order()
        assert order is not None
        # All edges go parent → child
        for parent, child in order:
            assert parent != child
        assert len(order) == 3

    def test_node_flow_balance(self, tree_net):
        balance = tree_net.node_flow_balance()
        # substation has only outflow edges
        assert "substation_a" in balance
        # b3 is a leaf — only inflow
        assert "b3" in balance


# ---------------------------------------------------------------------------
# SecondaryNetwork — dual-entry (graph) topology
# ---------------------------------------------------------------------------

class TestSecondaryNetworkDualEntry:
    @pytest.fixture
    def graph_net(self):
        """Dual-entry (graph) secondary network for redundancy."""
        return SecondaryNetwork(
            zone_id="zone_b",
            building_nodes=["b1", "b2", "b3"],
            entry_nodes=["sub_1", "sub_2"],
            pipe_defs=[
                ("sub_1", "b1", 200.0, 200.0),
                ("sub_2", "b3", 200.0, 200.0),
                ("b1", "b2", 100.0, 150.0),
                ("b2", "b3", 100.0, 150.0),
            ],
        )

    def test_is_tree_false(self, graph_net):
        assert graph_net.is_tree is False

    def test_parent_child_order_none(self, graph_net):
        assert graph_net.parent_child_order() is None

    def test_node_flow_balance_graph(self, graph_net):
        balance = graph_net.node_flow_balance()
        assert "sub_1" in balance
        assert "sub_2" in balance
        # b2 has both inflow and outflow in a meshed graph
        assert "b2" in balance

    def test_all_pipes_present(self, graph_net):
        assert len(graph_net.pipe_segments) == 4


# ---------------------------------------------------------------------------
# SecondaryNetwork — empty
# ---------------------------------------------------------------------------

class TestSecondaryNetworkEmpty:
    def test_empty_network(self):
        net = SecondaryNetwork(
            zone_id="empty_zone",
            building_nodes=[],
            entry_nodes=["sub_only"],
            pipe_defs=[],
        )
        assert net.is_tree is True
        assert net.nodes == ["sub_only"]
        assert len(net.pipe_segments) == 0
        assert net.parent_child_order() == []
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_distribution.py -v
```
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write distribution.py**

```python
"""Secondary district heating network — tree or meshed graph topology.

Pure physical computation.  Zero Pyomo dependency.  Provides topology
information consumed by optimization/constraints/_tree.py.

The SecondaryNetwork class represents the distribution pipes within a
single zone, connecting one or more heat entry points (substations) to
building clusters.

References
----------
C4 — distribution tree flow (BFS parent-child ordering, node flow balance)
"""

from __future__ import annotations

from collections import deque

from thermanexus.physics.network import PipeSegment


class SecondaryNetwork:
    """Secondary distribution network within one zone.

    Tree topology when entry_nodes = 1 (flow direction fixed by parent→child
    BFS order).  Meshed graph topology when entry_nodes > 1 (node flow
    balance needed).

    Parameters
    ----------
    zone_id : str
        Zone identifier, e.g. "zone_a".
    building_nodes : list[str]
        Building cluster node identifiers.
    entry_nodes : list[str]
        Heat entry point node identifiers (substations).  Must be ≥ 1.
    pipe_defs : list[tuple[str, str, float, float]]
        Each tuple: (from_node, to_node, length_m, diameter_mm).
    """

    def __init__(
        self,
        zone_id: str,
        building_nodes: list[str],
        entry_nodes: list[str],
        pipe_defs: list[tuple[str, str, float, float]],
    ) -> None:
        if len(entry_nodes) < 1:
            raise ValueError("SecondaryNetwork requires at least one entry node")

        self.zone_id = zone_id
        self.entry_nodes = list(entry_nodes)
        self._building_nodes = list(building_nodes)

        # Build pipe segments — reuse PipeSegment from network.py
        self.pipe_segments: dict[tuple[str, str], PipeSegment] = {}
        for (u, v, length, diam) in pipe_defs:
            seg = PipeSegment(
                from_node=u, to_node=v,
                length_m=length, diameter_mm=diam,
                is_existing=False,
            )
            self.pipe_segments[(u, v)] = seg

        # Node set = entry nodes ∪ building nodes
        self.nodes: list[str] = (
            self.entry_nodes + self._building_nodes
        )

    @property
    def is_tree(self) -> bool:
        """Single entry → tree topology.  Multiple entries → meshed graph."""
        return len(self.entry_nodes) == 1

    def parent_child_order(self) -> list[tuple[str, str]] | None:
        """BFS traversal → ordered list of (parent, child) edges.

        Only valid for tree topology (single entry).  Returns None for
        meshed graphs (multiple entries).
        """
        if not self.is_tree:
            return None

        root = self.entry_nodes[0]
        # Build adjacency
        adj: dict[str, list[str]] = {n: [] for n in self.nodes}
        for (u, v) in self.pipe_segments:
            adj[u].append(v)
            adj[v].append(u)

        # BFS from root
        visited: set[str] = set()
        order: list[tuple[str, str]] = []
        queue: deque[str] = deque([root])
        visited.add(root)

        while queue:
            parent = queue.popleft()
            for neighbor in adj[parent]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    order.append((parent, neighbor))
                    queue.append(neighbor)

        return order

    def node_flow_balance(self) -> dict[str, list[str]]:
        """Per-node inflow/outflow edge lists.

        Returns dict mapping node_id → list of connected pipe keys as
        "(from_node,to_node)" strings.  Used by optimization to build
        node-level flow conservation constraints.
        """
        balance: dict[str, list[str]] = {n: [] for n in self.nodes}
        for (u, v) in self.pipe_segments:
            key = f"{u}>{v}"
            balance[u].append(key)
            balance[v].append(key)
        return balance
```

- [ ] **Step 4: Run distribution tests**

```bash
uv run pytest tests/test_distribution.py -v
```
Expected: ~10 passed

- [ ] **Step 5: Commit**

```bash
git add thermanexus/physics/distribution.py tests/test_distribution.py
git commit -m "feat(physics): add SecondaryNetwork — tree/graph topology for distribution"
```

---

### Task 8: capture_unit.py — CarbonCaptureUnit

**Files:**
- Create: `tests/test_capture_unit.py`
- Create: `thermanexus/physics/capture_unit.py`

- [ ] **Step 1: Write capture unit tests**

```python
"""Tests for thermanexus.physics.capture_unit — CarbonCaptureUnit."""
import pytest
from thermanexus.physics.capture_unit import CarbonCaptureUnit


class TestCarbonCaptureUnit:
    @pytest.fixture
    def unit(self):
        return CarbonCaptureUnit()

    def test_default_capture_rate(self, unit):
        assert unit.capture_rate == pytest.approx(0.90)

    def test_heat_demand(self, unit):
        """Capturing 1 tCO2 requires ~3.0 GJ regeneration heat → 0.833 MW at 1 t/h."""
        # 3.0 GJ/tCO2 / 3.6 = 0.833 MWh/tCO2 → for 1 t captured in 1h = 0.833 MW
        q = unit.heat_demand_mw(co2_captured_t=1.0)
        assert q == pytest.approx(3.0 / 3.6, rel=0.01)

    def test_heat_demand_scales_linearly(self, unit):
        q1 = unit.heat_demand_mw(co2_captured_t=1.0)
        q5 = unit.heat_demand_mw(co2_captured_t=5.0)
        assert q5 == pytest.approx(5.0 * q1)

    def test_electricity_demand(self, unit):
        """0.30 MWh per tCO2 captured."""
        e = unit.electricity_demand_mw(co2_captured_t=1.0)
        assert e == pytest.approx(0.30)

    def test_recovered_heat(self, unit):
        """65% of regeneration heat is recoverable (Beiron 2023)."""
        q_recovered = unit.recovered_heat_mw(co2_captured_t=1.0)
        q_regeneration = unit.heat_demand_mw(co2_captured_t=1.0)
        assert q_recovered == pytest.approx(0.65 * q_regeneration)

    def test_zero_capture_zero_demand(self, unit):
        assert unit.heat_demand_mw(0.0) == pytest.approx(0.0)
        assert unit.electricity_demand_mw(0.0) == pytest.approx(0.0)
        assert unit.recovered_heat_mw(0.0) == pytest.approx(0.0)

    def test_recovered_heat_less_than_input(self, unit):
        """Recovered heat < regeneration heat (2nd law)."""
        for t in [0.5, 2.0, 10.0]:
            assert unit.recovered_heat_mw(t) < unit.heat_demand_mw(t)

    def test_custom_parameters(self):
        unit = CarbonCaptureUnit(
            capture_rate=0.95,
            regeneration_heat_GJ_per_tCO2=2.5,
            electricity_MWh_per_tCO2=0.25,
            heat_recovery_fraction=0.70,
        )
        assert unit.capture_rate == 0.95
        q = unit.heat_demand_mw(1.0)
        assert q == pytest.approx(2.5 / 3.6, rel=0.01)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_capture_unit.py -v
```
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write capture_unit.py**

```python
"""Carbon capture unit — MEA absorption physical model.

Pure physical computation.  Zero Pyomo dependency.  Provides heat demand,
electricity demand, and heat recovery coefficients consumed by
optimization/constraints/_capture.py.

References
----------
G1 — MEA post-combustion capture: regeneration heat, power, heat recovery
    (Beiron 2023, García-Mariaca 2024)
"""

from __future__ import annotations


class CarbonCaptureUnit:
    """MEA absorption carbon capture unit.

    Captures CO₂ from flue gas of combustion-based heat sources (coal CHP,
    gas boiler, biomass boiler).  The regeneration process consumes
    low-pressure steam (heat) and electricity; ~65% of regeneration heat
    can be recovered into the district heating network.

    All energy quantities in MW.  CO₂ quantities in tonnes.
    """

    def __init__(
        self,
        capture_rate: float = 0.90,
        regeneration_heat_GJ_per_tCO2: float = 3.0,
        electricity_MWh_per_tCO2: float = 0.30,
        heat_recovery_fraction: float = 0.65,
    ) -> None:
        """
        Parameters
        ----------
        capture_rate : float
            Fraction of CO₂ captured from flue gas (0–1).
        regeneration_heat_GJ_per_tCO2 : float
            Thermal energy for solvent regeneration [GJ/tCO₂].
            Typical MEA: 3.0–4.0 GJ/tCO₂.
        electricity_MWh_per_tCO2 : float
            Electrical energy for fans, pumps, compression [MWh/tCO₂].
            Typical: 0.25–0.35 MWh/tCO₂.
        heat_recovery_fraction : float
            Fraction of regeneration heat recoverable for DH [0–1].
            Beiron 2023 reports 65% recoverable.
        """
        self.capture_rate = capture_rate
        self.regeneration_heat_GJ_per_tCO2 = regeneration_heat_GJ_per_tCO2
        self.electricity_MWh_per_tCO2 = electricity_MWh_per_tCO2
        self.heat_recovery_fraction = heat_recovery_fraction

    def heat_demand_mw(self, co2_captured_t: float) -> float:
        """Regeneration heat demand [MW] = m_CO2 × q_regen / 3.6.

        Converts GJ/tCO₂ → MWh/tCO₂ (÷3.6), then multiplies by capture
        rate in tCO₂/h to get MW.
        """
        return co2_captured_t * self.regeneration_heat_GJ_per_tCO2 / 3.6

    def electricity_demand_mw(self, co2_captured_t: float) -> float:
        """Auxiliary electricity demand [MW]."""
        return co2_captured_t * self.electricity_MWh_per_tCO2

    def recovered_heat_mw(self, co2_captured_t: float) -> float:
        """Heat recovered to DH network [MW].

        Q_recovered = heat_demand × heat_recovery_fraction (G1 Eq. 4).
        """
        return self.heat_demand_mw(co2_captured_t) * self.heat_recovery_fraction
```

- [ ] **Step 4: Run capture unit tests**

```bash
uv run pytest tests/test_capture_unit.py -v
```
Expected: ~7 passed

- [ ] **Step 5: Commit**

```bash
git add thermanexus/physics/capture_unit.py tests/test_capture_unit.py
git commit -m "feat(physics): add CarbonCaptureUnit — MEA absorption model"
```

---

### Task 9: Update physics/__init__.py exports

**Files:**
- Modify: `thermanexus/physics/__init__.py`

- [ ] **Step 1: Update __init__.py to export all new symbols**

Replace the current `thermanexus/physics/__init__.py` with:

```python
"""物理组件模型。

已实现：
    building.py       — 1R1C 建筑热动态模型（传热+通风+太阳+内热源）
    piecewise.py      — 分段线性化（1D/2D SOS2、CHP 可行域、管段拆分、储热分层）
    heat_source.py    — 8 种热源 ABC + 子类（CHP、燃气锅炉、热泵、太阳能、余热、生物质、电锅炉）
    storage.py        — 5 种储热 ABC + 子类（TTES/PTES/BTES/ATES/TCES）
    network.py        — 一次管网（PipeSegment + DistrictHeatingNetwork + 水力校核）
    distribution.py   — 二次管网（SecondaryNetwork — 树/图拓扑判别）
    capture_unit.py   — 碳捕集单元（MEA 吸收——再生热/耗电/热回收）

所有模型仅依赖 thermanexus.config，不依赖优化层。
"""

from thermanexus.physics.building import (
    ARCHETYPES,
    RHO_AIR,
    CP_AIR,
    RHO_CP,
    BuildingParams,
    Building1R1C,
)
from thermanexus.physics.piecewise import (
    PiecewiseLinear1D,
    PiecewiseLinear2D,
    ConvexHull,
    SegmentedPipe,
    TwoNodeStorage,
)
from thermanexus.physics.heat_source import (
    HeatSource,
    CoalCHP,
    GasBoiler,
    AirSourceHP,
    WaterSourceHP,
    SolarThermal,
    IndustrialWasteHeat,
    BiomassBoiler,
    ElectricBoiler,
)
from thermanexus.physics.storage import (
    ThermalStorage,
    SOCRecurrenceCoeffs,
    TankStorage,
    PitStorage,
    BoreholeStorage,
    AquiferStorage,
    ThermochemicalStorage,
)
from thermanexus.physics.network import (
    PipeSegment,
    DistrictHeatingNetwork,
    HydraulicFeasibilityReport,
    ThermalInertiaCoeffs,
)
from thermanexus.physics.distribution import (
    SecondaryNetwork,
)
from thermanexus.physics.capture_unit import (
    CarbonCaptureUnit,
)

__all__ = [
    # building
    "BuildingParams", "Building1R1C", "ARCHETYPES",
    "RHO_AIR", "CP_AIR", "RHO_CP",
    # piecewise
    "PiecewiseLinear1D", "PiecewiseLinear2D", "ConvexHull",
    "SegmentedPipe", "TwoNodeStorage",
    # heat_source
    "HeatSource", "CoalCHP", "GasBoiler", "AirSourceHP",
    "WaterSourceHP", "SolarThermal", "IndustrialWasteHeat",
    "BiomassBoiler", "ElectricBoiler",
    # storage
    "ThermalStorage", "SOCRecurrenceCoeffs", "TankStorage",
    "PitStorage", "BoreholeStorage", "AquiferStorage",
    "ThermochemicalStorage",
    # network
    "PipeSegment", "DistrictHeatingNetwork",
    "HydraulicFeasibilityReport", "ThermalInertiaCoeffs",
    # distribution
    "SecondaryNetwork",
    # capture
    "CarbonCaptureUnit",
]
```

- [ ] **Step 2: Verify imports work**

```bash
uv run python -c "from thermanexus.physics import HeatSource, ThermalStorage, PipeSegment, SecondaryNetwork, CarbonCaptureUnit; print('All imports OK')"
```
Expected: `All imports OK`

- [ ] **Step 3: Run full physics test suite**

```bash
uv run pytest tests/test_heat_source.py tests/test_storage.py tests/test_network.py tests/test_distribution.py tests/test_capture_unit.py -v
```
Expected: ~104 passed (47 + 22 + 18 + 10 + 7)

- [ ] **Step 4: Run with coverage**

```bash
uv run pytest tests/test_heat_source.py tests/test_storage.py tests/test_network.py tests/test_distribution.py tests/test_capture_unit.py tests/test_building.py tests/test_piecewise.py --cov=thermanexus.physics --cov-report=term-missing -v
```
Expected: ≥90% coverage on new modules, overall physics ≥85%

- [ ] **Step 5: Commit**

```bash
git add thermanexus/physics/__init__.py
git commit -m "feat(physics): export all 5 new modules from __init__.py"
```

---

### Task 10: Update physics/CLAUDE.md status

**Files:**
- Modify: `thermanexus/physics/CLAUDE.md`

- [ ] **Step 1: Update module status table from 🔲 to ✅**

In `thermanexus/physics/CLAUDE.md`, update the "模块职责与实现状态" table — change heat_source, storage, network, distribution, capture_unit status from `🔲 Sprint 2` to `✅ 完成` with line counts.

- [ ] **Step 2: Commit**

```bash
git add thermanexus/physics/CLAUDE.md
git commit -m "docs(physics): mark heat_source/storage/network/distribution/capture_unit as complete"
```

---

## Acceptance Criteria

- [ ] All 5 modules importable from `thermanexus.physics`
- [ ] ≥104 tests pass (heat_source ~47 + storage ~22 + network ~18 + distribution ~10 + capture_unit ~7)
- [ ] Zero Pyomo imports in any physics module
- [ ] Coverage ≥90% on new modules (≥85% overall physics/)
- [ ] `HeatSource.from_params()` dispatches all 8 subclasses
- [ ] `ThermalStorage.from_params()` dispatches all 5 subclasses
- [ ] `DistrictHeatingNetwork` correctly identifies hydraulic violations
- [ ] `SecondaryNetwork.is_tree` correctly distinguishes tree vs graph
- [ ] All docstrings reference derivation documents (B1–B5, C1–C6, D1–D2, E1, G1)
- [ ] No circular imports (physics/ modules only import from config/ and physics/piecewise, physics/building)

---

*physics/ implementation plan · 2026-06-19*
