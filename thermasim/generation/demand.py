"""基于二节点 RC 网络仿真的合成热需求生成。

遍历每个 zone × 典型建筑 × 朝向组合，为每个聚类实例化一个 ``RCNetwork``，
运行逐时仿真，使用 PI 控制器跟踪室内温度设定点，并将逐栋建筑需求聚合为
区域级 ``DemandProfile``。

不直接依赖 thermanexus；不再本地复制 zone-聚合 ARCHETYPES，改为 import
``contracts.ARCHETYPES_ZONE_AGGREGATED``。仅依赖 contracts + thermasim.models。

南方间歇供暖 setback
---------------------
与 ``thermanexus.data.demand`` 的需求生成口径一致：``generate_demand(...,
southern_setback=True)`` 对 ``southern_residential``/``southern_commercial``
原型在夜间 22:00–06:00（``setback_start_h`` → ``setback_end_h``，可配置）将
PI 控制器设定点下调 ``setback_delta_c``（默认 3°C），模拟夏热冬冷地区供暖的
强间歇性。非南方原型与 ``southern_setback=False``（默认）行为不变。
"""

from __future__ import annotations

import logging
import time

from contracts import ARCHETYPES_ZONE_AGGREGATED as _LOCAL_ARCHETYPES
from contracts.boundary import DemandProfile, WeatherProfile
from contracts.scenario import BuildingArchetype, ScenarioModel
from thermasim.models.rc_network import RCNetwork, RCNode

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Physical constants
# ---------------------------------------------------------------------------

_RHO_CP_AIR: float = 1200.0  # J/(m3.K) — volumetric heat capacity of air
# 室内空气-围护结构表面综合换热系数（对流+辐射）。
# 物理依据（2026-08-05 标定）：室内综合表面换热系数典型量级为
# 8 W/(m2.K)（ASHRAE 静止空气对流 ~3-4 + 长波辐射 ~5 的合计；GB 50176 建筑
# 热工设计标准内表面换热系数取 8.7 W/(m2.K)），与 ``contracts.sim_spec`` /
# ``thermasim.simulation.building`` 的 ``_H_INDOOR = 8.0`` 统一。旧值 3.0
# 接近纯对流下限，低估室内-围护结构耦合，使需求生成侧的稳态等效导纳
# （空气膜-围护串联）偏小约 15%。
_H_INDOOR: float = 8.0  # W/(m2.K) — indoor surface combined heat transfer coefficient
_MW_TO_W: float = 1_000_000.0  # W per MW

# Orientation solar-gain factors (dimensionless).  Represent the effective
# fraction of total window solar gain captured by buildings of each
# orientation, accounting for: (a) only a fraction of total envelope
# window area faces the given direction; (b) low winter sun angle (cosine
# losses); (c) window framing, dirt, and interior shading.
_ORIENTATION_SOLAR_FACTOR: dict[str, float] = {
    "south": 0.15,
    "north": 0.06,
}

# Southern intermittent-heating setback (夏热冬冷强间歇性供暖), consistent
# with thermanexus.data.demand: night hours 22:00–06:00 the setpoint is
# reduced by ``setback_delta_c`` for southern archetypes only.
_SOUTHERN_SETBACK_ARCHETYPES: frozenset[str] = frozenset(
    {"southern_residential", "southern_commercial"}
)
_SOUTHERN_SETBACK_START_H: int = 22
_SOUTHERN_SETBACK_END_H: int = 6


def _is_setback_hour(
    hour_of_day: int,
    start_h: int = _SOUTHERN_SETBACK_START_H,
    end_h: int = _SOUTHERN_SETBACK_END_H,
) -> bool:
    """Whether an hour-of-day falls inside the night setback window.

    The window wraps midnight: active from ``start_h`` (inclusive) until
    ``end_h`` (exclusive), so with the defaults (22 → 6) it covers
    22:00–06:00.  Mirrors ``thermanexus.data.demand._is_setback_hour``.

    Parameters
    ----------
    hour_of_day : int
        Hour of day (0–23).
    start_h : int
        Setback window start hour (default 22).
    end_h : int
        Setback window end hour, exclusive, wrapped past midnight
        (default 6).

    Returns
    -------
    bool
        ``True`` when the hour falls in the setback window.
    """
    return hour_of_day >= start_h or hour_of_day < end_h


# ---------------------------------------------------------------------------
# PI controller
# ---------------------------------------------------------------------------


class _PIController:
    """PI controller for indoor-temperature tracking.

    Parameters
    ----------
    kp : float
        Proportional gain [W/K].
    ki : float
        Integral gain [W/(K.h)].
    setpoint : float
        Target temperature [degC].
    dt_h : float
        Time step [h].
    """

    def __init__(self, kp: float, ki: float, setpoint: float, dt_h: float) -> None:
        self._kp = kp
        self._ki = ki
        self._setpoint = setpoint
        self._dt_h = dt_h
        self._integral: float = 0.0

    def compute(self, T_indoor: float, setpoint: float | None = None) -> float:
        """Return heating trim [W] — may be negative to offset feedforward.

        Output is unbounded; anti-windup is handled by the caller via
        the overall Q_supply clamp.

        Parameters
        ----------
        T_indoor : float
            Current indoor temperature [degC].
        setpoint : float or None
            Hourly setpoint override [degC].  When ``None`` (default),
            uses the controller's base ``setpoint`` — used by callers to
            track a time-varying setpoint (southern night setback).
        """
        sp = self._setpoint if setpoint is None else setpoint
        error = sp - T_indoor
        output = self._kp * error + self._ki * self._integral
        self._integral += error * self._dt_h
        return output



# ---------------------------------------------------------------------------
# RC network construction
# ---------------------------------------------------------------------------


def _build_rc_network(
    arch: BuildingArchetype,
    orientation: str,
) -> RCNetwork:
    """Build a 2-node RC network from a building archetype and orientation.

    Node 0: indoor air (fast dynamics).
    Node 1: envelope mass (slow dynamics, thermal storage).

    Connections:
    - (0, 1): convective coupling indoor air <-> envelope inner surface.
    - Node 0 -> outdoor: infiltration via ACH.
    - Node 1 -> outdoor: conductive loss through envelope.

    Parameters
    ----------
    arch : BuildingArchetype
        Per-building thermal parameters.
    orientation : str
        ``"south"`` or ``"north"``; adjusts effective solar aperture.

    Returns
    -------
    RCNetwork
        Initialised 2-node thermal network at setpoint temperature.
    """
    # Capacitances [J/K]
    c_air = arch.volume_m3 * _RHO_CP_AIR
    c_mass = arch.thermal_mass_kJ_per_m2K * arch.floor_area_m2 * 1000.0

    # Resistances [K/W]
    # Infiltration: Q = rho*cp * ACH * V / 3600 * dT
    r_inf = 3600.0 / (_RHO_CP_AIR * arch.ach_total * arch.volume_m3)

    # Envelope conduction
    r_env = 1.0 / (arch.U_wall_W_per_m2K * arch.envelope_area_m2)

    # Indoor-air to envelope-mass coupling
    r_air_mass = 1.0 / (_H_INDOOR * arch.envelope_area_m2)

    # Initial temperature at setpoint
    t_init = arch.T_indoor_setpoint

    node0 = RCNode(C=c_air, R={"outdoor": r_inf}, T=t_init)
    node1 = RCNode(C=c_mass, R={"outdoor": r_env}, T=t_init)

    return RCNetwork(
        nodes=[node0, node1],
        connections=[(0, 1, r_air_mass)],
    )


def _solar_fraction(arch: BuildingArchetype, orientation: str) -> float:
    """Effective solar aperture area [m2] for a given orientation.

    Computed as ``envelope_area * WWR * SHGC * orientation_factor``.
    """
    base_aperture = arch.envelope_area_m2 * arch.window_to_wall_ratio * arch.shgc
    factor = _ORIENTATION_SOLAR_FACTOR.get(orientation, 0.5)
    return base_aperture * factor


def _effective_conductance_ss(arch: BuildingArchetype) -> float:
    """Steady-state effective conductance from indoor air to outdoor [W/K].

    Accounts for both the infiltration path (parallel) and the envelope
    conduction path in series with the indoor convective film, giving the
    true steady-state conductance when the envelope mass has reached
    thermal equilibrium.
    """
    g_env = arch.U_wall_W_per_m2K * arch.envelope_area_m2
    g_inf = _RHO_CP_AIR * arch.ach_total * arch.volume_m3 / 3600.0
    g_air_mass = _H_INDOOR * arch.envelope_area_m2

    # Envelope path: air-mass in series with envelope-outdoor
    if g_air_mass > 0 and g_env > 0:
        g_envelope_path = 1.0 / (1.0 / g_air_mass + 1.0 / g_env)
    else:
        g_envelope_path = g_env

    return g_inf + g_envelope_path


# ---------------------------------------------------------------------------
# Single-cluster simulation
# ---------------------------------------------------------------------------


def _simulate_cluster(
    arch: BuildingArchetype,
    orientation: str,
    weather: WeatherProfile,
    dt_h: float = 1.0,
    southern_setback: bool = False,
    setback_delta_c: float = 3.0,
    setback_start_h: int = _SOUTHERN_SETBACK_START_H,
    setback_end_h: int = _SOUTHERN_SETBACK_END_H,
) -> list[float]:
    """Run hourly RC simulation for one archetype x orientation cluster.

    Uses feedforward control based on the steady-state effective
    conductance: the estimated heat loss is computed from outdoor
    temperature offset by solar and internal gains, then applied as
    heating supply.  A PI controller trims around the feedforward to
    maintain indoor temperature within the comfort band.

    When ``southern_setback`` is ``True`` the hourly setpoint tracks the
    southern intermittent-heating schedule: during the night setback
    window (``setback_start_h`` → ``setback_end_h``, default 22:00–06:00)
    the setpoint is reduced by ``setback_delta_c`` (default 3 °C).  This
    is the simulation-side counterpart of thermanexus ``data.demand``
    setback, with the same default window and delta.

    Returns per-timestep heating demand [W] for a single representative
    building of this archetype.
    """
    rc = _build_rc_network(arch, orientation)
    solar_frac = _solar_fraction(arch, orientation)
    q_int = arch.internal_gains_W_per_m2 * arch.floor_area_m2  # [W]
    g_eff_ss = _effective_conductance_ss(arch)

    kp = g_eff_ss  # W/K
    r_env = 1.0 / (arch.U_wall_W_per_m2K * arch.envelope_area_m2)
    c_mass = arch.thermal_mass_kJ_per_m2K * arch.floor_area_m2 * 1000.0
    tau_h = r_env * c_mass / 3600.0
    if tau_h < 0.01:
        tau_h = 0.01
    ki = kp / tau_h

    pi = _PIController(kp=kp, ki=ki, setpoint=arch.T_indoor_setpoint, dt_h=dt_h)

    def setpoint_at(t_idx: int) -> float:
        """Hourly setpoint [°C]: base value, minus the night setback when active."""
        if southern_setback and _is_setback_hour(t_idx % 24, setback_start_h, setback_end_h):
            return arch.T_indoor_setpoint - setback_delta_c
        return arch.T_indoor_setpoint

    T_indoor = arch.T_indoor_setpoint

    demand_w: list[float] = []
    for t_idx in range(len(weather.timesteps)):
        sp = setpoint_at(t_idx)
        T_out = weather.T_ambient[t_idx]
        GHI = weather.GHI[t_idx]

        # Feedforward: steady-state heat-loss estimate [W]
        delta_T = sp - T_out
        Q_ff = g_eff_ss * delta_T - q_int - GHI * solar_frac

        # PI trim around feedforward
        Q_trim = pi.compute(T_indoor, setpoint=sp)

        Q_supply = max(0.0, Q_ff + Q_trim)

        result = rc.step(
            T_out=T_out,
            GHI=GHI,
            Q_solar_fraction=solar_frac,
            Q_int=q_int,
            Q_supply=Q_supply,
            dt_h=dt_h,
        )

        T_indoor = result["T_indoor"]
        demand_w.append(max(0.0, Q_ff))

    return demand_w


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_demand(
    scenario: ScenarioModel,
    weather: WeatherProfile,
    archetype_catalog: dict[str, BuildingArchetype] | None = None,
    southern_setback: bool = False,
    setback_delta_c: float = 3.0,
    setback_start_h: int = _SOUTHERN_SETBACK_START_H,
    setback_end_h: int = _SOUTHERN_SETBACK_END_H,
) -> DemandProfile:
    """Generate hourly zone-level heat demand via RC-network simulation.

    For each zone, iterates over building archetypes and orientations
    (south / north), simulates one representative building per cluster,
    scales by building count, and aggregates to zone-level demand in MW.

    When ``southern_setback`` is ``True``, southern archetypes
    (``southern_residential`` / ``southern_commercial``) track a
    time-varying setpoint with a night setback — see module docstring and
    ``_simulate_cluster``.  When ``False`` (default) the behavior is
    identical to the pre-setback version.

    Parameters
    ----------
    scenario : ScenarioModel
        Scenario configuration with zones and building archetype references.
    weather : WeatherProfile
        Hourly weather data (T_ambient, GHI).  All timesteps are simulated.
    archetype_catalog : dict[str, BuildingArchetype] or None, optional
        Mapping from archetype name to per-building thermal parameters.
        If ``None``, uses the built-in default catalog.
    southern_setback : bool
        Apply the southern intermittent-heating night setback to southern
        archetypes (default ``False``).
    setback_delta_c : float
        Night setpoint reduction [°C] during the setback window
        (default 3.0).  Ignored when ``southern_setback`` is ``False``.
    setback_start_h : int
        Setback window start hour-of-day, inclusive (default 22).
    setback_end_h : int
        Setback window end hour-of-day, exclusive, wrapped past midnight
        (default 6).

    Returns
    -------
    DemandProfile
        With ``demand[t][z]`` in MW, shape [T, Z].

    Raises
    ------
    ValueError
        If an archetype name referenced in the scenario is not found in
        *archetype_catalog*.
    """
    catalog = archetype_catalog if archetype_catalog is not None else _LOCAL_ARCHETYPES

    T = len(weather.timesteps)
    zone_ids: list[str] = []
    zone_demand: list[list[float]] = []

    orientations = ["south", "north"]
    t_gen = time.perf_counter()
    n_zones = len(scenario.spatial.zones)

    for n_zone, zone in enumerate(scenario.spatial.zones, start=1):
        logger.info(
            "generating demand: zone %s (%d/%d, %d archetypes, %d hours)...",
            zone.id, n_zone, n_zones, len(zone.building_archetypes), T,
        )
        zone_ids.append(zone.id)
        zone_mw: list[float] = [0.0] * T

        for arch_ref in zone.building_archetypes:
            arch_name = arch_ref.type
            if arch_name not in catalog:
                raise ValueError(
                    f"Unknown archetype '{arch_name}'. "
                    f"Available: {sorted(catalog.keys())}"
                )

            arch = catalog[arch_name]
            n_buildings = arch_ref.count
            apply_setback = southern_setback and arch_name in _SOUTHERN_SETBACK_ARCHETYPES

            # Simulate each orientation cluster
            for orient in orientations:
                per_bldg_demand_w = _simulate_cluster(
                    arch,
                    orient,
                    weather,
                    southern_setback=apply_setback,
                    setback_delta_c=setback_delta_c,
                    setback_start_h=setback_start_h,
                    setback_end_h=setback_end_h,
                )
                # Scale: half the buildings face this orientation
                n_orient = n_buildings / len(orientations)
                for t_idx in range(T):
                    zone_mw[t_idx] += per_bldg_demand_w[t_idx] * n_orient / _MW_TO_W

        zone_demand.append(zone_mw)

    # Transpose from [Z, T] to [T, Z]
    demand_tz: list[list[float]] = []
    for t_idx in range(T):
        demand_tz.append([zone_demand[z][t_idx] for z in range(len(zone_ids))])

    logger.info(
        "generated demand: %d zones x %d hours in %.1fs",
        len(zone_ids), T, time.perf_counter() - t_gen,
    )
    return DemandProfile(
        zone_ids=zone_ids,
        timesteps=list(weather.timesteps),
        demand=demand_tz,
        source="physics",
    )
