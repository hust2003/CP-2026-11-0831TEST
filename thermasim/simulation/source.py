"""热源模型 —— 非线性 COP、爬坡约束、环境温度降额。

提供 HeatSourceModel，一个瞬态热源仿真器，刻画 COP 对环境温度、
供水温度和部分负荷率的非线性依赖。化石燃料热源使用恒定效率。

入参直接接受 ``contracts.sim_spec.SourceSpec``（物理规格），
不再依赖 thermanexus 的 ``SourceParams``（含 capex/opex 等优化字段）。
"""

from contracts.sim_spec import SourceSpec


class HeatSourceModel:
    """Transient heat source simulator with nonlinear COP and ramp constraints.

    Parameters
    ----------
    spec : SourceSpec
        Physical source specification (capacity, efficiency/COP, ramp, etc.).
    T_supply_design : float
        Design supply temperature [°C].  Default 75.0.

    Notes
    -----
    COP model (heat pumps, ``fuel_type is None``):

        COP(T_supply, T_amb) = eta_carnot * COP_carnot * eta_cycle

    where COP_carnot = T_supply_K / (T_supply_K - T_amb_K) and
    *eta_carnot* = 1.0, *eta_cycle* = 0.5 by default.  Part-load
    correction:

        COP_pl = COP * (0.85 + 0.15 * PLR)   for PLR > 0.2
        COP_pl = COP * 0.7                    for PLR <= 0.2

    Fossil-fuel sources use constant efficiency from *spec*.
    """

    _KELVIN = 273.15
    _T_REF: float = -15.0  # Reference temperature for capacity derating [°C]
    _K_DERATE: float = 0.02  # Derating coefficient [1/K]

    def __init__(self, spec: SourceSpec, T_supply_design: float = 75.0) -> None:
        self._name = spec.source_id
        self._spec = spec
        self._capacity_mw = float(spec.capacity_MW)
        self._T_supply_design = float(T_supply_design)
        self._P_prev: float = 0.0  # Output at previous step [MW]

        # COP model parameters (used only for heat pumps)
        self._eta_carnot: float = 1.0
        self._eta_cycle: float = 0.5

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        """Source identifier."""
        return self._name

    def step(
        self,
        setpoint_mw: float,
        T_amb: float,
        T_return: float,
        dt_h: float,
        commit: bool = True,
    ) -> dict[str, float]:
        """Advance the heat source by one time step.

        ``commit=False`` 时仅求值不推进 ``_P_prev``（引擎 Gauss-Seidel
        干跑评估；收敛后提交一次，每个引擎步只爬坡 dt 的真实时间，
        2026-08-05 标定）。

        Parameters
        ----------
        setpoint_mw : float
            Requested thermal output [MW].
        T_amb : float
            Ambient air temperature [°C].
        T_return : float
            Return water temperature [°C].
        dt_h : float
            Time-step length [h].
        commit : bool
            Whether to commit the ramped output as state (default ``True``).

        Returns
        -------
        dict[str, float]
            ``actual_output`` [MW], ``fuel_consumed`` [MW],
            ``T_supply`` [°C], ``COP_actual`` [-].
        """
        spec = self._spec

        # ---- effective maximum output (ambient derating) -----------------
        max_output = self._capacity_mw
        if T_amb < self._T_REF:
            dT = self._T_REF - T_amb
            max_output = self._capacity_mw * (1.0 - self._K_DERATE * dT)
            max_output = max(0.0, max_output)

        # ---- ramp-rate limit --------------------------------------------
        setpoint_mw = float(setpoint_mw)
        max_ramp = spec.ramp_rate_pct_per_h * self._capacity_mw * dt_h
        P_unconstrained = min(setpoint_mw, max_output)
        P_ramped = _clamp_ramp(P_unconstrained, self._P_prev, max_ramp)

        # ---- minimum load enforcement -----------------------------------
        # 物理依据（2026-08-05 标定）：旧逻辑 ``0 < P_ramped < min_load → 0``
        # 把"启动瞬态"与"稳态最小负荷"混为一谈——大容量机组（如 coal_chp
        # 2773 MW、min_load 1109 MW、爬坡 83 MW/h）从冷态启动第一步必然
        # 落在 min_load 之下，被永久归零 → 机组永远无法并网，闭环供热失效
        # （LP 计其容量并调度之，仿真却零出力 → 室内温度无法到达舒适区）。
        # 物理上最小负荷约束只约束稳态运行：启机时允许穿越部分负荷带
        # （真实机组启动即经历低负荷瞬态），运行中若请求低于最小负荷则
        # 爬坡停机，冷态且请求低于最小负荷则不起动。
        min_load = spec.min_load_pct * self._capacity_mw
        if min_load > 0.0:
            if self._P_prev > 0.0:
                if P_unconstrained < min_load:
                    P_ramped = _clamp_ramp(0.0, self._P_prev, max_ramp)  # 停机
            elif P_unconstrained < min_load:
                P_ramped = 0.0  # 冷态 + 请求低于最小负荷 → 不起动

        if commit:
            self._P_prev = P_ramped

        # ---- COP or efficiency ------------------------------------------
        if spec.fuel_type is None:
            # Heat pump: nonlinear COP
            cop_full = self._cop_full(T_amb, self._T_supply_design)
            plr = P_ramped / self._capacity_mw if self._capacity_mw > 0 else 0.0
            cop = self._cop_part_load(cop_full, plr)
            fuel = P_ramped / cop if cop > 0 else 0.0
        else:
            # Fossil-fuel: constant efficiency
            cop = float(spec.cop_or_efficiency)
            fuel = P_ramped / cop if cop > 0 else 0.0

        return {
            "actual_output": float(P_ramped),
            "fuel_consumed": float(fuel),
            "T_supply": float(self._T_supply_design),
            "COP_actual": float(cop),
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _cop_full(self, T_amb: float, T_supply: float) -> float:
        """Compute COP at full load (no part-load degradation).

        Uses the Carnot COP scaled by exergetic efficiency factors.
        """
        T_hot_K = T_supply + self._KELVIN
        T_cold_K = T_amb + self._KELVIN
        dT = T_hot_K - T_cold_K
        if dT <= 0.0:
            # Temperature lift is non-positive -- COP diverges
            return 20.0  # Large but finite cap

        cop_carnot = T_hot_K / dT
        return self._eta_carnot * cop_carnot * self._eta_cycle

    @staticmethod
    def _cop_part_load(cop_full: float, plr: float) -> float:
        """Apply part-load ratio correction to COP.

        PLR > 0.2: multiplicative correction (0.85 + 0.15 * PLR).
        PLR <= 0.2 (including zero): factor 0.7.
        """
        correction = 0.85 + 0.15 * plr if plr > 0.2 else 0.7
        return cop_full * correction


def _clamp_ramp(value: float, prev: float, max_ramp: float) -> float:
    """Clamp *value* so that |value - prev| <= *max_ramp*."""
    lo = prev - max_ramp
    hi = prev + max_ramp
    if value < lo:
        return lo
    if value > hi:
        return hi
    return value
