"""S1b — 虚拟场景生成器：参数化多档虚拟场景（对比实验控制变量）。

档位:
- ``medium``     : C1/C3/C6 基准对比（Z=5–10）→ ``virtual-medium-001``
- ``sweep-{N}``  : C2 尺度律（仅变热源数 N，其余固定）→ ``virtual-sweep-{N}``
- ``loop-{L}``   : C7 相变（仅变内环数 L，其余固定）→ ``virtual-loop-{L}``
- ``tier``      : 四档竞赛场景（P0/P1 实验主战场）→ virtual-north/
  smallcity/south-001 + virtual-north-waste-001（赛题点名技术：工业余热 +
  跨季节储热，2026-08-16）

参数化结论（实现前调研，2026-08-13）
-------------------------------------
composer virtual **不支持**热源数/区数直接参数化，JSON 层参数化回退是合法路径：

1. ``composer virtual`` CLI 只接受 ``config``/``--seed``/``--out-dir``
   （``composer/cli.py``），``compose_virtual_city()``（``composer/virtual_city.py``）
   只转发 seed/out_dir——无 ``--max-zones``/``--n-sources`` 参数。
2. YAML 仅支持 ``scale`` 覆盖（``n_buildings``/``n_clusters``/``radius_km``，
   ``data/config/virtual/scale_presets.yaml``）——只能间接控制物理城市尺度
   （分区数 ≈ n_clusters，经 OPTICS + merge 上限），控制不了热源数。
3. 场景热源数完全不由 composer 决定：forge 固定装配 6 项
   ``technologies.sources``（LP 源集 |I| = ``len(technologies.sources)``，
   ``thermanexus/data/pipeline.py`` ``source_ids``）——这是热源数的唯一杠杆。

因此生成路径为 **JSON 层参数化**（保持 zones/负荷/管网其余不变）：

- 基础场景：``virtual-small-001``（既有 4 zones compose 产物）供 sweep 档；
  medium/loop 档按需新 compose ``virtual-medium-001``（medium preset 上界
  ``n_buildings=80000`` + ``n_clusters=10`` 覆盖 → OPTICS 分区 ~6–8 zones，
  YAML 由脚本生成到 ``data/derived/_virtual_yamls/``）——"新生成一个基础档"
  （plan Task 3 允许）。注意 ``recommended_max_zones`` 按栋数/1 万封顶：
  40000 栋只允许 4 zones（实测被 cap 合并），80000 栋 cap=8。
- forge 重放（``build_scenario_from_composer`` + ``MultiZoneBuilder``）→ JSON。
- ``apply_spec()`` 在 JSON 层施加控制变量：
  - ``max_zones`` → ``spatial.zones`` 裁剪（≤N，同步删 incident pipes）
  - ``n_sources`` → ``technologies.sources`` 数量：少于基础 6 项时按
    ``_DROP_ORDER`` 裁剪（先裁 inert/零容量技术）；多于 6 项时先启用
    catalogue（``data/resources/techno_economic.json``）中未启用的真实技术
    ——名称不变 → catalogue 经济参数 + 名称燃料路由均正确
    （``water_source_hp``/``industrial_waste_heat`` 同步解锁 zone siting；
    不含 absorption_chiller——制冷机组在供热 LP 中廉价免费会扭曲最优解）。
    catalogue 扩展上限 9（6+3）；N>9 克隆条目——克隆名无 catalogue 经济
    参数（capex/燃料成本归零），仅 LP 规模用途（``run_scenario_pipeline``
    硬编码默认 catalogue 路径，无注入通道——C2 只测规模/耗时；N>9 档的
    目标值不作为经济口径消费）
  - ``n_loops`` → 网络闭合环管（C7 预留，provisional——长度/管径占位）
- 每档 ``meta.description`` 追加档位与参数标注（可追溯）。

用法::

    uv run python scripts/virtual_scenario_gen.py medium --verify-lp
    uv run python scripts/virtual_scenario_gen.py sweep --n 5 10 15 --verify-lp
    uv run python scripts/virtual_scenario_gen.py loop --l 0 2 4
    uv run python scripts/virtual_scenario_gen.py tier --verify-lp --timeout 1800
    uv run python scripts/virtual_scenario_gen.py tier --ids virtual-south-001

产出: ``data/derived/<out_id>/scenario.json``（meta.id == out_id）
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# 基础 compose 产物（worktree 经 symlink 直写主 checkout 的 data/composed）。
_SMALL_ID = "virtual-small-001"
_MEDIUM_ID = "virtual-medium-001"
_SMALL_100K_ID = "virtual-small-100k-001"
_MEDIUM_100K_ID = "virtual-medium-100k-001"
_COMPOSED_VIRTUAL = _PROJECT_ROOT / "data" / "composed" / "virtual"
_DERIVED = _PROJECT_ROOT / "data" / "derived"
_YAML_DIR = _DERIVED / "_virtual_yamls"

# 裁剪优先序：先裁 inert/零容量技术（虚拟城市 siting 默认 solar_max_mw=0），
# 保证 sweep-5 的可行域与最优解不变形（只少一个不可用选项）。forge 固定装配
# 的基础 6 项即 _DROP_ORDER 全集：coal_chp / gas_boiler / air_source_hp /
# solar_thermal / biomass_boiler / electric_boiler。
_DROP_ORDER = [
    "solar_thermal",
    "electric_boiler",
    "biomass_boiler",
    "air_source_hp",
    "gas_boiler",
    "coal_chp",
]
# catalogue（data/resources/techno_economic.json）中基础 6 项之外的扩展序。
# 不含 absorption_chiller：制冷机组在供热投资 LP 中作为廉价零燃料高品位热源
# 会结构性扭曲最优解（capex 800/kW + fuel 0）——不参与热源数扩展。
_EXTRA_SOURCES = [
    "water_source_hp",
    "industrial_waste_heat",
    "wind_heat",
]
# 扩展 industrial_waste_heat 时的逐 zone 可用量 [MW]（虚拟城市可设计为有工业余热）。
_WASTE_HEAT_MAX_MW = 50.0

_DEFAULT_TIMEOUT_S = 900
_THREADS = 8

# YAML 缺失时的硬编码回退（向后兼容）——与 data/config/virtual/tiers.yaml 同构。
_TIER_SPECS_FALLBACK: dict[str, dict[str, Any]] = {
    "virtual-north-001": {
        "max_zones": 5, "n_sources": 7, "seed": 42,
        "heating_season": {"start": "11-01", "end": "03-31"},
        "existing_sources": {"coal_chp": 300.0, "gas_boiler": 200.0},
        "existing_first": True,
    },
    "virtual-north-waste-001": {
        "max_zones": 5, "n_sources": 8, "seed": 42,
        "heating_season": {"start": "11-01", "end": "03-31"},
        "existing_sources": {"coal_chp": 300.0, "gas_boiler": 200.0},
        "existing_first": True,
        "allow_storage_investment": True,
        "include_summer_periods": True,
        "waste_heat_max_mw": 100.0,
        "storage_overrides": {"pit_storage": {"capacity_MWh": 50000.0}},
    },
    "virtual-smallcity-001": {
        "max_zones": 3, "n_sources": 4, "seed": 42,
        "heating_season": {"start": "11-01", "end": "02-28"},
        "existing_sources": {"gas_boiler": 100.0},
        "existing_first": True,
    },
    "virtual-south-001": {
        "max_zones": 4, "n_sources": 4, "seed": 42,
        "heating_season": {"start": "12-01", "end": "02-28"},
        "existing_sources": {},
        "existing_first": False,
    },
}


def medium_spec() -> dict[str, Any]:
    """medium 档规格（Z=5–10，默认值）。

    Returns
    -------
    dict
        ``{"max_zones": 8, "n_sources": 8, "seed": 42}``——C1/C3/C6 基准档。
    """
    return {"max_zones": 8, "n_sources": 8, "seed": 42}


def sweep_specs(n_list: list[int]) -> list[dict[str, Any]]:
    """sweep 档规格：仅 ``n_sources`` 变化，其余（zones/seed）固定——控制变量前提。

    Parameters
    ----------
    n_list : list[int]
        热源数序列（如 ``[5, 10, 15]``）。

    Returns
    -------
    list[dict]
        每项 ``{"max_zones": 8, "n_sources": N, "seed": 42}``。
    """
    base = {"max_zones": 8, "seed": 42}
    return [
        {"max_zones": base["max_zones"], "n_sources": n, "seed": base["seed"]}
        for n in n_list
    ]


def loop_specs(l_list: list[int]) -> list[dict[str, Any]]:
    """loop 档规格：仅内环数 ``n_loops`` 变化，其余固定（C7 相变预留）。

    Parameters
    ----------
    l_list : list[int]
        内环数序列（如 ``[0, 2, 4]``）。

    Returns
    -------
    list[dict]
        每项 ``{"max_zones": 8, "n_sources": 8, "seed": 42, "n_loops": L}``。
    """
    base = {"max_zones": 8, "n_sources": 8, "seed": 42}
    return [dict(base, n_loops=n_loops) for n_loops in l_list]


def tier_specs() -> dict[str, dict[str, Any]]:
    """三档竞赛场景规格。

    优先从 ``data/config/virtual/tiers.yaml`` 读取（可外部配置）；
    YAML 缺失时回退到硬编码值 ``_TIER_SPECS_FALLBACK``（向后兼容）。

    spec 字段说明：

    - ``max_zones``: 区数上限（``null`` = 数据驱动，不裁剪，由 OPTICS 决定）
    - ``n_sources``: 热源数（与 ``candidate_sources`` 互斥——后者优先）
    - ``candidate_sources``: 候选源精确列表（``list[str]``，有则覆盖 n_sources 语义）
    - 其余同 ``apply_spec()`` 可选键（heating_season / existing_sources /
      existing_first / waste_heat_max_mw / storage_overrides / ...）
    """
    import yaml

    yaml_path = _PROJECT_ROOT / "data" / "config" / "virtual" / "tiers.yaml"
    if yaml_path.exists():
        with open(yaml_path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if data:
            return data
    return _TIER_SPECS_FALLBACK


# ============================================================================
# JSON 层参数化（控制变量在 JSON 层达成）
# ============================================================================


def _trim_zones(raw: dict[str, Any], max_zones: int) -> dict[str, Any]:
    """``spatial.zones`` 裁剪到 ≤ max_zones，同步删 incident pipes。

    保持其余字段不变（负荷/经济/技术/管网剩余字段原样）。虚拟场景无
    substations/legacy_network 引用（greenfield 口径），无需联动清理；
    未来接入带引用场景时由 ``ScenarioModel.model_validate`` 读回兜底暴露。
    """
    zones = raw["spatial"]["zones"]
    if len(zones) <= max_zones:
        return raw
    keep = {z["id"] for z in zones[:max_zones]}
    raw["spatial"]["zones"] = zones[:max_zones]
    net = raw["spatial"]["network"]
    net["pipes"] = [
        p
        for p in net.get("pipes", [])
        if p.get("from_zone") in keep and p.get("to_zone") in keep
    ]
    return raw


def _unlock_siting(
    raw: dict[str, Any], tech: str, waste_heat_max_mw: float | None = None
) -> None:
    """扩展 water_source_hp / industrial_waste_heat 时解锁逐 zone siting 上限。

    虚拟城市默认 ``water_source_available=false`` / ``waste_heat_max_mw=0``
    （C10 siting 约束会把对应技术容量设零）——不解锁则扩展出的源是死容量，
    "n_sources 语义 = 可用热源数"落空。solar_thermal 维持零容量（inert，
    裁剪语义依赖它）。

    ``waste_heat_max_mw`` 允许档位按城市尺度覆盖（north-waste 大城市
    100 MW/zone，默认 _WASTE_HEAT_MAX_MW=50）——余热潜力是档位规格参数，
    与 n_sources 同属 JSON 层控制变量。
    """
    for zone in raw["spatial"]["zones"]:
        sit = zone.setdefault("siting", {})
        if tech == "water_source_hp":
            sit["water_source_available"] = True
        elif tech == "industrial_waste_heat":
            sit["waste_heat_max_mw"] = (
                waste_heat_max_mw if waste_heat_max_mw is not None
                else _WASTE_HEAT_MAX_MW
            )


def _set_sources(
    raw: dict[str, Any], n_sources: int, waste_heat_max_mw: float | None = None
) -> dict[str, Any]:
    """``technologies.sources`` 数量 == n_sources（热源数控制变量）。

    裁剪：按 ``_DROP_ORDER`` 优先删 inert/边缘技术（名称不变 → catalogue
    经济参数与名称燃料路由保持正确）。
    扩展：先启用 catalogue 真实技术（6+3=9 项上限，含 siting 解锁）；耗尽
    后克隆条目（``{tech}_c{k}``，无 catalogue 经济参数——capex/燃料成本
    归零，仅 LP 规模用途，C2 尺度律消费，经济性注记见模块 docstring）。
    ``waste_heat_max_mw`` 透传给 ``_unlock_siting``（余热潜力档位参数）。
    """
    sources = raw["technologies"]["sources"]
    current = list(sources.keys())
    if len(current) == n_sources:
        return raw
    if len(current) > n_sources:
        for tech in _DROP_ORDER:
            if len(sources) <= n_sources:
                break
            if tech in sources:
                del sources[tech]
        while len(sources) > n_sources:  # 防御：DROP_ORDER 覆盖全部基础项，理论不达
            del sources[list(sources)[-1]]
        return raw
    # 扩展：catalogue 真实技术优先（上限 6+3=9；不含 absorption_chiller）。
    for tech in _EXTRA_SOURCES:
        if len(sources) >= n_sources:
            break
        if tech not in sources:
            sources[tech] = {"enabled": True, "is_existing": False, "overrides": {}}
            _unlock_siting(raw, tech, waste_heat_max_mw=waste_heat_max_mw)
    # catalogue 耗尽（>9）→ 克隆（LP 规模用途，见模块 docstring 经济性注记）。
    pool = list(sources.keys())
    k = 0
    while len(sources) < n_sources:
        tech = pool[k % len(pool)]
        name = f"{tech}_c{k}"
        if name not in sources:
            sources[name] = {"enabled": True, "is_existing": False, "overrides": {}}
        k += 1
    return raw


def _set_candidate_sources(
    raw: dict[str, Any], candidate: list[str], waste_heat_max_mw: float | None = None
) -> dict[str, Any]:
    """按候选源列表设定 ``technologies.sources``（精确控制热源组成）。

    从基础 6 项（``_DROP_ORDER`` 全集）出发：

    - 禁用不在 ``candidate`` 中的源（按 ``_DROP_ORDER`` 逆序裁）
    - 启用 ``candidate`` 中缺失的源（从 catalogue 真实技术 +
      ``_EXTRA_SOURCES`` 序，自动解锁 water_source_hp / industrial_waste_heat
      的逐 zone siting）

    与 ``_set_sources``（计数语义）互斥——``apply_spec`` 优先使用本函数。
    ``candidate`` 可含任意 catalogue 技术名（不限于基础 6 + _EXTRA_SOURCES），
    新增条目统一用默认 ``{"enabled": True, "is_existing": False, "overrides": {}}``。
    """
    sources = raw["technologies"]["sources"]
    # 禁用不在 candidate 中的源（按 _DROP_ORDER 逆序裁，优先删 inert/边缘技术）
    for tech in reversed(_DROP_ORDER):
        if tech not in candidate and tech in sources:
            del sources[tech]
    # 启用 candidate 中缺失的源
    for tech in candidate:
        if tech not in sources:
            sources[tech] = {"enabled": True, "is_existing": False, "overrides": {}}
            _unlock_siting(raw, tech, waste_heat_max_mw=waste_heat_max_mw)
    return raw


def _add_loops(raw: dict[str, Any], n_loops: int) -> dict[str, Any]:
    """C7 相变（provisional）：内环数 = 新增闭合环管数。

    在网络图上逐条添加"跳跃"管段（z_i ↔ z_{i+2} 起跳）——每条新增使环数
    （E−V+1）增 1。长度/管径为占位默认（5000 m / DN1000），C7 正式拆解时
    按真实几何/定径重做；meta.description 已标注 provisional。
    """
    zones = [z["id"] for z in raw["spatial"]["zones"]]
    pipes = raw["spatial"]["network"]["pipes"]
    existing = {(p["from_zone"], p["to_zone"]) for p in pipes}
    existing |= {(p["to_zone"], p["from_zone"]) for p in pipes}
    n = len(zones)
    added = 0
    step = 2
    while added < n_loops and n > 2 and step < n:
        for i in range(n):
            if added >= n_loops:
                break
            a, b = zones[i], zones[(i + step) % n]
            if a != b and (a, b) not in existing:
                pipes.append(
                    {
                        "from_zone": a,
                        "to_zone": b,
                        "length_m": 5000.0,
                        "diameter_mm": 1000.0,
                        "is_existing": False,
                        "delta_p_pa": None,
                    }
                )
                existing.add((a, b))
                existing.add((b, a))
                added += 1
        step += 1
    return raw


def _zone_floor_share(raw: dict[str, Any]) -> list[float]:
    """每 zone 楼面面积占比（既有容量按需求占比分布——需求对面积严格线性，
    data/demand.py scale 因子；无面积数据时均分兜底）。"""
    totals = [
        sum(
            float(a.get("total_floor_area_m2", 0.0) or 0.0)
            for a in zone.get("building_archetypes", [])
        )
        for zone in raw["spatial"]["zones"]
    ]
    n = len(totals)
    s = sum(totals)
    if n == 0 or s <= 0:
        return [1.0 / n] * n if n else []
    return [t / s for t in totals]


def _sync_sitting_from_model(raw: dict[str, Any], scenario: Any) -> None:
    """从 Pydantic 模型显式复制 sitting 到 raw dict。

    ``model_dump()`` 序列化嵌套 ``SitingConstraints`` 在 Pydantic v2.13
    下不稳定（部分调用返回 ``None``，已知 bug）。此函数从 Pydantic
    模型（descriptor 访问始终正确）显式复制每 zone 的 ``siting`` dict
    到 raw dict，确保下游 ``apply_spec`` 看到正确的 siting 数据。
    """
    model_zones = list(getattr(scenario.spatial, "zones", []))
    raw_zones = raw.get("spatial", {}).get("zones", [])
    for k, mzone in enumerate(model_zones):
        if k >= len(raw_zones):
            break
        siting = getattr(mzone, "siting", None)
        if siting is not None:
            raw_zones[k]["siting"] = siting.model_dump()


def _sitting_upper_bound(tech: str, siting: Any) -> float:
    """选址上限 [MW]——复用 optimization C10 siting_caps 逻辑。

    未列出的技术不受选址约束（返回 +inf，即始终可选址）。
    """
    if isinstance(siting, dict):
        get = lambda key, default: siting.get(key, default)
    else:
        get = lambda key, default: getattr(siting, key, default)
    if tech == "solar_thermal":
        return float(get("solar_max_mw", 0.0) or 0.0)
    if tech == "water_source_hp":
        return 1e9 if get("water_source_available", False) else 0.0
    if tech == "industrial_waste_heat":
        return float(get("waste_heat_max_mw", 0.0) or 0.0)
    if tech in ("gas_chp", "gas_boiler"):
        return 1e9 if get("gas_available", True) else 0.0
    return float("inf")  # 未列出技术始终可选址


def _set_existing_sources(raw: dict[str, Any], existing: dict[str, float]) -> None:
    """逐 zone 写既有容量（existing_first 的容量下限数据源，investment.py:551-561）。

    ``existing`` 为场景级总量 {tech: MW}（spec §4 表格）。每项技术仅
    分配到 **可选址**（siting 上限 > 0）的 zone，按这些 zone 的楼面面积
    占比分布（不可选址 zone 不写，避免 investment.py existing_first
    验证报 "既有容量超过 siting 上限"）。空 dict 不写（新建场景保持无字段）。
    调用方保证 tech 已在 ``_set_sources`` 后的源集内（档位不变式由
    tier_specs 测试守卫）。
    """
    if not existing:
        return
    zones = raw["spatial"]["zones"]
    floor_totals = _zone_floor_share(raw)

    # 每项技术：确定可选址 zone 子集，按楼面面积占比分布容量
    for tech, mw_total in existing.items():
        # (zone_index, floor_area) 列表——仅可选址 zone
        sittable = [
            (k, floor_totals[k])
            for k, zone in enumerate(zones)
            if _sitting_upper_bound(tech, zone.get("sitting")) > 0.0
        ]
        total_area = sum(fa for _, fa in sittable)
        if total_area <= 0.0:
            # 无可选址 zone → 该项技术无法放置，跳过（数据不一致，
            # 但不抛异常：保持场景可解）
            continue
        for k, fa in sittable:
            zones[k]["existing_sources"] = zones[k].get("existing_sources", {})
            zones[k]["existing_sources"][tech] = round(mw_total * (fa / total_area), 2)


def apply_spec(raw: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    """在场景 JSON 字典上施加档位规格（控制变量，JSON 层达成）。

    依次施加：zones 上限裁剪 → 热源数设定（含余热潜力档位参数）→ 既有容量
    （existing_first 下限数据）→ 供暖季窗口（可选）→ 既有优先/储热解禁/夏季
    时段标志（可选）→ 储热容量覆盖（可选）→ 内环数（可选）。原地改写并返回
    同一字典——调用方随后 ``ScenarioModel.model_validate`` 兜底校验。
    可选键缺省不施加（旧档位零回归）。
    """
    max_z = spec.get("max_zones")
    if max_z is not None:           # null = 数据驱动，不裁剪（由 OPTICS 决定）
        raw = _trim_zones(raw, int(max_z))
    # 热源数/候选源设定：candidate_sources 精确列表优先于 n_sources 计数
    candidate = spec.get("candidate_sources")
    if candidate is not None:
        raw = _set_candidate_sources(
            raw, candidate, waste_heat_max_mw=spec.get("waste_heat_max_mw")
        )
    else:
        raw = _set_sources(
            raw, int(spec["n_sources"]), waste_heat_max_mw=spec.get("waste_heat_max_mw")
        )
    _set_existing_sources(raw, spec.get("existing_sources") or {})
    hs = spec.get("heating_season")
    if hs is not None:
        raw.setdefault("temporal", {})["heating_season"] = {
            "start": hs["start"], "end": hs["end"],
        }
    if spec.get("existing_first") is not None:
        raw.setdefault("optimization", {})["existing_first"] = bool(
            spec["existing_first"]
        )
    if spec.get("allow_storage_investment") is not None:
        raw.setdefault("optimization", {})["allow_storage_investment"] = bool(
            spec["allow_storage_investment"]
        )
    if spec.get("include_summer_periods") is not None:
        raw.setdefault("optimization", {})["include_summer_periods"] = bool(
            spec["include_summer_periods"]
        )
    storage_ov = spec.get("storage_overrides")
    if storage_ov:
        raw.setdefault("technologies", {}).setdefault("storage", {})
        for tech, overrides in storage_ov.items():
            entry = raw["technologies"]["storage"].setdefault(
                tech, {"enabled": True, "is_existing": False, "overrides": {}}
            )
            entry.setdefault("overrides", {}).update(overrides)
    n_loops = spec.get("n_loops")
    if n_loops is not None:  # 显式判断——n_loops=0 是合法档位（loop-0），不可当 falsy 跳过
        raw = _add_loops(raw, int(n_loops))
    urban = spec.get("urban_zone_ids")
    rural = spec.get("rural_zone_ids")
    if urban is not None or rural is not None:
        raw = _apply_pipe_investment_decision(
            raw,
            urban_zone_ids=set(urban) if urban else None,
            rural_zone_ids=set(rural) if rural else None,
        )
    return raw


def _apply_pipe_investment_decision(
    raw,
    *,
    urban_zone_ids=None,
    rural_zone_ids=None,
):
    """Apply pipe investment decision to a raw scenario JSON dict."""
    from contracts.scenario import PipeDef, ZoneConfig
    from thermanexus.forge.pipe_investment import decide_pipe_investment

    zone_cfgs = [
        ZoneConfig(id=z["id"], name=z.get("name", z["id"]),
                    building_archetypes=z.get("building_archetypes", []))
        for z in raw.get("spatial", {}).get("zones", [])
    ]
    raw_pipes = raw.get("spatial", {}).get("network", {}).get("pipes", [])
    pipe_defs = [_dict_to_pipe(p) for p in raw_pipes]
    kept = decide_pipe_investment(
        pipe_defs, zone_cfgs, config=None,
        urban_zone_ids=urban_zone_ids, rural_zone_ids=rural_zone_ids,
    )
    raw.setdefault("spatial", {}).setdefault("network", {})["pipes"] = [
        {"from": p.from_zone, "to": p.to_zone, "length_m": p.length_m,
         "diameter_mm": p.diameter_mm, "is_existing": p.is_existing}
        for p in kept
    ]
    return raw


def _dict_to_pipe(d):
    """Convert a raw JSON pipe dict to a PipeDef."""
    return PipeDef(
        from_zone=d.get("from_zone", d.get("from", "")),
        to_zone=d.get("to_zone", d.get("to", "")),
        length_m=float(d.get("length_m", 0.0)),
        diameter_mm=float(d.get("diameter_mm", 300.0)),
        is_existing=bool(d.get("is_existing", False)),
    )


# ============================================================================
# 基础场景 compose + forge
# ============================================================================


def _medium_yaml_config() -> dict[str, Any]:
    """medium 基础档虚拟城市 YAML 配置（scale preset medium + 确定性覆盖）。

    分区数关键驱动（2026-08-13 compose 实测结论）：``recommended_max_zones``
    按 ``n_buildings / 10_000`` 封顶（``composer/zone_partition.py``）——
    40000 栋只允许 4 zones（实测 OPTICS 10 簇被 cap 合并到 4）。取 preset
    medium 上界 ``n_buildings=80000``（cap=8）+ ``n_clusters=10``（OPTICS
    自然簇 ~8–10）→ 分区落 ~6–8 zones（medium 档 Z=5–10 目标）。
    """
    return {
        "city": _MEDIUM_ID,
        "province": "陕西省",
        "climate_zone": "2",
        "center": {"lon": 108.94, "lat": 34.26},
        "seed": 42,
        "scale": {
            "preset": "medium",
            "n_buildings": 80000,
            "n_clusters": 10,
            "radius_km": 12.0,
        },
        "layout": {
            "cluster_std_km": 0.8,
            "road_grid_spacing_m": 200,
            "building_type_mix": {
                "residential": 0.65,
                "commercial": 0.20,
                "public": 0.10,
                "industrial": 0.05,
            },
        },
        "demographics": {
            "population_total": 900000,
            "heating_area_10k_m2": 3600,
            "heating_area_residential_10k_m2": 2700,
            "heating_area_public_10k_m2": 900,
        },
    }


def _small_100k_yaml_config() -> dict[str, Any]:
    """small 基础档 100K 虚拟城市 YAML 配置（供 smallcity-001 / south-001）。

    ``recommended_max_zones(100K) = 10``，取 ``n_clusters=8`` /
    ``radius_km=10`` → 分区落 ~4 zones（满足 smallcity=3 / south=4）。
    """
    return {
        "city": _SMALL_100K_ID,
        "province": "陕西省",
        "climate_zone": "2",
        "center": {"lon": 108.94, "lat": 34.26},
        "seed": 42,
        "scale": {
            "preset": "small",
            "n_buildings": 100000,
            "n_clusters": 8,
            "radius_km": 10.0,
        },
        "layout": {
            "cluster_std_km": 0.8,
            "road_grid_spacing_m": 200,
            "building_type_mix": {
                "residential": 0.65,
                "commercial": 0.20,
                "public": 0.10,
                "industrial": 0.05,
            },
        },
        "demographics": {
            "population_total": 1000000,
            "heating_area_10k_m2": 4000,
            "heating_area_residential_10k_m2": 3000,
            "heating_area_public_10k_m2": 1000,
        },
    }


def _medium_100k_yaml_config() -> dict[str, Any]:
    """medium 基础档 100K 虚拟城市 YAML 配置（供 north-001 / north-waste-001）。

    ``recommended_max_zones(100K) = 10``，取 ``n_clusters=12`` /
    ``radius_km=15`` → 分区落 ~7 zones（满足 north=5 / north-waste=5）。
    """
    return {
        "city": _MEDIUM_100K_ID,
        "province": "陕西省",
        "climate_zone": "2",
        "center": {"lon": 108.94, "lat": 34.26},
        "seed": 42,
        "scale": {
            "preset": "medium",
            "n_buildings": 100000,
            "n_clusters": 12,
            "radius_km": 15.0,
        },
        "layout": {
            "cluster_std_km": 0.8,
            "road_grid_spacing_m": 200,
            "building_type_mix": {
                "residential": 0.65,
                "commercial": 0.20,
                "public": 0.10,
                "industrial": 0.05,
            },
        },
        "demographics": {
            "population_total": 1200000,
            "heating_area_10k_m2": 4800,
            "heating_area_residential_10k_m2": 3600,
            "heating_area_public_10k_m2": 1200,
        },
    }


def _base_composer_for(out_id: str, scale: str | None = None) -> str:
    """输出场景 id → 基础 compose 产物 id。

    sweep 档固定复用 4 zones 小城（C2 只变热源数，负荷/管网固定）；
    medium/loop 档用 medium 基础城（Z=5–10 目标 + 环数余地）。

    Parameters
    ----------
    scale : str or None
        ``None`` = 默认基础城（small/medium）；``"100k"`` = 100K 建筑级
        基础城（virtual-small/medium-100k-001），用于大规模竞赛城市验证。
    """
    if scale == "100k":
        # 100K 档：south/smallcity 用 small-100k 基座；north/north-waste 用 medium-100k。
        if out_id in ("virtual-south-001", "virtual-smallcity-001"):
            return _SMALL_100K_ID
        return _MEDIUM_100K_ID
    if out_id.startswith("virtual-sweep-") or out_id == _SMALL_ID:
        return _SMALL_ID
    if out_id in ("virtual-south-001", "virtual-smallcity-001"):
        # south 4 zones 原样复用 small 基座；smallcity 3 zones 由 4 裁剪。
        return _SMALL_ID
    return _MEDIUM_ID  # medium/loop/north（north 5 zones 需 medium 基座 cap 8）


def _yaml_config_for(composer_id: str) -> dict[str, Any]:
    """基础 compose 产品 id → YAML 配置字典。"""
    if composer_id == _SMALL_100K_ID:
        return _small_100k_yaml_config()
    if composer_id == _MEDIUM_100K_ID:
        return _medium_100k_yaml_config()
    if composer_id == _MEDIUM_ID:
        return _medium_yaml_config()
    raise FileNotFoundError(f"无 YAML 配置生成器: {composer_id}")


def _ensure_composed(composer_id: str) -> None:
    """确保基础 compose 产物存在；缺失时按需 compose（medium 档）。

    composer virtual 不支持参数化（见模块 docstring）——medium 基础城通过
    脚本生成的 YAML 配置（``data/derived/_virtual_yamls/``，gitignored）
    驱动 ``compose_virtual_city()``，幂等（已有产物即跳过）。
    """
    meta_path = _COMPOSED_VIRTUAL / composer_id / f"{composer_id}_meta.json"
    if meta_path.exists():
        print(f"  compose 产物已存在: {meta_path.parent}（跳过 compose）")
        return
    if composer_id == _SMALL_ID:
        raise FileNotFoundError(
            f"{meta_path} 缺失——virtual-small-001 是既有 compose 产物，"
            "需先恢复（regenerate_scenarios_s2 依赖同一产物）"
        )
    import yaml

    yaml_path = _YAML_DIR / f"{composer_id}.yaml"
    yaml_path.parent.mkdir(parents=True, exist_ok=True)
    if not yaml_path.exists():
        cfg = _yaml_config_for(composer_id)
        yaml_path.write_text(
            yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
    from composer.virtual_city import compose_virtual_city

    print(f"  compose {composer_id}（virtual，~{yaml_path.stem}）...", flush=True)
    warnings = compose_virtual_city(str(yaml_path), out_dir=str(_COMPOSED_VIRTUAL))
    for w in warnings:
        print(f"  ⚠ {w}")


def _annotate(
    description: str, out_id: str, spec: dict[str, Any], actual_zones: int
) -> str:
    """meta.description 追加档位与参数标注（可追溯）。

    ``actual_zones`` 为施加 spec 后的真实区数：sweep 档基础城固定 4 zones，
    与 ``max_zones=8`` 上限不一致——标注实测值，避免 description 误导
    （small 基础城不裁剪，max_zones 仅是上限而非产物值）。
    """
    bits = [
        f"[虚拟生成器 S1b] 档位={out_id}",
        f"max_zones={spec.get('max_zones', '数据驱动')}",
        f"actual_zones={actual_zones}",
        f"n_sources={spec.get('n_sources', '—')}",
        f"seed={spec.get('seed', '—')}",
    ]
    if spec.get("candidate_sources") is not None:
        bits.append(f"candidate_sources={spec['candidate_sources']}")
    if spec.get("n_loops") is not None:
        bits.append(f"n_loops={spec['n_loops']}（provisional，占位环管）")
    if spec.get("heating_season") is not None:
        hs = spec["heating_season"]
        bits.append(f"heating_season={hs['start']}→{hs['end']}")
    if spec.get("existing_sources"):
        bits.append(f"existing_sources={spec['existing_sources']}")
    if spec.get("existing_first") is not None:
        bits.append(f"existing_first={spec['existing_first']}")
    if spec.get("waste_heat_max_mw") is not None:
        bits.append(f"waste_heat_max_mw={spec['waste_heat_max_mw']} MW/zone")
    if spec.get("allow_storage_investment") is not None:
        bits.append(f"allow_storage_investment={spec['allow_storage_investment']}")
    if spec.get("include_summer_periods") is not None:
        bits.append(f"include_summer_periods={spec['include_summer_periods']}")
    if spec.get("storage_overrides"):
        bits.append(f"storage_overrides={spec['storage_overrides']}")
    note = "；".join(bits)
    return f"{description}\n{note}" if description else note


# ============================================================================
# 生成 + 校验
# ============================================================================


def _patch_solver_factory(threads: int = _THREADS) -> None:
    """把 appsi_highs 默认求解器注入为 IPM（内点法）+ 有限线程。

    冗余幂等（solve() 生产默认已 IPM + threads=8，见 solver.py），保留仅为
    对齐 scripts/regenerate_scenarios_s2.py / gen_jinan_scenario.py 先例。
    仅脚本进程内生效。
    """
    import pyomo.environ as pyo

    _orig_factory = pyo.SolverFactory

    def _factory(name: str, *args: Any, **kwargs: Any) -> Any:
        solver = _orig_factory(name, *args, **kwargs)
        if name == "appsi_highs":
            solver.options["solver"] = "ipm"
            solver.options["threads"] = max(1, threads)
        return solver

    pyo.SolverFactory = _factory  # type: ignore[method-assign]


def generate(
    spec: dict[str, Any],
    out_id: str,
    *,
    verify_lp: bool = False,
    timeout_s: int = _DEFAULT_TIMEOUT_S,
    scale: str | None = None,
) -> Path:
    """按规格生成虚拟场景 JSON；``verify_lp=True`` 时跑投资 LP 冒烟。

    Parameters
    ----------
    spec : dict
        档位规格（``medium_spec``/``sweep_specs``/``loop_specs`` 产物）。
    out_id : str
        输出场景 id（目录名与 ``meta.id``，CLAUDE.md 场景 404 陷阱）。
    verify_lp : bool
        生成后跑投资 LP（IPM 注入）并断言出解。
    timeout_s : int
        投资 LP 求解时限秒。
    scale : str or None
        ``None`` = 默认基础城；``"100k"`` = 100K 建筑级基础城。

    Returns
    -------
    Path
        ``data/derived/<out_id>/scenario.json``。
    """
    from contracts.scenario import ScenarioModel  # noqa: E402
    from thermanexus.forge.scenario_builder import (  # noqa: E402
        MultiZoneBuilder,
        build_scenario_from_composer,
    )

    composer_id = _base_composer_for(out_id, scale=scale)
    _ensure_composed(composer_id)

    scenario = build_scenario_from_composer(
        composer_id,
        builder=MultiZoneBuilder,
        city_dir=str(_COMPOSED_VIRTUAL / composer_id),
    )
    if scenario.meta.id != out_id:
        # builder 对带 "-001" 后缀的 slug 会追加成 "-001-001"——回正为规范 id。
        print(f"  note: builder meta.id={scenario.meta.id!r} -> canonical {out_id!r}")
        scenario.meta.id = out_id

    # model_dump() 序列化嵌套 SitingConstraints 在 Pydantic v2.13 下不稳定
    # （部分调用返回 None，已知 bug）。为确保 apply_spec 中 zone.get("sitting")
    # 始终是正确的 dict，从 Pydantic 模型（descriptor 访问始终正确）显式复制
    # sitting 到 raw dict。这绕过了序列化路径的不确定性。
    raw = scenario.model_dump(by_alias=True)
    # 从 Pydantic 模型（descriptor 访问始终正确）构建可靠的 zone_sitting
    # 映射，写回 raw dict。model_dump() 序列化嵌套 SitingConstraints 在
    # Pydantic v2.13 下不稳定（部分返回 None，已知 bug），所以不能依赖
    # raw dict 的 sitting 字段。这里显式覆盖确保 _set_existing_sources
    # 看到正确的 siting 数据。
    for z in scenario.spatial.zones:
        zid = z.id
        sitting_dict = z.siting.model_dump()
        # 按 id 找到 raw dict 中对应的 zone 并覆盖 sitting
        for rz in raw.get("spatial", {}).get("zones", []):
            if rz.get("id") == zid:
                rz["sitting"] = sitting_dict
                break
    raw = apply_spec(raw, spec)
    raw["meta"]["description"] = _annotate(
        raw["meta"].get("description", ""),
        out_id,
        spec,
        len(raw["spatial"]["zones"]),  # apply_spec 后的实际区数（sweep 档=4）
    )

    out_dir = (_DERIVED / out_id).resolve()  # symlink 场景下先 resolve（job 3811 教训）
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "scenario.json"
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

    # 读回重新校验（模拟 API _load_scenario 路径）。
    ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))
    print(
        f"  wrote {path}: zones={len(raw['spatial']['zones'])} "
        f"sources={len(raw['technologies']['sources'])} "
        f"pipes={len(raw['spatial']['network']['pipes'])}"
    )

    if verify_lp:
        _verify_lp(out_id, path, timeout_s)
    return path


def _verify_lp(out_id: str, scenario_path: Path, timeout_s: int) -> dict[str, Any]:
    """投资 LP 求解（/optimize 同路径，求解器经 _patch_solver_factory 注入 IPM）。

    非 optimal（不可行/超时/error）以 SystemExit 失败退出——只打印会让
    CI/脚本消费者误判成功（regenerate_scenarios_s2 review 教训）。
    """
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    _patch_solver_factory(threads=_THREADS)  # 校验前注入 IPM（脚本进程内）
    print(f"  [{out_id}] 投资 LP 求解中（IPM）...", flush=True)
    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id=out_id, scenario_path=scenario_path)
    model = build_investment_model(pipeline.config, pipeline.model_input)
    result = solve(model, solver_timeout_s=timeout_s)
    stat = {
        "status": result.status,
        "objective": result.objective,
        "solver_time_s": round(result.solver_time_s, 2),
        "wall_time_s": round(time.perf_counter() - t0, 2),
    }
    if result.status != "optimal":  # "ok" 是死分支——solver 只产 optimal/infeasible/timeout/error
        raise SystemExit(
            f"ERROR: 投资 LP status={result.status}——{out_id} 投资 LP 不可行/超时（{stat}）"
        )
    print(
        f"  LP ok: status={result.status} objective={result.objective:,.0f} "
        f"solver_time_s={result.solver_time_s} wall_time_s={stat['wall_time_s']}"
    )
    return stat


def _validate_cli_list(
    values: list[int], flag: str, *, min_value: int, label: str
) -> list[int]:
    """CLI 档位序列校验：下限拒绝 + 重复值去重（保序）。

    下限：``--n`` 热源数 >= 1（0 源场景无 LP 意义）；``--l`` 内环数 >= 0
    （loop-0 是合法档位）。
    去重：重复值会生成同一 ``out_id``（如 ``virtual-sweep-5``）互相覆盖——
    静默保序去重，而非报错，符合批量实验脚本的容错预期。
    """
    bad = [v for v in values if v < min_value]
    if bad:
        raise SystemExit(
            f"ERROR: {flag} 值必须 >= {min_value}（{label}）——收到越界值 {bad}"
        )
    seen: set[int] = set()
    deduped: list[int] = []
    for v in values:
        if v not in seen:
            seen.add(v)
            deduped.append(v)
    return deduped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="tier", required=True)

    p_medium = sub.add_parser("medium", help="生成 virtual-medium-001（C1/C3/C6 基准档）")
    p_medium.add_argument("--verify-lp", action="store_true", help="生成后跑投资 LP 冒烟")
    p_medium.add_argument("--timeout", type=int, default=_DEFAULT_TIMEOUT_S)

    p_sweep = sub.add_parser("sweep", help="批量生成 virtual-sweep-{N}（C2 尺度律）")
    p_sweep.add_argument("--n", nargs="+", type=int, required=True, help="热源数序列")
    p_sweep.add_argument("--verify-lp", action="store_true")
    p_sweep.add_argument("--timeout", type=int, default=_DEFAULT_TIMEOUT_S)

    p_loop = sub.add_parser("loop", help="批量生成 virtual-loop-{L}（C7 相变，provisional）")
    p_loop.add_argument("--l", nargs="+", type=int, required=True, help="内环数序列")
    p_loop.add_argument("--verify-lp", action="store_true")
    p_loop.add_argument("--timeout", type=int, default=_DEFAULT_TIMEOUT_S)

    p_tier = sub.add_parser(
        "tier", help="生成三档竞赛场景虚拟档（批次 0：north/smallcity/south）"
    )
    p_tier.add_argument(
        "--ids", nargs="+", default=None, help="档位子集（缺省全部三档）"
    )
    p_tier.add_argument(
        "--scale", choices=["100k"], default=None,
        help="建筑量级（100K），使用独立 100K 基础 compose 产物（virtual-small/medium-100k-001）",
    )
    p_tier.add_argument("--verify-lp", action="store_true")
    p_tier.add_argument("--timeout", type=int, default=_DEFAULT_TIMEOUT_S)

    args = parser.parse_args()

    if args.tier == "medium":
        generate(medium_spec(), _MEDIUM_ID, verify_lp=args.verify_lp, timeout_s=args.timeout)
    elif args.tier == "sweep":
        for spec in sweep_specs(
            _validate_cli_list(args.n, "--n", min_value=1, label="热源数")
        ):
            out_id = f"virtual-sweep-{spec['n_sources']}"
            generate(spec, out_id, verify_lp=args.verify_lp, timeout_s=args.timeout)
    elif args.tier == "tier":
        specs = tier_specs()
        ids = args.ids or list(specs)
        unknown = [i for i in ids if i not in specs]
        if unknown:
            raise SystemExit(f"ERROR: 未知档位 {unknown}——可选 {list(specs)}")
        for out_id in ids:
            generate(specs[out_id], out_id, verify_lp=args.verify_lp,
                     timeout_s=args.timeout, scale=args.scale)
    else:  # loop
        for spec in loop_specs(
            _validate_cli_list(args.l, "--l", min_value=0, label="内环数")
        ):
            out_id = f"virtual-loop-{spec['n_loops']}"
            generate(spec, out_id, verify_lp=args.verify_lp, timeout_s=args.timeout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
