"""热源物理模型——ABC + 9 个具体子类。

纯物理计算。零 Pyomo 依赖。每个子类提供效率、
爬坡率、最小/最大负荷、排放因子，以及（针对 CHP）凸可行域。

参考文献
----------
B1——热泵 COP（Lorenz/Carnot 界）
B2——CHP 可行域（背压 + 抽凝）
B3——太阳能集热（HWB 方程）
B4——燃烧热源（燃煤/燃气/生物质锅炉效率）
B5——余热 + 电锅炉
E1——供暖曲线（供水温度可行性）
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Literal

from thermanexus.physics.piecewise import ConvexHull

if TYPE_CHECKING:
    from contracts import SourceParams


class HeatSource(ABC):
    """Heat source physical model base class.

    Provides the physics interface consumed by optimization constraint
    factories.  Subclasses implement ``efficiency()`` and may override
    ``feasible_region()``, ``max_load()``, etc.

    All heat quantities in MW.  All temperatures in deg C.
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
        derating_k: float = 0.0,
        derating_t_ref: float = 7.0,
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
        self._derating_k = derating_k
        self._derating_t_ref = derating_t_ref

    # -- Abstract / overridable methods ---------------------------------------

    @abstractmethod
    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        """Thermal efficiency (dimensionless).  For heat pumps this is COP."""
        ...

    def max_load(self, T_ambient: float | None = None) -> float:
        """Maximum output [MW] with optional ambient temperature derating.

        Bischi 2014: max_load * (1 - k * max(0, T_ref - T_ambient))
        k defaults to 0 (no derating), read from self._derating_k.
        """
        base = self._max_load_mw
        if T_ambient is not None and self._derating_k > 0:
            base *= 1.0 - self._derating_k * max(0.0, self._derating_t_ref - T_ambient)
        return max(base, 0.0)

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
        """Direct CO2 emission factor [tCO2/MWh fuel input]."""
        return self._emission_factor

    def fuel_type(self) -> str | None:
        """Fuel identifier.  Non-combustion sources return None."""
        return self._fuel_type

    @staticmethod
    def from_params(params: SourceParams) -> HeatSource:
        """Factory: construct the correct subclass from a SourceParams object.

        Dispatch logic
        --------------
        - ``name`` containing both "gas" and "chp" -> GasCHP
        - ``must_run`` + coal fuel -> CoalCHP
        - ``fuel_type == "natural_gas"`` -> GasBoiler
        - ``fuel_type == "biomass"`` -> BiomassBoiler
        - ``grade == "low"`` + ``fuel_type is None`` -> ElectricBoiler (default low-grade)
        - To get AirSourceHP, WaterSourceHP, SolarThermal, IndustrialWasteHeat,
          set ``source_type == "new"`` + appropriate ``fuel_type=None`` +
          caller passes additional kwargs via subclass constructor directly.
          The factory dispatches on the *name* field as a technology identifier
          for these subtypes.
        """
        name = params.name.lower()
        fuel = params.fuel_type

        # Dispatch by technology name pattern (matches scenario JSON keys)
        if ("gas" in name and "chp" in name) or "gas_turbine" in name:
            return GasCHP(
                name=params.name,
                max_load_mw=params.max_load_mw,
                min_load_pct=params.min_load_pct,
            )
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
        if "ground_source" in name or "gshp" in name:
            return GroundSourceHP(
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


# ---------------------------------------------------------------------------
# Coal CHP -- back-pressure + extraction-condensing
# ---------------------------------------------------------------------------

class CoalCHP(HeatSource):
    """Coal-fired combined heat and power plant.

    Back-pressure configuration with extraction-condensing feasible region.
    Must-run baseload asset in retrofit scenarios.

    References: B2 Eq. (4-6) -- convex polygon vertices.
    """

    def __init__(
        self,
        name: str,
        max_load_mw: float = 300.0,
        min_load_pct: float = 0.40,
        power_to_heat_ratio: float | None = None,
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
        # 背压 P/H 比——可从技术目录覆盖（SourceParams.power_to_heat_ratio）
        self._power_to_heat_ratio = power_to_heat_ratio

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        return self._efficiency

    def feasible_region(self) -> ConvexHull:
        """Back-pressure CHP feasible region in (P_e, P_h) plane [MW].

        Trapezoid defined by four constraints (A @ [P_e, P_h] <= b):
          P_e <= alpha*P_h                     (upper bound)
          P_e >= alpha*0.8*P_h                 (lower bound)
          P_h <= P_h_max                       (capacity cap)
          P_h >= P_h_min                       (minimum load)
        where alpha approx 0.20 (power-to-heat ratio).
        """
        P_h_max = self._max_load_mw
        P_h_min = self._max_load_mw * self._min_load_pct
        alpha = (
            0.20
            if self._power_to_heat_ratio is None
            else self._power_to_heat_ratio
        )  # back-pressure P/H ratio

        return ConvexHull(
            A=[
                [1.0, -alpha],            # P_e <= alpha*P_h  (upper bound)
                [-1.0, alpha * 0.8],      # P_e >= alpha*0.8*P_h (lower bound)
                [0.0, 1.0],               # P_h <= P_h_max
                [0.0, -1.0],              # P_h >= P_h_min
            ],
            b=[0.0, 0.0, P_h_max, -P_h_min],
        )


# ---------------------------------------------------------------------------
# Gas CHP -- gas turbine combined heat and power
# ---------------------------------------------------------------------------

class GasCHP(HeatSource):
    """Gas-fired combined heat and power plant.

    Gas turbine CHP with higher power-to-heat ratio (alpha approx 0.60)
    than coal-fired CHP. Fast-ramping, lower carbon emissions.

    References: B2 Eq. (4-6) -- convex polygon vertices with gas-turbine alpha.
    """

    def __init__(
        self,
        name: str,
        max_load_mw: float = 250.0,
        min_load_pct: float = 0.20,
        power_to_heat_ratio: float | None = None,
    ) -> None:
        super().__init__(
            name=name,
            grade="high",
            source_type="new",
            max_load_mw=max_load_mw,
            min_load_pct=min_load_pct,
            ramp_rate_pct_per_h=0.50,  # 50 %/h -- gas turbine, fast
            efficiency=0.85,
            fuel_type="natural_gas",
            emission_factor_tCO2_per_MWh=0.20,
        )
        # 燃机 P/H 比——可从技术目录覆盖（SourceParams.power_to_heat_ratio）
        self._power_to_heat_ratio = power_to_heat_ratio

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        return self._efficiency

    def feasible_region(self) -> ConvexHull:
        """Gas-turbine CHP feasible region in (P_e, P_h) plane [MW].

        Trapezoid defined by four constraints (A @ [P_e, P_h] <= b):
          P_e <= alpha*P_h                     (upper bound)
          P_e >= alpha*0.8*P_h                 (lower bound)
          P_h <= P_h_max                       (capacity cap)
          P_h >= P_h_min                       (minimum load)
        where alpha approx 0.60 (gas-turbine power-to-heat ratio).
        """
        P_h_max = self._max_load_mw
        P_h_min = self._max_load_mw * self._min_load_pct
        alpha = (
            0.60
            if self._power_to_heat_ratio is None
            else self._power_to_heat_ratio
        )  # gas turbine P/H ratio

        return ConvexHull(
            A=[
                [1.0, -alpha],            # P_e <= alpha*P_h  (upper bound)
                [-1.0, alpha * 0.8],      # P_e >= alpha*0.8*P_h (lower bound)
                [0.0, 1.0],               # P_h <= P_h_max
                [0.0, -1.0],              # P_h >= P_h_min
            ],
            b=[0.0, 0.0, P_h_max, -P_h_min],
        )


# ---------------------------------------------------------------------------
# Gas Boiler
# ---------------------------------------------------------------------------

class GasBoiler(HeatSource):
    """Natural gas hot-water boiler -- fast-ramping peaking unit.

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
    """Electric resistance boiler -- eta approx 0.99, full modulation range.

    References: B5 sec 5.1.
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


# ---------------------------------------------------------------------------
# Air-Source Heat Pump
# ---------------------------------------------------------------------------

class AirSourceHP(HeatSource):
    """Air-source heat pump with ambient-temperature-dependent COP.

    COP = f(T_ambient) via 1D piecewise linear interpolation.
    Max load derates linearly below T_ref per Bischi 2014.

    References: B1 Eq. (1-3), B6.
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
            efficiency=0.0,  # overridden -- COP not a fixed eta
            fuel_type=None,
            emission_factor_tCO2_per_MWh=0.0,
            derating_k=bischi_k,
            derating_t_ref=bischi_T_ref,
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
            # Carnot correction: COP(T_supply) = COP_design x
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
        """Air-source HP output drops at low ambient temperatures.

        Delegates to base class Bischi 2014 derating via _derating_k and
        _derating_t_ref, which are set from bischi_k / bischi_T_ref at init.
        """
        return super().max_load(T_ambient)


# ---------------------------------------------------------------------------
# Water-Source Heat Pump
# ---------------------------------------------------------------------------

class WaterSourceHP(HeatSource):
    """Water-source heat pump with source-temperature-dependent COP.

    Stable COP due to narrow source temperature range (2-20 deg C).
    1D piecewise linear COP curve.  No Bischi derating -- water source
    temperature is assumed available year-round.

    References: B1 Eq. (1-3).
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


# ---------------------------------------------------------------------------
# Ground-Source Heat Pump
# ---------------------------------------------------------------------------

class GroundSourceHP(WaterSourceHP):
    """Ground-source heat pump with stable underground source temperature.

    COP is high and stable year-round because the ground temperature
    below 10 m remains nearly constant (10–15 °C).  Uses the Staffell
    2012 quadratic COP model::

        COP = 8.77 − 0.150 · ΔT + 0.000734 · ΔT²

    where ΔT = T_supply − T_ground (both in °C).  No Bischi derating —
    the ground source temperature is stable regardless of ambient air.

    Siting uses ``borehole_available`` in ``SitingConstraints`` (shared
    with BTES borehole storage).

    References: B1 Eq. (1-3) — Staffell 2012 COP model.
    Cheng et al. 2020 — 同里/通州低碳社区 GSHP 实证.
    """

    # Staffell 2012 quadratic COP coefficients: COP = a + b·ΔT + c·ΔT²
    _COP_A = 8.77
    _COP_B = -0.150
    _COP_C = 0.000734
    # Ground temperature at 10+ m depth (annual constant)
    _T_GROUND = 12.0

    def __init__(
        self,
        name: str,
        max_load_mw: float = 20.0,
        T_supply_design: float = 75.0,
    ) -> None:
        # Initialize as WaterSourceHP (stable source, no Bischi derating)
        super().__init__(
            name=name,
            max_load_mw=max_load_mw,
            cop_breakpoints=[12.0],  # unused — quadratic model overrides
            cop_values=[4.0],        # placeholder
        )
        self.T_supply_design = T_supply_design

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        """COP via Staffell 2012 quadratic model.

        COP = 8.77 − 0.150·ΔT + 0.000734·ΔT², ΔT = T_supply − 12°C.
        Ground temperature is stable — T_ambient is ignored.
        """
        T_hot = T_supply if T_supply is not None else self.T_supply_design
        delta_T = T_hot - self._T_GROUND
        cop = (
            self._COP_A
            + self._COP_B * delta_T
            + self._COP_C * delta_T * delta_T
        )
        return max(cop, 1.0)  # physical floor: COP ≥ 1


# ---------------------------------------------------------------------------
# Solar Thermal
# ---------------------------------------------------------------------------

class SolarThermal(HeatSource):
    """Flat-plate solar thermal collector array.

    Output depends on solar irradiance via HWB equation:
      Q = A_c x [F_R(ta) x I_solar - F_R U_L x (T_avg - T_ambient)]

    References: B3 Eq. (1-2).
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
        self.fr_ta = fr_ta          # F_R(ta) -- optical efficiency
        self.fr_ul = fr_ul          # F_R U_L -- thermal loss coefficient [W/(m2.K)]

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        return self.fr_ta

    def max_load(self, T_ambient: float | None = None,
                 I_solar_W_per_m2: float | None = None) -> float:
        """HWB equation: Q = A_c x [F_R(ta).I - F_R U_L.(T_avg - T_ambient)].

        Without irradiance argument, returns 0 (safe nighttime/winter default).
        """
        if I_solar_W_per_m2 is None or I_solar_W_per_m2 <= 0.0:
            return 0.0
        T_amb = T_ambient if T_ambient is not None else 10.0
        T_avg = 50.0  # typical collector operating temperature [deg C]
        dT = max(T_avg - T_amb, 0.0)
        Q_W_per_m2 = self.fr_ta * I_solar_W_per_m2 - self.fr_ul * dT
        Q_W = max(0.0, Q_W_per_m2) * self.collector_area_m2
        return min(Q_W / 1_000_000.0, self._max_load_mw)  # W -> MW, cap at nominal


# ---------------------------------------------------------------------------
# Industrial Waste Heat
# ---------------------------------------------------------------------------

class IndustrialWasteHeat(HeatSource):
    """Industrial waste heat recovery -- stable output, process schedule.

    References: B5 sec 5.2.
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
            ramp_rate_pct_per_h=0.10,  # 10 %/h -- process-coupled, slow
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
    """Biomass-fired hot-water boiler -- carbon-neutral fuel.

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
            ramp_rate_pct_per_h=0.08,  # 8 %/h -- solid fuel, slower
            efficiency=0.82,
            fuel_type="biomass",
            emission_factor_tCO2_per_MWh=0.0,  # carbon-neutral (IPCC)
        )

    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float:
        return self._efficiency
