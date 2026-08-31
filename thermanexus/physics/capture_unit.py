"""碳捕集单元——MEA 吸收物理模型。

纯物理计算。零 Pyomo 依赖。提供热需求、电力需求和
热回收系数，供 optimization/constraints/_capture.py 消费。

约束构建（Pyomo Var/Constraint）已迁入
optimization/constraints/_capture.py。

参考文献
----------
G1——MEA 燃烧后捕集：再生热、功率、热回收
    （Beiron 2023, Garcia-Mario24 2024）
"""

from __future__ import annotations


class CarbonCaptureUnit:
    """MEA absorption carbon capture unit.

    Captures CO2 from flue gas of combustion-based heat sources (coal CHP,
    gas boiler, biomass boiler).  The regeneration process consumes
    low-pressure steam (heat) and electricity; ~65% of regeneration heat
    can be recovered into the district heating network.

    All energy quantities in MW.  CO2 quantities in tonnes.
    """

    def __init__(
        self,
        capture_rate: float = 0.90,
        regeneration_heat_gj_per_tco2: float = 3.0,
        electricity_mwh_per_tco2: float = 0.30,
        heat_recovery_fraction: float = 0.65,
    ) -> None:
        """
        Parameters
        ----------
        capture_rate : float
            Fraction of CO2 captured from flue gas (0-1).
        regeneration_heat_gj_per_tco2 : float
            Thermal energy for solvent regeneration [GJ/tCO2].
            Typical MEA: 3.0-4.0 GJ/tCO2.
        electricity_mwh_per_tco2 : float
            Electrical energy for fans, pumps, compression [MWh/tCO2].
            Typical: 0.25-0.35 MWh/tCO2.
        heat_recovery_fraction : float
            Fraction of regeneration heat recoverable for DH [0-1].
            Beiron 2023 reports 65% recoverable.
        """
        self.capture_rate = capture_rate
        self.regeneration_heat_gj_per_tco2 = regeneration_heat_gj_per_tco2
        self.electricity_mwh_per_tco2 = electricity_mwh_per_tco2
        self.heat_recovery_fraction = heat_recovery_fraction

    def heat_demand_mw(self, co2_captured_t: float) -> float:
        """Regeneration heat demand [MW] = m_CO2 * q_regen / 3.6.

        Converts GJ/tCO2 -> MWh/tCO2 (divide by 3.6), then multiplies by capture
        rate in tCO2/h to get MW.
        """
        return co2_captured_t * self.regeneration_heat_gj_per_tco2 / 3.6

    def electricity_demand_mw(self, co2_captured_t: float) -> float:
        """Auxiliary electricity demand [MW]."""
        return co2_captured_t * self.electricity_mwh_per_tco2

    def recovered_heat_mw(self, co2_captured_t: float) -> float:
        """Heat recovered to DH network [MW].

        Q_recovered = heat_demand * heat_recovery_fraction (G1 Eq. 4).
        """
        return self.heat_demand_mw(co2_captured_t) * self.heat_recovery_fraction
