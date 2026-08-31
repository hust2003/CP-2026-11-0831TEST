"""组装 SimSpec：composed（建筑 + 天气）+ derived（热源/管网/储热）。

``assemble_sim_spec`` 是 ``SimulationEngine`` 的入口：
读某城市的 composer 产出 + 某场景的 thermanexus 设计，合并为完整的
``SimSpec``。

无 thermanexus 设计时（``scenario_id`` 为 ``None`` 或 derived 缺失），
用 ``default_design`` 生成一个默认热源（燃气锅炉，容量 = 总设计热负荷 × 1.2），
保证 demo / 无 derived 场景也能跑。
"""

from __future__ import annotations

from pathlib import Path

from contracts.sim_spec import (
    BuildingSpec,
    DerivedDesign,
    NetworkDesign,
    SimSpec,
    SourceSpec,
)
from thermasim.data.composer_bridge import load_composed
from thermasim.data.derived import load_derived


def _total_design_load_mw(buildings: list[BuildingSpec]) -> float:
    """估算总设计热负荷 [MW]（设计室外 -10°C，室内按各类型设定温度）。

    用于 ``default_design`` 的锅炉容量估算。
    """
    from contracts.sim_spec import envelope_to_rc

    total_w = 0.0
    for b in buildings:
        if not b.is_heated:
            continue
        rc = envelope_to_rc(b)
        # 设计热负荷 ≈ (g_env + g_inf) · (T_setpoint - T_outdoor_design)
        # emitter_UA = Q_design / (T_supply_design - T_setpoint)
        # → Q_design = emitter_UA · (75 - setpoint)
        q_design = rc.emitter_UA * (75.0 - rc.setpoint)
        total_w += max(q_design, 0.0)
    return total_w / 1e6


def default_design(buildings: list[BuildingSpec]) -> DerivedDesign:
    """无 thermanexus 设计时的默认：node "0" 一台燃气锅炉。

    容量 = 总设计热负荷 × 1.2（裕度）。
    """
    load_mw = _total_design_load_mw(buildings)
    capacity = max(load_mw * 1.2, 1.0)  # 至少 1 MW

    return DerivedDesign(
        scenario_id="default",
        city="",
        pipes=[],
        sources=[
            SourceSpec(
                source_id="default_boiler",
                node="0",
                technology="gas_boiler",
                capacity_MW=round(capacity, 2),
                cop_or_efficiency=0.9,
                ramp_rate_pct_per_h=0.5,
                min_load_pct=0.2,
                fuel_type="natural_gas",
                emission_factor_tCO2_per_MWh=0.2,
            )
        ],
        storage=[],
        network=NetworkDesign(),
    )


def assemble_sim_spec(
    city: str,
    scenario_id: str | None = None,
    *,
    composed_root: str | Path = "data/composed",
    derived_root: str | Path = "data/derived",
) -> SimSpec:
    """主入口：读 composed(city) + derived(scenario_id) → SimSpec。

    Parameters
    ----------
    city : str
        城市名（对应 ``data/composed/city/{city}/``）。
    scenario_id : str or None
        derived 子目录名。为 ``None`` 或 derived 缺失时使用默认设计。
    composed_root, derived_root : path
        根目录。

    Returns
    -------
    SimSpec
        完整物理契约（仿真天气由请求体承载，不在此处）。

    Raises
    ------
    FileNotFoundError
        composed 数据（gpkg）不存在。
    """
    buildings = load_composed(city, composed_root=composed_root)

    derived: DerivedDesign | None = None
    if scenario_id is not None:
        derived_path = Path(derived_root) / scenario_id
        if derived_path.is_dir():
            derived = load_derived(scenario_id, derived_root=derived_root)

    if derived is None:
        derived = default_design(buildings)

    return SimSpec(
        scenario_id=derived.scenario_id or scenario_id or f"{city}-default",
        city=city,
        buildings=buildings,
        pipes=derived.pipes,
        sources=derived.sources,
        storage=derived.storage,
        network=derived.network,
    )
