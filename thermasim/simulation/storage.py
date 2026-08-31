"""储热模型 —— 含对流和热损失的分层水箱。

提供 LayeredStorage，一个多层显热储热仿真器，包含层间浮力驱动对流、
环境热损失以及分层充/放热（热水从顶部流入/流出，冷水从底部流入/流出）。

能量守恒：净能量变化等于充/放热功率减去环境热损失。主要温度变化
作用于顶层（热水进出位置）；底层仅通过内部对流与上层耦合。

入参直接接受 ``contracts.sim_spec.StorageSpec``（物理规格），
不再依赖 thermanexus 的 ``StorageParams``（含 capex/opex 等优化字段）。
"""

import numpy as np

from contracts.sim_spec import StorageSpec


class LayeredStorage:
    """Multi-layer sensible thermal storage with buoyancy-driven mixing.

    The tank is discretised into *n_layers* horizontal slices.  Hot water
    is injected/withdrawn at the top layer; cold water enters/exits at the
    bottom.  Inter-layer convection occurs when the temperature gradient
    is unstable (upper layer colder than lower).

    Parameters
    ----------
    spec : StorageSpec
        Physical storage specification (capacity, power, rte, etc.).
    n_layers : int
        Number of vertical layers.  Default 3.
    T_min : float
        Minimum usable temperature [°C].  Default 45.0 (return temp).
    T_max : float
        Maximum usable temperature [°C].  Default 75.0 (supply temp).
    """

    _U_WALL: float = 0.5  # Overall heat transfer coefficient [W/(m²·K)]
    _A_PER_MWH: float = 20.0  # Surface area per unit capacity [m²/MWh]
    _DT_THRESHOLD: float = 0.5  # Convection onset threshold [K]
    _MIX_FRACTION: float = 0.5  # Fraction of temperature gap mixed
    _CP_WATER: float = 4180.0  # J/(kg·K)

    def __init__(
        self,
        spec: StorageSpec,
        n_layers: int = 3,
        T_min: float = 45.0,
        T_max: float = 75.0,
    ) -> None:
        if n_layers < 2:
            raise ValueError("n_layers must be at least 2.")

        self._name = spec.storage_id
        self._spec = spec
        self._n_layers = n_layers

        self._T_min = float(T_min)
        self._T_max = float(T_max)

        # Thermal mass per layer [J/K]
        # Total capacity [MWh] -> total energy [J] = capacity_MWh * 3.6e9
        # Total water mass [kg] = total_energy / (cp * (T_max - T_min))
        self._capacity_j = spec.capacity_MWh * 3.6e9
        dT_nominal = self._T_max - self._T_min
        if dT_nominal <= 0:
            raise ValueError("T_max must exceed T_min.")
        total_mass_kg = self._capacity_j / (self._CP_WATER * dT_nominal)
        mass_per_layer = total_mass_kg / n_layers
        self._C_layer = mass_per_layer * self._CP_WATER  # [J/K] per layer

        # Heat loss area [m²]
        self._A_loss = spec.capacity_MWh * self._A_PER_MWH

        # Initial temperature profile (linear between T_max and T_min)
        # Top layer warmest, bottom coldest
        self._T_layers: np.ndarray = np.linspace(
            self._T_max, self._T_min, n_layers
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        """Storage identifier."""
        return self._name

    def set_initial_soc(self, soc_mwh: float) -> None:
        """Inject the initial state of charge [MWh] from an LP solution.

        Used by the full-season pipeline (design doc §4.3 ES-1) to seed
        ``LayeredStorage`` with the operation-LP's ``initial_soc`` before
        a 3648 h continuous run.

        The layer temperatures are set to a uniform profile whose
        equivalent SOC matches ``soc_mwh`` (clamped to ``[0,
        capacity_MWh]``).  A uniform profile is the natural
        representation of a fully mixed tank at the target SOC.

        Parameters
        ----------
        soc_mwh : float
            Target state of charge [MWh].  Clamped to ``[0,
            capacity_MWh]``.
        """
        capacity_mwh = self._spec.capacity_MWh
        if capacity_mwh <= 0:
            return
        soc_fraction = float(np.clip(soc_mwh / capacity_mwh, 0.0, 1.0))
        # Uniform temperature profile: T_min + soc_fraction * (T_max - T_min)
        # yields exactly soc_fraction under _compute_soc().
        t_uniform = self._T_min + soc_fraction * (self._T_max - self._T_min)
        self._T_layers = np.full(self._n_layers, t_uniform)

    def step(
        self,
        charge_mw: float,
        T_supply: float,
        T_return: float,
        T_amb: float,
        dt_h: float,
        commit: bool = True,
    ) -> dict[str, object]:
        """Advance the storage by one time step.

        ``commit=False`` 时在工作副本上求值、不推进状态（引擎 Gauss-Seidel
        干跑评估；收敛后提交一次，每个引擎步只积分 dt 的真实时间，
        2026-08-05 标定）。

        Parameters
        ----------
        charge_mw : float
            Charge power [MW].  Positive = charging, negative = discharging.
        T_supply : float
            Supply (hot-side) temperature [°C].
        T_return : float
            Return (cold-side) temperature [°C].
        T_amb : float
            Ambient temperature [°C].
        dt_h : float
            Time-step length [h].
        commit : bool
            Whether to commit the evaluated layer profile as state
            (default ``True``).

        Returns
        -------
        dict
            ``T_layers`` : list[float]
                Layer temperatures [°C] (index 0 = top).
            ``SOC`` : float
                Equivalent state of charge [0, 1].
            ``Q_loss`` : float
                Ambient heat loss rate [MW].
        """
        dt_s = dt_h * 3600.0
        P_w = charge_mw * 1e6  # Convert MW -> W

        # Work on a copy when evaluating without committing (engine
        # Gauss-Seidel dry run).
        T_layers = self._T_layers.copy() if not commit else self._T_layers

        # ---- Charge / discharge (primary effect at top layer) ----------
        # Net energy added to / removed from top layer
        # dE = P * dt [J]
        dT_top = P_w * dt_s / self._C_layer

        if charge_mw > 0:
            # Charging: add energy to top, cascade overflow downward
            T_layers[0] += dT_top
            self._cascade_overflow(T_layers, float(T_supply))
        elif charge_mw < 0:
            # Discharging: extract net energy from top layer.
            # The cold return water at the bottom is an internal
            # redistribution; the net power P already accounts for
            # T_return via P = m_dot * cp * (T_supply - T_return).
            T_layers[0] += dT_top  # dT_top is negative
            # Allow cold front to move upward from bottom
            self._cascade_underflow(T_layers, float(T_return))

        # ---- Inter-layer convection (buoyancy-driven mixing) ------------
        self._apply_convection(T_layers)

        # ---- Heat loss to ambient ---------------------------------------
        # Q_loss = U * A * sum(T_layer[i] - T_amb) [W]
        # Applied equally to all layers
        q_loss_total: float = float(
            self._U_WALL * self._A_loss * np.sum(T_layers - T_amb)
        )
        # Only apply loss if tank is above ambient (avoid negative loss
        # cooling tank below ambient, which would be a heat gain)
        q_loss_total = max(q_loss_total, 0.0)
        q_loss_per_layer = q_loss_total / self._n_layers
        dT_loss = q_loss_per_layer * dt_s / self._C_layer

        T_layers -= dT_loss

        return {
            "T_layers": [float(t) for t in T_layers],
            "SOC": float(self._compute_soc(T_layers)),
            "Q_loss": float(q_loss_total / 1e6),  # Convert W -> MW
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _cascade_overflow(self, T_layers: np.ndarray, T_cap: float) -> None:
        """Move excess energy downward when a layer exceeds *T_cap*.

        Models thermocline displacement during charging: hot water entering
        at the top pushes the temperature front downward.
        """
        for i in range(self._n_layers - 1):
            excess = T_layers[i] - T_cap
            if excess > 0.0:
                T_layers[i] = T_cap
                T_layers[i + 1] += excess
                # Allow slight overshoot in lower layers (will cascade further
                # in subsequent iterations or steps)

    def _cascade_underflow(self, T_layers: np.ndarray, T_floor: float) -> None:
        """Pull energy downward when a layer falls below *T_floor*.

        Models cold return water entering at the bottom during discharge:
        the cold front moves upward as warm water is extracted from the top.
        """
        for i in range(self._n_layers - 1, 0, -1):
            deficit = T_floor - T_layers[i]
            if deficit > 0.0:
                pull = min(deficit, T_layers[i - 1] - T_floor)
                if pull > 0.0:
                    T_layers[i] += pull
                    T_layers[i - 1] -= pull

    def _apply_convection(self, T_layers: np.ndarray) -> None:
        """Apply buoyancy-driven mixing between adjacent layers.

        When an upper layer is colder than the layer below it by more
        than *DT_THRESHOLD*, mix 50 % of the temperature gap.
        """
        for i in range(self._n_layers - 1):
            T_upper = T_layers[i]
            T_lower = T_layers[i + 1]
            dT = T_lower - T_upper
            if dT > self._DT_THRESHOLD:
                gap_to_mix = dT * self._MIX_FRACTION
                half = gap_to_mix / 2.0
                T_layers[i] += half
                T_layers[i + 1] -= half

    def _compute_soc(self, T_layers: np.ndarray) -> float:
        """Compute equivalent state of charge.

        SOC = sum(T_layer[i] - T_min) / (n_layers * (T_max - T_min))
        """
        dT_range = self._T_max - self._T_min
        if dT_range <= 0:
            return 0.5
        numerator = np.sum(T_layers - self._T_min)
        denominator = self._n_layers * dT_range
        soc = numerator / denominator
        return float(np.clip(soc, 0.0, 1.0))
