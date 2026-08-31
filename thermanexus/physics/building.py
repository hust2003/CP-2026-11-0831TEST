"""1R1C 建筑热动态模型。

单热阻、单热容集总参数模型，包含五项热流分量：
传热、通风、太阳得热、内部得热以及集中供热系统的供热量。

参考文献
----------
ISO 13790:2008——建筑能效——空间供暖和制冷的能耗计算
    （简化逐时法）。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# ---------------------------------------------------------------------------
# Physical constants
# ---------------------------------------------------------------------------

RHO_AIR = 1.20        # kg/m3, air density at ~20 °C
CP_AIR = 1.005         # kJ/(kg·K), specific heat capacity of air
RHO_CP = RHO_AIR * CP_AIR  # kJ/(m3·K), volumetric heat capacity of air

# ---------------------------------------------------------------------------
# BuildingParams
# ---------------------------------------------------------------------------


@dataclass
class BuildingParams:
    """Parameters for a single building or aggregated building cluster.

    All fields have sensible defaults so that callers can override only
    what differs from the archetype baseline.

    Notes
    -----
    - ``ach_total`` combines infiltration and mechanical ventilation into a single
      equivalent air change rate. This is consistent with the ISO 13790
      simplified hourly method.
    - ``internal_gains_W_per_m2`` lumps occupants, lighting, and plug loads
      into one average density. Temporal variation is handled by the
      occupancy/equipment schedule in ``data/demand.py``, not by the
      building physics module itself.
    """

    # ---- geometry ---------------------------------------------------------
    floor_area_m2: float = 100.0
    """Heated floor area [m2]."""

    envelope_area_m2: float = 250.0
    """Total envelope surface area in contact with outdoor air [m2]."""

    volume_m3: float = 300.0
    """Heated building volume [m3]."""

    # ---- thermal envelope -------------------------------------------------
    U_wall_W_per_m2K: float = 1.0
    """Area-weighted average envelope U-value [W/(m2·K)]."""

    shgc: float = 0.6
    """Solar Heat Gain Coefficient of windows (dimensionless, 0–1)."""

    window_to_wall_ratio: float = 0.2
    """Ratio of window area to envelope area (dimensionless)."""

    # Orientation-decomposed solar gain (Sprint 3)
    wwr_east: float | None = None
    """East-facing window-to-wall ratio (dimensionless)."""
    shgc_east: float | None = None
    """East-facing solar heat gain coefficient (dimensionless)."""
    wwr_south: float | None = None
    """South-facing window-to-wall ratio (dimensionless)."""
    shgc_south: float | None = None
    """South-facing solar heat gain coefficient (dimensionless)."""
    wwr_west: float | None = None
    """West-facing window-to-wall ratio (dimensionless)."""
    shgc_west: float | None = None
    """West-facing solar heat gain coefficient (dimensionless)."""
    wwr_north: float | None = None
    """North-facing window-to-wall ratio (dimensionless)."""
    shgc_north: float | None = None
    """North-facing solar heat gain coefficient (dimensionless)."""
    wwr_roof: float | None = None
    """Roof window-to-envelope ratio (dimensionless)."""
    shgc_roof: float | None = None
    """Roof solar heat gain coefficient (dimensionless)."""

    # ---- ventilation ------------------------------------------------------
    ach_total: float = 0.5
    """Total air change rate (infiltration + mechanical ventilation) [1/h].
    Typical values: 0.3 (tight envelope, residential), 0.5 (standard),
    1.0–2.0 (commercial with mechanical ventilation)."""

    # ---- internal gains ---------------------------------------------------
    internal_gains_W_per_m2: float = 5.0  # noqa: N815
    """Average internal heat gain density from occupants, lighting, and
    equipment [W/m2 floor area]. Typical values: 3–5 (residential),
    10–20 (commercial), 20–50 (industrial). Temporal variation is applied
    by the demand module via a dimensionless schedule factor."""

    # ---- thermal mass -----------------------------------------------------
    thermal_mass_kJ_per_m2K: float = 200.0  # noqa: N815
    """Effective thermal capacitance per unit floor area [kJ/(m2·K)].
    Determines the building time constant:
    τ = thermal_mass_kJ_per_m2K × floor_area_m2
        / (U_wall × envelope_area_m2 + RHO_CP × ach_total × volume_m3)
    Typical τ: ~150 h (heavy), ~40 h (light)."""

    # ---- comfort ----------------------------------------------------------
    T_indoor_setpoint: float = 20.0
    """Indoor air temperature setpoint [°C]."""

    # ---- 热负荷修正率（教材式1-14，默认0=不修正，向后兼容）----
    # Q'₁ = (1+x_jx)(1+x_g)·ΣαKF(t_n−t_w')(1+x_ch+x_f)
    x_ch: float = 0.0
    """朝向修正率（北0~10%，南-15~-30%）."""
    x_f: float = 0.0
    """风力附加率（5~10%，不避风高地/河边/海岸/旷野）."""
    x_g: float = 0.0
    """高度附加率（>4m每米+2%，总≤15%）."""
    x_jx: float = 0.0
    """间歇附加率（仅白天使用+20%，不经常使用+30%）."""

    # ---- 冷风渗透缝隙法（教材式1-15/1-16，默认0=不计算）----
    crack_length_m: float = 0.0
    """缝隙总长度 [m]（所有门窗/外门缝隙之和）。"""
    crack_width_mm: float = 0.0
    """缝隙宽度 [mm]（典型0.5~2mm）。"""
    crack_orientation_factor: float = 1.0
    """朝向修正系数 n（查附录1-6）。"""


# ---------------------------------------------------------------------------
# Building1R1C
# ---------------------------------------------------------------------------


@dataclass
class Building1R1C:
    """1R1C lumped-parameter building thermal model.

    The five-flux heat balance at steady state is::

        Q_supply = Q_transmission + Q_ventilation − Q_solar − Q_internal

    where all terms are in kW (heating convention: positive = heat flow
    into the building). The model is *steady-state* — thermal dynamics
    (dT_in/dt) are handled by the comfort constraint in the optimization
    layer, not here.

    Parameters
    ----------
    params : BuildingParams
        Building geometry and thermal properties.
    """

    params: BuildingParams

    # -- component fluxes ---------------------------------------------------

    def transmission_loss(  # noqa: N803
        self,
        T_outdoor: float,  # noqa: N803
        T_indoor_setpoint: float | None = None,  # noqa: N803
    ) -> float:
        """Envelope transmission heat loss [kW].

        Q_trans = U_wall × A_envelope × (T_in − T_out) / 1000

        Parameters
        ----------
        T_outdoor : float
            Outdoor air temperature [°C].
        T_indoor_setpoint : float or None
            Indoor air temperature [°C].  When ``None`` (default), uses
            ``self.params.T_indoor_setpoint``.  Pass a per-hour value to
            model time-varying setpoints (e.g. southern intermittent-heating
            night setback).
        """
        t_in = (
            self.params.T_indoor_setpoint
            if T_indoor_setpoint is None
            else T_indoor_setpoint
        )
        dt = t_in - T_outdoor
        return self.params.U_wall_W_per_m2K * self.params.envelope_area_m2 * max(dt, 0.0) / 1000.0

    def ventilation_loss(  # noqa: N803
        self,
        T_outdoor: float,  # noqa: N803
        T_indoor_setpoint: float | None = None,  # noqa: N803
    ) -> float:
        """Ventilation (infiltration + mechanical) heat loss [kW].

        Q_vent = ρ·cp × ACH × V × (T_in − T_out) / 3600

        单位口径（2026-08-16 P1-1 修复）：``RHO_CP = ρ·cp`` 为
        kJ/(m³·K)，ACH×V 为 m³/h——乘积是 kJ/(K·h)，换算 kW/K 需除
        **3600**（1 kJ/h = 1/3600 kW）。旧实现除 1000（kW 与 kJ/h 混淆）
        使通风项高估 3.6×——供热需求与 sim 2R1C 导纳
        （``envelope_to_rc`` 的 ``g_inf = V·ACH·ρcp/3600``）不一致，
        LP-sim 闭环口径偏差根因之一。``cooling_load`` 已于 2026-08-15
        修正为 /3600，本函数同口径对齐（``demand_profile`` 同步）。
        """
        t_in = (
            self.params.T_indoor_setpoint
            if T_indoor_setpoint is None
            else T_indoor_setpoint
        )
        dt = t_in - T_outdoor
        # 缝隙法（教材式1-15/1-16）——crack_infiltration 内部处理 dt ≤ 0
        crack_loss = self.crack_infiltration(T_outdoor, T_indoor_setpoint)
        return RHO_CP * self.params.ach_total * self.params.volume_m3 * max(dt, 0.0) / 3600.0 + crack_loss

    def crack_infiltration(  # noqa: N803
        self,
        T_outdoor: float,  # noqa: N803
        T_indoor_setpoint: float | None = None,  # noqa: N803
    ) -> float:
        """缝隙法冷风渗透热损失 [kW]（教材式1-15/1-16）。

        V = L·l·n  （每米渗透量 × 缝隙长度 × 朝向修正系数）
        Q_crack = ρ·cp·V·ΔT / 3600

        教材表1-7给出每米缝隙渗透量 L [m³/(m·h·m)] 与缝隙宽度的
        关系。简化取 L ≈ 0.5·crack_width_mm（量级与教材表1-7一致）。

        Parameters
        ----------
        T_outdoor : float
            Outdoor air temperature [°C].
        T_indoor_setpoint : float or None
            Indoor air temperature [°C].  When ``None`` (default), uses
            ``self.params.T_indoor_setpoint``.

        Returns
        -------
        float
            Crack infiltration heat loss [kW].  Returns 0.0 when
            ``crack_length_m`` or ``crack_width_mm`` ≤ 0, or when
            T_outdoor ≥ T_indoor (no heating demand from infiltration).
        """
        if self.params.crack_length_m <= 0 or self.params.crack_width_mm <= 0:
            return 0.0
        t_in = (
            self.params.T_indoor_setpoint
            if T_indoor_setpoint is None
            else T_indoor_setpoint
        )
        dt = t_in - T_outdoor
        if dt <= 0:
            return 0.0
        # 每米缝隙渗透量 L [m³/(m·h·m)] — 与缝隙宽度相关
        # 简化：L ≈ 0.5·crack_width_mm [m³/(m·h·m)]（教材表1-7量级）
        L_per_m = 0.5 * self.params.crack_width_mm
        V = L_per_m * self.params.crack_length_m * self.params.crack_orientation_factor
        return RHO_CP * V * dt / 3600.0

    def solar_gain(
        self,
        I_solar_W_per_m2: float,  # noqa: N803
        I_solar_ori: dict[str, float] | None = None,  # noqa: N803
    ) -> float:
        """Solar heat gain through windows [kW].

        If ``I_solar_ori`` is provided and orientation fields are set on
        ``self.params``, computes per-orientation gains. Otherwise falls
        back to the lumped formula Q_solar = SHGC * WWR * A_envelope * I_solar / 1000.

        Parameters
        ----------
        I_solar_W_per_m2 : float
            Global horizontal irradiance on the building facade [W/m2].
        I_solar_ori : dict[str, float] | None
            Orientation-decomposed irradiance [W/m2] keyed by
            ``"east"``, ``"south"``, ``"west"``, ``"north"``, ``"roof"``.
        """
        if I_solar_ori is not None and self.params.wwr_south is not None:
            total = 0.0
            orientations = ["east", "south", "west", "north", "roof"]
            for ori in orientations:
                wwr = getattr(self.params, f"wwr_{ori}", None)
                shgc = getattr(self.params, f"shgc_{ori}", None)
                irrad = I_solar_ori.get(ori, 0.0)
                if wwr is not None and shgc is not None and wwr > 0:
                    window_area = wwr * self.params.envelope_area_m2 / len(orientations)
                    total += shgc * window_area * irrad / 1000.0
            return total

        # Fallback: lumped formula
        a_window = self.params.window_to_wall_ratio * self.params.envelope_area_m2
        return self.params.shgc * a_window * I_solar_W_per_m2 / 1000.0

    def internal_gains(self, schedule_factor: float = 1.0) -> float:
        """Internal heat gains from occupants, lighting, and equipment [kW].

        Q_int = q_density × A_floor × schedule_factor / 1000

        ``schedule_factor`` in [0, 1] captures temporal variation
        (hour-of-day, weekday/weekend). Default 1.0 = full occupancy.
        """
        return (
            self.params.internal_gains_W_per_m2
            * self.params.floor_area_m2
            * schedule_factor
            / 1000.0
        )

    # -- 热负荷修正率（教材式1-14）----------------------------------------------

    def correction_factor(self) -> float:
        """热负荷修正率乘数（教材式1-14）。

        Q'₁ = (1+x_jx)(1+x_g)·ΣαKF(t_n−t_w')(1+x_ch+x_f)

        四项修正率（x_ch/x_f/x_g/x_jx）默认 0.0——``correction_factor()``
        恒为 1.0，对旧场景（无修正率字段）位级兼容。

        Returns
        -------
        float
            无量纲乘数，≥ 0。
        """
        return (
            (1 + self.params.x_jx)
            * (1 + self.params.x_g)
            * (1 + self.params.x_ch + self.params.x_f)
        )

    # -- net demand ---------------------------------------------------------

    def net_heat_demand(
        self,
        T_outdoor: float,  # noqa: N803
        I_solar_W_per_m2: float = 0.0,  # noqa: N803
        schedule_factor: float = 1.0,
        I_solar_ori: dict[str, float] | None = None,  # noqa: N803
        T_indoor_setpoint: float | None = None,  # noqa: N803
    ) -> float:
        """Net space-heating demand at a single time step [kW].

        Q_net = max(transmission + ventilation − solar − internal, 0)
              × correction_factor()

        Clamped to zero because the building cannot export excess solar
        or internal gains back to the district heating network.  The
        correction factor applies the textbook Eq. (1-14) four-term
        multiplier (朝向/风力/高度/间歇) to the net demand.

        Parameters
        ----------
        T_outdoor : float
            Outdoor air temperature [°C].
        I_solar_W_per_m2 : float
            Global horizontal irradiance on the building facade [W/m²].
        schedule_factor : float
            Dimensionless occupancy/equipment schedule factor in [0, 1].
        I_solar_ori : dict[str, float] or None
            Orientation-decomposed irradiance [W/m²].
        T_indoor_setpoint : float or None
            Indoor air setpoint [°C].  When ``None`` (default), uses
            ``self.params.T_indoor_setpoint``.  Pass a per-hour value to
            model time-varying setpoints (e.g. southern intermittent-heating
            night setback).
        """
        loss = self.transmission_loss(T_outdoor, T_indoor_setpoint) + self.ventilation_loss(
            T_outdoor, T_indoor_setpoint
        )
        gain = (
            self.solar_gain(I_solar_W_per_m2, I_solar_ori=I_solar_ori)
            + self.internal_gains(schedule_factor)
        )
        return max(loss - gain, 0.0) * self.correction_factor()

    def cooling_load(  # noqa: N803
        self,
        T_outdoor: float,  # noqa: N803
        I_solar_W_per_m2: float = 0.0,  # noqa: N803
        schedule_factor: float = 1.0,
        I_solar_ori: dict[str, float] | None = None,  # noqa: N803
        T_indoor_setpoint: float | None = None,  # noqa: N803
        ach_factor: float = 1.0,
    ) -> float:
        """夏季供冷负荷 [kW]——维持设定温度需移除的热量（B3 2026-08-08）。

        Q_cool = max(围护传入热 + 通风传入热 + 太阳增益 + 内热增益, 0)

        与 ``net_heat_demand`` 对偶：热天（T_out > t_in）围护传导与通风为
        传入热（正），叠加太阳与内热增益 = 空间得热——需溴化锂吸收制冷
        移除；冷天（T_out < t_in）传出热抵消增益 → 截断为 0。``net_heat_demand``
        内部把负值截断为 0（建筑不能向管网反供），冷却信号在此恢复
        （B3 夏季供冷热需求的数据源）。

        Parameters
        ----------
        ach_factor : float
            制冷季通风折减系数（2026-08-14 需求模型校准）——空调运行期
            机械通风按新风量+热回收等效 ACH 折算，仅缩放 RHO_CP·ACH·V
            通风项（围护 U、太阳、内热不折减）。默认 1.0 = 采暖季全量
            ACH（旧行为，位级兼容）；``thermanexus.data.demand`` 冷却路径
            传 0.4（``_COOLING_ACH_FACTOR``，与 thermasim 侧同步）。
        """
        t_in = (
            self.params.T_indoor_setpoint
            if T_indoor_setpoint is None
            else T_indoor_setpoint
        )
        # 围护 + 通风传入热系数（与 transmission/ventilation_loss 的
        # max(dt, 0) 对偶——不截断负向，热天为正）。通风项按 ach_factor
        # 折减（制冷运行等效 ACH，见 docstring）。
        # 2026-08-15 单位修正（二次）：围护 U·A 是 W/K（→kW/K ÷1000）、
        # 通风 RHO_CP·ACH·V 是 kJ/(K·h)（→kW/K ÷3600）——**分别换算**。
        # 旧实现两项共除 /1000（通风高估 3.6×）；第一次修正（通风额外
        # ÷3600/1000）又低估（丢失 3.6×）。本版与 sim 2R1C 的
        # g_inf（V·ACH·ρcp/3600×0.4）精确同口径。采暖侧 ventilation_loss
        # 沿用历史 /1000（单位近似——影响全链数字，待统一评估，P1）。
        envelope_flow = (
            self.params.U_wall_W_per_m2K * self.params.envelope_area_m2 / 1000.0
            + RHO_CP
            * self.params.ach_total
            * self.params.volume_m3
            * ach_factor
            / 3600.0
        )
        inflow = envelope_flow * (T_outdoor - t_in)
        gain = (
            self.solar_gain(I_solar_W_per_m2, I_solar_ori=I_solar_ori)
            + self.internal_gains(schedule_factor)
        )
        return max(inflow + gain, 0.0)

    # -- 地板辐射地表面温度（教材§2 式2-13）-------------------------------

    def floor_surface_temp(
        self,
        t_supply: float,
        t_indoor: float | None = None,
        flow_rate_kg_s: float = 1.0,
    ) -> float:
        """地板辐射地表面平均温度 [°C]（教材§2 式2-13）。

        精确公式（式2-13）::

            t_pj = t_n + 9.82 · (q_x / 100)^0.969

        其中 q_x 为单位面积散热量 [W/m2]。简化估算时用地表面温度
        ≈ 供水温度 − 沿盘管温降（典型 5°C）。

        本方法采用简化模型——更精确的模型需要地板层热阻参数
        （管间距、填充层厚度、面层材料），由 ``BuildingSpec`` 扩展
        字段提供时再切换。

        Parameters
        ----------
        t_supply : float
           地板盘管供水温度 [°C]（典型 35~45°C）。
        t_indoor : float or None
            室内温度 [°C]。``None`` 时用 ``self.params.T_indoor_setpoint``。
        flow_rate_kg_s : float
            盘管流量 [kg/s]（默认 1.0）。保留供未来精确模型使用，
            当前简化模型未消费。

        Returns
        -------
        float
            地表面平均温度 [°C]。

        References
        ----------
        教材§2 表1-13 地表面温度限值：
            - 人员长期停留区域：≤ 29°C
            - 人员短期停留区域：≤ 32°C
            - 无人区域：≤ 42°C
        """
        # 简化模型：地表面温度 ≈ 供水温度 − 沿盘管温降（典型 5°C）。
        # ``flow_rate_kg_s`` 预留——精确模型下温降与流量负相关。
        _ = t_indoor  # 精确模型使用；简化模型忽略
        _ = flow_rate_kg_s
        return t_supply - 5.0

    def demand_profile(
        self,
        T_outdoor: np.ndarray,  # noqa: N803
        I_solar_W_per_m2: np.ndarray | None = None,  # noqa: N803
        schedule_factor: np.ndarray | None = None,
        T_indoor_setpoint: float | np.ndarray | None = None,  # noqa: N803
    ) -> np.ndarray:
        """Hourly net space-heating demand time series [kW].

        Parameters
        ----------
        T_outdoor : np.ndarray, shape (n_hours,)
            Outdoor air temperature [°C] for each hour.
        I_solar_W_per_m2 : np.ndarray, shape (n_hours,), optional
            Global horizontal irradiance on the building facade [W/m2].
            If None, assumed zero.
        schedule_factor : np.ndarray, shape (n_hours,), optional
            Dimensionless occupancy/equipment schedule in [0, 1].
            If None, assumed 1.0 for all hours.
        T_indoor_setpoint : float, np.ndarray, or None
            Indoor air setpoint [°C].  Either a scalar (constant setpoint)
            or an array of shape (n_hours,) for a time-varying setpoint
            (e.g. southern intermittent-heating night setback).  When
            ``None`` (default), uses ``self.params.T_indoor_setpoint``.

        Returns
        -------
        demand : np.ndarray, shape (n_hours,)
            Net heating demand [kW] per hour. Clamped to ≥ 0.
        """
        n = len(T_outdoor)
        solar = I_solar_W_per_m2 if I_solar_W_per_m2 is not None else np.zeros(n)
        sched = schedule_factor if schedule_factor is not None else np.ones(n)
        if T_indoor_setpoint is None:
            t_in = np.full(n, self.params.T_indoor_setpoint)
        else:
            t_in = np.asarray(T_indoor_setpoint, dtype=float)

        loss = (
            self.params.U_wall_W_per_m2K
            * self.params.envelope_area_m2
            * np.maximum(t_in - T_outdoor, 0.0)
            / 1000.0
            + RHO_CP
            * self.params.ach_total
            * self.params.volume_m3
            * np.maximum(t_in - T_outdoor, 0.0)
            / 3600.0
        )

        a_window = self.params.window_to_wall_ratio * self.params.envelope_area_m2
        gain = (
            self.params.shgc * a_window * solar
            + self.params.internal_gains_W_per_m2
            * self.params.floor_area_m2
            * sched
        ) / 1000.0

        return np.asarray(np.maximum(loss - gain, 0.0))


# ---------------------------------------------------------------------------
# BuildingArchetype — predefined parameter sets
# ---------------------------------------------------------------------------


def _make_heavy() -> BuildingParams:
    """Residential building with heavy thermal mass (τ ~ 150 h).

    Typical of Chinese northern city residential stock: brick-concrete
    construction, single-pane windows, moderate insulation.
    """
    return BuildingParams(
        floor_area_m2=100.0,
        envelope_area_m2=250.0,
        volume_m3=300.0,
        U_wall_W_per_m2K=1.0,
        shgc=0.6,
        window_to_wall_ratio=0.2,
        ach_total=0.3,
        internal_gains_W_per_m2=3.0,
        thermal_mass_kJ_per_m2K=300.0,
    )


def _make_light() -> BuildingParams:
    """Residential building with light thermal mass (τ ~ 40 h).

    Typical of modern construction: steel-frame, curtain-wall facade,
    lower thermal storage capacity.
    """
    return BuildingParams(
        floor_area_m2=100.0,
        envelope_area_m2=250.0,
        volume_m3=300.0,
        U_wall_W_per_m2K=0.8,
        shgc=0.5,
        window_to_wall_ratio=0.3,
        ach_total=0.5,
        internal_gains_W_per_m2=4.0,
        thermal_mass_kJ_per_m2K=80.0,
    )


def _make_commercial() -> BuildingParams:
    """Commercial building (office/retail).

    Higher internal gains, higher ventilation rate, larger windows.
    """
    return BuildingParams(
        floor_area_m2=500.0,
        envelope_area_m2=900.0,
        volume_m3=1800.0,
        U_wall_W_per_m2K=0.6,
        shgc=0.4,
        window_to_wall_ratio=0.4,
        ach_total=1.0,
        internal_gains_W_per_m2=15.0,
        thermal_mass_kJ_per_m2K=150.0,
    )


def _make_industrial() -> BuildingParams:
    """Industrial building (workshop/warehouse).

    High internal gains, high ventilation, low thermal sensitivity.
    """
    return BuildingParams(
        floor_area_m2=2000.0,
        envelope_area_m2=4000.0,
        volume_m3=12000.0,
        U_wall_W_per_m2K=0.5,
        shgc=0.3,
        window_to_wall_ratio=0.1,
        ach_total=2.0,
        internal_gains_W_per_m2=30.0,
        thermal_mass_kJ_per_m2K=100.0,
        T_indoor_setpoint=16.0,
    )


def _make_southern_residential() -> BuildingParams:
    """Southern China new-build high-comfort residential (τ ~ 60 h).

    Hot-summer-cold-winter zone, GB 55015-2021 compliant new construction.
    Better envelope insulation than northern stock, larger windows for
    daylight, moderate thermal mass. Summer shading constrains SHGC below
    northern values despite winter solar benefit.

    References
    ----------
    JGJ 134-2010 夏热冬冷地区居住建筑节能设计标准
    GB 55015-2021 建筑节能与可再生能源利用通用规范
    """
    return BuildingParams(
        floor_area_m2=100.0,
        envelope_area_m2=250.0,
        volume_m3=300.0,
        U_wall_W_per_m2K=0.6,
        shgc=0.45,
        window_to_wall_ratio=0.35,
        ach_total=0.4,
        internal_gains_W_per_m2=5.0,
        thermal_mass_kJ_per_m2K=120.0,
        T_indoor_setpoint=20.0,
    )


def _make_southern_commercial() -> BuildingParams:
    """Southern China new-build commercial (office/retail, τ ~ 40 h).

    Hot-summer-cold-winter zone, GB 50189 compliant. Higher internal gains
    from equipment and occupancy, mechanical ventilation with heat recovery
    (lower effective ACH), strong summer shading constraint.
    """
    return BuildingParams(
        floor_area_m2=500.0,
        envelope_area_m2=900.0,
        volume_m3=1800.0,
        U_wall_W_per_m2K=0.5,
        shgc=0.35,
        window_to_wall_ratio=0.45,
        ach_total=0.8,
        internal_gains_W_per_m2=20.0,
        thermal_mass_kJ_per_m2K=100.0,
        T_indoor_setpoint=20.0,
    )


# Public lookup — keyed by archetype name used in scenario JSON.
ARCHETYPES: dict[str, BuildingParams] = {
    "residential_heavy": _make_heavy(),
    "residential_light": _make_light(),
    "commercial": _make_commercial(),
    "industrial": _make_industrial(),
    "southern_residential": _make_southern_residential(),
    "southern_commercial": _make_southern_commercial(),
}
"""Predefined building archetype parameter sets.

Keys match the ``building_type`` enum used in scenario JSON and the LLM
function-calling tools. Callers can retrieve a copy via
``BuildingParams(**dataclasses.asdict(ARCHETYPES[name]))`` if they need
to override individual fields.

Climate zone mapping
--------------------
- **Northern (严寒/寒冷)** — residential_heavy, residential_light, commercial, industrial
- **Southern (夏热冬冷)** — southern_residential, southern_commercial

Southern archetypes differ from northern in:
- Lower wall U-value (0.5–0.6 vs 0.8–1.0) — tighter envelope per GB 55015
- Lower SHGC (0.35–0.45 vs 0.5–0.6) — summer shading constraint dominates
- Higher window-to-wall ratio (0.35–0.45 vs 0.2–0.3) — modern design preference
- Better airtightness (ACH 0.4 vs 0.3–0.5) — new-build standard
- Higher internal gains (5 vs 3 W/m² residential) — high-comfort occupancy
- Moderate thermal mass (100–120 vs 80–300) — modern lightweight construction
"""
