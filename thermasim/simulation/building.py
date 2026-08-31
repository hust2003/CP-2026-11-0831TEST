"""建筑集群热模型 —— 聚合多种典型建筑和朝向的 RC 网络。

提供 BuildingCluster，将某热力分区的建筑存量封装为独立的二节点
（室内空气 + 围护结构质量）RC 网络。每个集群实例对应一个
（典型建筑, 朝向）对，按其建筑面积占比加权。step() 方法通过
简单的散热器模型将每个 RC 网络耦合到集中供热系统，并返回聚合的
区域级物理量。
"""

from contracts.scenario import BuildingArchetype
from thermasim.models.rc_network import RCNetwork, RCNode


class BuildingCluster:
    """Aggregate building thermal model for a single heating zone.

    Each (archetype, orientation) pair is modelled as an independent 2-node
    RC network (indoor air + envelope mass).  Parameters are mapped from
    ``BuildingArchetype`` fields.

    Parameters
    ----------
    zone_name : str
        Zone identifier, used as prefix for cluster keys.
    archetypes : dict[str, BuildingArchetype]
        Map from ``"archetype_key:proportion"`` to the archetype's physical
        parameters.  Proportions are normalised to sum to 1.
    n_orientations : int
        Number of facade orientations (default 2: south, north).
    """

    # Physical constants
    _RHO_AIR: float = 1.2  # kg/m^3
    _CP_AIR: float = 1005.0  # J/(kg.K)
    _H_INDOOR: float = 8.0  # W/(m^2.K), indoor surface convection coefficient
    _T_OUTDOOR_DESIGN: float = -10.0  # degC, design outdoor temperature
    _T_SUPPLY_DESIGN: float = 75.0  # degC, design supply temperature
    _M_DOT_CP_FACTOR: float = 2.0  # m_dot*cp = factor * emitter_UA
    # 太阳得热综合遮阳系数（与 BuildingEnsemble._SOLAR_EFFECTIVE_FACTOR 一致，
    # 2026-08-05 标定）：SHGC 为玻璃中心值，有效得热 = 窗面积 × SHGC × 0.75
    # （窗框 ~0.85 × 积尘 ~0.95 × 部分内遮阳；ASHRAE / GB 50176 冬季取 0.7-0.8）。
    _SOLAR_EFFECTIVE_FACTOR: float = 0.75

    _ORIENT_LABELS: tuple[str, ...] = ("S", "N", "E", "W")
    _ORIENT_FACTORS: tuple[float, ...] = (1.0, 0.3, 0.55, 0.55)

    def __init__(
        self,
        zone_name: str,
        archetypes: dict[str, BuildingArchetype],
        n_orientations: int = 2,
    ) -> None:
        if n_orientations < 1:
            raise ValueError("n_orientations must be >= 1")

        self._zone_name = zone_name

        # --- Parse archetype keys and compute normalised proportions -------
        raw_entries: list[tuple[str, float, BuildingArchetype]] = []
        raw_prop_sum = 0.0
        for key, arch in archetypes.items():
            if ":" in key:
                arch_name, prop_str = key.rsplit(":", 1)
            else:
                arch_name, prop_str = key, "1.0"
            proportion = float(prop_str)
            raw_prop_sum += proportion
            raw_entries.append((arch_name, proportion, arch))

        if raw_prop_sum <= 0.0:
            raise ValueError("Sum of archetype proportions must be > 0")

        norm = 1.0 / raw_prop_sum

        # --- Build one cluster per (archetype, orientation) ---------------
        self._clusters: list[dict[str, object]] = []

        for arch_name, raw_prop, arch in raw_entries:
            prop_per_orient = raw_prop * norm / n_orientations

            # Derived parameters shared across orientations
            c_air = arch.volume_m3 * self._RHO_AIR * self._CP_AIR  # J/K
            c_envelope = (
                arch.thermal_mass_kJ_per_m2K * arch.floor_area_m2 * 1000.0
            )  # J/K

            # Infiltration conductance [W/K]
            g_inf = (
                arch.volume_m3
                * arch.ach_total
                * self._RHO_AIR
                * self._CP_AIR
                / 3600.0
            )
            r_inf = 1.0 / g_inf if g_inf > 1e-9 else 1e9  # K/W

            # Envelope-to-outdoor resistance [K/W]
            g_env = arch.U_wall_W_per_m2K * arch.envelope_area_m2
            r_env_out = 1.0 / g_env if g_env > 1e-9 else 1e9

            # Indoor-to-envelope convective resistance [K/W]
            g_conv = self._H_INDOOR * arch.envelope_area_m2
            r_indoor_env = 1.0 / g_conv if g_conv > 1e-9 else 1e9

            # Solar effective aperture base [m^2] (before orientation factor)
            solar_base = (
                arch.envelope_area_m2
                * arch.window_to_wall_ratio
                * arch.shgc
            )

            # Internal gains [W]
            Q_int = arch.internal_gains_W_per_m2 * arch.floor_area_m2

            # Design heat loss (at T_outdoor_design) [W]
            Q_design = (
                g_env + g_inf
            ) * (arch.T_indoor_setpoint - self._T_OUTDOOR_DESIGN)

            # Emitter UA sized for design conditions [W/K]
            dT_design = self._T_SUPPLY_DESIGN - arch.T_indoor_setpoint
            emitter_UA = Q_design / dT_design if dT_design > 0 else Q_design

            # m_dot * cp for return temperature calculation [W/K]
            m_dot_cp = emitter_UA * self._M_DOT_CP_FACTOR

            for i_orient in range(n_orientations):
                label = self._ORIENT_LABELS[i_orient % len(self._ORIENT_LABELS)]
                orient_factor = self._ORIENT_FACTORS[i_orient % len(self._ORIENT_FACTORS)]

                # Build 2-node RC network
                node_0 = RCNode(
                    C=c_air,
                    R={"outdoor": r_inf},
                    T=arch.T_indoor_setpoint,
                )
                node_1 = RCNode(
                    C=c_envelope,
                    R={"outdoor": r_env_out},
                    T=arch.T_indoor_setpoint,
                )
                rc = RCNetwork(
                    nodes=[node_0, node_1],
                    connections=[(0, 1, r_indoor_env)],
                )
                # Override default supply temperature to match emitter sizing
                rc.T_supply_default = self._T_SUPPLY_DESIGN

                cluster_key = f"{zone_name}_{arch_name}_{label}"

                self._clusters.append(
                    {
                        "key": cluster_key,
                        "proportion": prop_per_orient,
                        "rc": rc,
                        "emitter_UA": emitter_UA,
                        "m_dot_cp": m_dot_cp,
                        "solar_base": solar_base,
                        "orient_factor": orient_factor,
                        "Q_int": Q_int,
                        "setpoint": arch.T_indoor_setpoint,
                    }
                )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def step(
        self,
        T_supply: float,
        T_amb: float,
        GHI: float,
        dt_h: float,
    ) -> dict[str, object]:
        """Advance all building clusters by one time step.

        Parameters
        ----------
        T_supply : float
            District heating supply water temperature [degC].
        T_amb : float
            Outdoor ambient air temperature [degC].
        GHI : float
            Global horizontal irradiance [W/m^2].
        dt_h : float
            Time-step length [h].

        Returns
        -------
        dict
            ``"T_indoor"`` : dict[str, float]
                Indoor air temperature per cluster key [degC].
            ``"T_return"`` : float
                Zone return water temperature, flow-weighted across clusters
                [degC].
            ``"Q_zone"`` : float
                Total zone heat demand [MW].
        """
        T_indoor_dict: dict[str, float] = {}
        Q_zone_total_w: float = 0.0
        T_return_num: float = 0.0
        total_flow_weight: float = 0.0

        for c in self._clusters:
            rc: RCNetwork = c["rc"]  # type: ignore[assignment]
            emitter_UA: float = c["emitter_UA"]  # type: ignore[assignment]
            m_dot_cp: float = c["m_dot_cp"]  # type: ignore[assignment]
            solar_base: float = c["solar_base"]  # type: ignore[assignment]
            orient_factor: float = c["orient_factor"]  # type: ignore[assignment]
            Q_int: float = c["Q_int"]  # type: ignore[assignment]
            cluster_key: str = c["key"]  # type: ignore[assignment]

            # --- Emitter model: explicit coupling ------------------------------
            T_indoor_prev = float(rc._T[0])
            Q_supply = emitter_UA * max(0.0, T_supply - T_indoor_prev)

            # --- Advance RC network -------------------------------------------
            solar_effective = solar_base * orient_factor * self._SOLAR_EFFECTIVE_FACTOR
            result = rc.step(
                T_out=T_amb,
                GHI=GHI,
                Q_solar_fraction=solar_effective,
                Q_int=Q_int,
                Q_supply=Q_supply,
                dt_h=dt_h,
            )

            T_indoor = float(result["T_indoor"])
            Q_demand = float(result["Q_demand"])

            # --- Return temperature (override with actual T_supply) -----------
            if Q_supply > 0.0 and m_dot_cp > 0.0:
                T_return_i = T_supply - Q_supply / m_dot_cp
                T_return_i = max(T_indoor, min(T_supply, T_return_i))
            else:
                T_return_i = T_indoor

            T_indoor_dict[cluster_key] = T_indoor
            Q_zone_total_w += Q_demand

            # Flow-weighting: weight proportional to m_dot_cp (balanced system)
            if Q_supply > 0.0:
                T_return_num += T_return_i * m_dot_cp
                total_flow_weight += m_dot_cp

        # --- Aggregate -------------------------------------------------------
        T_return = (
            T_return_num / total_flow_weight
            if total_flow_weight > 0.0
            else T_supply
        )

        Q_zone_mw = Q_zone_total_w / 1e6  # W -> MW

        return {
            "T_indoor": T_indoor_dict,
            "T_return": float(T_return),
            "Q_zone": float(Q_zone_mw),
        }
