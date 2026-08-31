"""读取 composer 产出（gpkg）→ 建筑。

``load_buildings_from_gpkg`` 用 ``pyogrio`` 读 gpkg 的 ``buildings`` 层
（属性读取，几何丢弃），映射到 ``list[BuildingSpec]``。
列缺失时用合理默认值兜底。

测试通过 ``_read_layer`` 注入缝绕过真实 gpkg。

注：仿真天气（逐时 ``boundary.WeatherProfile``）由请求体承载，
不从 composed 的 meta.json 解析 —— meta.json 的 ``weather`` 是气候态
（``contracts.physical.WeatherProfile``），与仿真所需的逐时序列不同。
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pandas as pd

from contracts.sim_spec import BuildingSpec

# gpkg buildings 层列名 → BuildingSpec 字段（仅列名不同的需映射）
_COLUMN_MAP: dict[str, str] = {
    "building_id": "building_id",
    "building_type": "building_type",
    "era": "era",
    "floor_area_m2": "floor_area_m2",
    "footprint_area_m2": "footprint_area_m2",
    "n_floors": "n_floors",
    "U_wall_W_per_m2K": "U_wall_W_per_m2K",
    "U_roof_W_per_m2K": "U_roof_W_per_m2K",
    "SHGC": "SHGC",
    "ACH": "ACH",
    "climate_zone": "climate_zone",
    "centroid_lon": "centroid_lon",
    "centroid_lat": "centroid_lat",
    "is_heated": "is_heated",
    "zone_id": "zone_id",
    "station_id": "station_id",
    "super_zone_id": "super_zone_id",
    "height_m": "height_m",
    # 2026-08-10 spec：逐栋热工/末端/时段/水力学
    "terminal_type": "terminal_type",
    "design_supply_return_C": "design_supply_return_C",
    "radiator_exp_b": "radiator_exp_b",
    "system_layout": "system_layout",
    "radiant_reduction": "radiant_reduction",
    "tn_C": "tn_C",
    "tn_range_C": "tn_range_C",
    "thermal_mass_kJ_per_m2K": "thermal_mass_kJ_per_m2K",
    "internal_gains_W_per_m2": "internal_gains_W_per_m2",
    "ventilation_ratio": "ventilation_ratio",
    "has_dhw": "has_dhw",
    "persons": "persons",
    "dhw_unit_L_per_person_day": "dhw_unit_L_per_person_day",
    "dhw_storage": "dhw_storage",
    "schedule_type": "schedule_type",
    "schedule_seed": "schedule_seed",
    "connection_type": "connection_type",
    "indoor_pressure_drop_kPa": "indoor_pressure_drop_kPa",
    "design_flow_t_per_h": "design_flow_t_per_h",
    "existing_or_planned": "existing_or_planned",
    "metering_and_thermostat": "metering_and_thermostat",
    # 2026-08-12 spec：蓄冷 4 列（None 语义——缺列/NaN → None = 无蓄冷，
    # 与 tn_C 同规则，绝不可进下方 _DEFAULTS）
    "cold_storage_capacity_MWh": "cold_storage_capacity_MWh",
    "cold_storage_power_MW": "cold_storage_power_MW",
    "cold_storage_rte": "cold_storage_rte",
    "cold_storage_cop": "cold_storage_cop",
}

# 缺列时的默认值
_DEFAULTS: dict[str, Any] = {
    "building_type": "residential",
    "era": None,
    "n_floors": 1,
    "U_wall_W_per_m2K": 0.8,
    "U_roof_W_per_m2K": 0.5,
    "SHGC": 0.5,
    "ACH": 0.5,
    "climate_zone": "2",
    "centroid_lon": 0.0,
    "centroid_lat": 0.0,
    "is_heated": True,
    "zone_id": "0",
    "station_id": "0",
    "super_zone_id": "0",
    "height_m": 3.0,
    # 2026-08-10 spec：逐栋热工/末端/时段/水力学。
    # 注意：tn_C / thermal_mass / internal_gains / persons / dhw_unit /
    # schedule_seed / design_flow 是 None 语义（缺列→回退类型级查表），
    # 绝对不能出现在 _DEFAULTS 里——否则缺列时被硬塞非 None 值。
    "terminal_type": "radiator",
    "design_supply_return_C": "95/70",
    "radiator_exp_b": 0.3,
    "system_layout": "double_pipe",
    "radiant_reduction": 1.0,
    "tn_range_C": 2.0,
    "ventilation_ratio": 0.0,
    "has_dhw": True,
    "dhw_storage": False,
    "schedule_type": "residential_24h",
    "connection_type": "direct",
    "indoor_pressure_drop_kPa": 15.0,
    "existing_or_planned": "existing",
    "metering_and_thermostat": False,
}


def _read_layer_default(path: str | Path, *, layer: str = "buildings") -> pd.DataFrame:
    """默认的 gpkg 读取实现（pyogrio）。"""
    import pyogrio

    return cast(pd.DataFrame, pyogrio.read_dataframe(str(path), layer=layer))


def load_buildings_from_gpkg(
    gpkg_path: str | Path,
    *,
    layer: str = "buildings",
    _read_layer: Callable[..., pd.DataFrame] | None = None,
) -> list[BuildingSpec]:
    """读 gpkg buildings 层 → list[BuildingSpec]。几何丢弃。

    Parameters
    ----------
    gpkg_path : path
        ``{city}.gpkg`` 路径。
    layer : str
        层名，默认 ``"buildings"``。
    _read_layer : callable or None
        注入缝：``(path, layer=...) -> DataFrame``。为 ``None`` 时用 pyogrio。
    """
    reader = _read_layer if _read_layer is not None else _read_layer_default
    df = reader(gpkg_path, layer=layer)

    buildings: list[BuildingSpec] = []
    for _, row in df.iterrows():
        kv: dict[str, Any] = {}
        for col, field in _COLUMN_MAP.items():
            if col in df.index.names or col in getattr(df, "columns", []):
                val = row[col]
                # pandas NaN → None / default
                if pd.isna(val):
                    val = _DEFAULTS.get(field)
                kv[field] = val
        # 补全缺失列的默认值
        for field, default in _DEFAULTS.items():
            kv.setdefault(field, default)
        # building_id 转 str
        kv["building_id"] = str(kv.get("building_id", ""))
        # zone_id 转 str（composer gpkg 为 int OPTICS 标签；BuildingSpec 契约 str）
        kv["zone_id"] = str(kv.get("zone_id") or "0")
        # 三级递阶（Phase 2）：station_id / super_zone_id 转 str。
        # station_id 缺列时回退到 zone_id（向后兼容：无 station_id 列的
        # 旧 gpkg 行为不变——引擎按 zone_id 分组）。
        kv["station_id"] = str(kv.get("station_id") or kv.get("zone_id", "0"))
        kv["super_zone_id"] = str(kv.get("super_zone_id") or "0")
        # 数值字段保底（防止全空列）
        for num_field in ("floor_area_m2", "n_floors", "height_m"):
            if kv.get(num_field) is None:
                kv[num_field] = _DEFAULTS.get(num_field, 1)

        # footprint_area_m2：缺列/NaN 时推导为 floor_area_m2 / max(n_floors, 1)，
        # 而非默认 1 m²。
        #
        # 物理依据（2026-08-05 标定，warm-up 过热 34–54°C 根因）：
        # 真实 composer gpkg（如西安）无 footprint 列；旧代码默认 1 m² 使
        # ``envelope_to_rc`` 的 wall_area = 4·sqrt(1)·height ≈ 4·height、
        # 体积 = height m³，围护+渗透总传热系数仅 ~7 W/K——比正确量级
        # （floor/n_floors 几何）低估约 20 倍。而内热 Q_int 按真实 floor_area
        # 缩放，自由运行平衡温度 ΔT = (Q_int+solar)/g_total 虚高至 +30~50°C。
        # floor_area / n_floors 是规则柱体建筑的定义性关系（floor = footprint
        # × n_floors），仅用 gpkg 既有列，无新依赖。
        if kv.get("footprint_area_m2") is None:
            n_floors = float(kv.get("n_floors") or 1.0)
            n_floors = n_floors if n_floors > 0 else 1.0
            floor_area = float(kv.get("floor_area_m2") or 1.0)
            kv["footprint_area_m2"] = max(floor_area / n_floors, 1.0)
        buildings.append(BuildingSpec(**kv))

    return buildings


def load_composed(
    city: str,
    *,
    composed_root: str | Path = "data/composed",
) -> list[BuildingSpec]:
    """读某城市的 composer 产出 → 建筑清单。

    Returns
    -------
    list[BuildingSpec]
        该城市所有建筑的物理参数。

    Raises
    ------
    FileNotFoundError
        gpkg 不存在。
    """
    root = Path(composed_root) / "city" / city
    gpkg_path = root / f"{city}.gpkg"

    if not gpkg_path.is_file():
        raise FileNotFoundError(f"Composer gpkg not found: {gpkg_path}")

    return load_buildings_from_gpkg(gpkg_path)
