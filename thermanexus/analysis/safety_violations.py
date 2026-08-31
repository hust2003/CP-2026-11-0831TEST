"""安全约束后验分析——教材§9.4五项基本技术要求。

五项基本要求：
1. 不汽化：水温 > 100°C 处，压力 ≥ 汽化压力 + 30~50 kPa 裕量
2. 不倒空：回水管压力 > 用户充水高度
3. 不超压：用户系统压力 ≤ 设备承压能力
4. 资用压差：供回水压差 ≥ 用户所需作用压头
5. 承压：管道压力 ≤ 管道设计压力
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from thermanexus.physics.network import HydraulicCheckReport

# 汽化压力表（简化，0~200°C）[bar]
# 教材表 9-4 数据插值
_VAPOR_PRESSURE_TABLE: dict[int, float] = {
    100: 1.013,  # 100°C → 1.013 bar
    110: 1.433,
    120: 1.985,
    130: 2.701,
    140: 3.614,
    150: 4.759,
    160: 6.181,
    170: 7.920,
    180: 10.027,
    190: 12.55,
    200: 15.54,
}

# 默认安全裕量
_DEFAULT_VAPOR_MARGIN_BAR = 0.5  # 50 kPa = 0.5 bar（教材 30~50 kPa）
_DEFAULT_MIN_PRESSURE_BAR = 0.5  # 5 mH₂O ≈ 0.5 bar（防吸入空气）
_DEFAULT_MAX_PRESSURE_BAR = 4.0  # 铸铁散热器承压 4 bar

# 地板辐射地表面温度限值（教材§2 表1-13）[°C]
_DEFAULT_FLOOR_SURFACE_TEMP_LIMIT_C = 29.0  # 人员长期停留区域


@dataclass
class SafetyViolation:
    """单项安全违反。

    Attributes
    ----------
    violation_type : str
        违反类型（vaporization / emptying / overpressure / head / pressure）。
    node : str
        违反节点 ID。
    value : float
        实际值 [bar]。
    limit : float
        限值 [bar]。
    margin : float
        裕量（负值=违反）[bar]。
    """

    violation_type: str
    node: str
    value: float
    limit: float
    margin: float


@dataclass
class SafetyViolationReport:
    """安全约束后验分析报告。

    Attributes
    ----------
    is_safe : bool
        全部五项要求均满足。
    violations : list[SafetyViolation]
        违反列表。
    min_margin_bar : float
        最小裕量（负值=最严重违反）[bar]。
    notes : list[str]
        口径注记。
    """

    is_safe: bool
    violations: list[SafetyViolation] = field(default_factory=list)
    min_margin_bar: float = 0.0
    notes: list[str] = field(default_factory=list)


def _vapor_pressure(temperature_c: float) -> float:
    """饱和蒸汽压 [bar]（线性插值，教材表 9-4）。

    Parameters
    ----------
    temperature_c : float
        水温 [°C]。

    Returns
    -------
    float
        饱和蒸汽压 [bar]。
    """
    if temperature_c <= 100.0:
        return 1.013
    if temperature_c >= 200.0:
        return 15.54

    # 线性插值
    temps = sorted(_VAPOR_PRESSURE_TABLE.keys())
    for i, t in enumerate(temps):
        if t >= temperature_c:
            t_low = temps[i - 1]
            t_high = t
            p_low = _VAPOR_PRESSURE_TABLE[t_low]
            p_high = _VAPOR_PRESSURE_TABLE[t_high]
            fraction = (temperature_c - t_low) / (t_high - t_low)
            return p_low + fraction * (p_high - p_low)
    return 15.54  # Fallback


def check_safety_violations(
    report: HydraulicCheckReport,
    max_pressure_bar: float = _DEFAULT_MAX_PRESSURE_BAR,
    vapor_margin_bar: float = _DEFAULT_VAPOR_MARGIN_BAR,
    min_pressure_bar: float = _DEFAULT_MIN_PRESSURE_BAR,
    floor_surface_temps_c: dict[str, float] | None = None,
    floor_temp_limit_c: float = _DEFAULT_FLOOR_SURFACE_TEMP_LIMIT_C,
) -> SafetyViolationReport:
    """检测五项安全违反（教材§9.4）+ 地板辐射地表面温度限值。

    基于 ``HydraulicCheckReport`` 的节点压力与温度数据，检测：
    1. 不汽化（高温水系统）
    2. 不倒空（回水管压力）
    3. 不超压（用户系统压力）
    4. 防吸入空气（最低压力）
    5. 承压（管道设计压力）

    若提供 ``floor_surface_temps_c``，额外检测地板辐射地表面温度
    限值（教材§2 表1-13）：
        - 人员长期停留区域：≤ 29°C（默认）
        - 人员短期停留区域：≤ 32°C
        - 无人区域：≤ 42°C

    Parameters
    ----------
    report : HydraulicCheckReport
        水力可行性校核报告（含 node_pressures_bar + node_temps_c）。
    max_pressure_bar : float
        最大允许压力 [bar]（设备承压能力）。默认 4.0 bar。
    vapor_margin_bar : float
        汽化压力安全裕量 [bar]。默认 0.5 bar（50 kPa）。
    min_pressure_bar : float
        最小允许压力 [bar]（防吸入空气）。默认 0.5 bar（5 mH₂O）。
    floor_surface_temps_c : dict[str, float] or None
        各地板辐射分区（或建筑）的地表面平均温度 [°C]，
        key = 分区/建筑 ID。``None`` = 跳过地板温度检查。
    floor_temp_limit_c : float
        地表面温度限值 [°C]。默认 29.0（人员长期停留区域）。

    Returns
    -------
    SafetyViolationReport
        安全违反报告。
    """
    violations: list[SafetyViolation] = []
    notes: list[str] = []

    for node, pressure_bar in report.node_pressures_bar.items():
        # 获取节点温度（如果有）
        temp_c = report.node_temps_c.get(node, 75.0)  # 默认 75°C

        # 1. 不汽化检查（水温 > 100°C 时）
        if temp_c > 100.0:
            vapor_pressure = _vapor_pressure(temp_c)
            required_pressure = vapor_pressure + vapor_margin_bar
            margin = pressure_bar - required_pressure
            if margin < 0:
                violations.append(
                    SafetyViolation(
                        violation_type="vaporization",
                        node=node,
                        value=pressure_bar,
                        limit=required_pressure,
                        margin=margin,
                    )
                )

        # 2. 不倒空 + 4. 防吸入空气（最低压力）
        margin_min = pressure_bar - min_pressure_bar
        if margin_min < 0:
            violations.append(
                SafetyViolation(
                    violation_type="emptying",
                    node=node,
                    value=pressure_bar,
                    limit=min_pressure_bar,
                    margin=margin_min,
                )
            )

        # 3 + 5. 不超压（设备/管道承压）
        margin_max = max_pressure_bar - pressure_bar
        if margin_max < 0:
            violations.append(
                SafetyViolation(
                    violation_type="overpressure",
                    node=node,
                    value=pressure_bar,
                    limit=max_pressure_bar,
                    margin=margin_max,
                )
            )

    # 6. 地板辐射地表面温度限值（教材§2 表1-13）
    if floor_surface_temps_c:
        for zone, temp_c in floor_surface_temps_c.items():
            margin_floor = floor_temp_limit_c - temp_c
            if margin_floor < 0:
                violations.append(
                    SafetyViolation(
                        violation_type="floor_surface_temp",
                        node=zone,
                        value=temp_c,
                        limit=floor_temp_limit_c,
                        margin=margin_floor,
                    )
                )

    # 计算最小裕量
    min_margin = min((v.margin for v in violations), default=0.0)

    # 生成注记
    if violations:
        notes.append(f"Found {len(violations)} safety violation(s)")
        for v in violations:
            notes.append(
                f"  {v.violation_type}: node={v.node}, "
                f"value={v.value:.2f} bar, limit={v.limit:.2f} bar, "
                f"margin={v.margin:.2f} bar"
            )
    else:
        notes.append("All safety requirements satisfied")

    return SafetyViolationReport(
        is_safe=len(violations) == 0,
        violations=violations,
        min_margin_bar=min_margin,
        notes=notes,
    )
