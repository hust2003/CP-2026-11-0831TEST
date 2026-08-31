"""Legacy 生成器——合成既有供热资产（管网/热源/换热站）。

输入 compose 产物（npz + meta.json）与标定参数（CNKI / 自身推导），
输出结构化的既有资产数据；空间/非空间落盘由 Task 6 负责。

规模自洽原则：管段走向、长度由 zone 质心与接网建筑分布决定；
标定参数只约束总量（L1 真实城市）或供热能力（L2 虚拟城市自身推导）。

单 zone 城市按设计不生成一级网（0 容量、直链拓扑，is_looped=False），
由下游 SingleZoneBuilder 接管；C16/C17 接收空一级网结果——可接受，已留痕。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from shapely.geometry import LineString, Point

# =============================================================================
# 数据类
# =============================================================================


@dataclass
class CalibrationInput:
    """标定输入——L1（CNKI）/ L2（虚拟自洽）/ L3（默认）。"""

    source: str = "defaults"          # "cnki" | "virtual" | "defaults"
    heating_area_10k_m2: float | None = None
    primary_km: float | None = None
    secondary_km: float | None = None
    capacity_mw: float | None = None
    chp_mw: float | None = None
    boiler_mw: float | None = None
    assumptions: list[str] = field(default_factory=list)


@dataclass
class LegacyParams:
    """假设参数——从 data/config/legacy/legacy.yaml 加载。"""

    capacity_margin: float = 0.35
    flow_velocity_m_per_s: float = 2.0
    supply_delta_t_c: float = 25.0
    supply_temp_c: float = 95.0
    station_capacity_range_mw: tuple[float, float] = (5.0, 20.0)
    station_replacement_cny_per_mw: float = 200000.0
    secondary_branch_max_buildings: int = 20

    @classmethod
    def from_yaml(cls, path: str = "data/config/legacy/legacy.yaml") -> LegacyParams:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        lo, hi = data["station_capacity_range_mw"]
        return cls(
            capacity_margin=float(data["capacity_margin"]),
            flow_velocity_m_per_s=float(data["flow_velocity_m_per_s"]),
            supply_delta_t_c=float(data["supply_delta_t_c"]),
            supply_temp_c=float(data["supply_temp_c"]),
            station_capacity_range_mw=(float(lo), float(hi)),
            station_replacement_cny_per_mw=float(data["station_replacement_cny_per_mw"]),
            secondary_branch_max_buildings=int(data["secondary_branch_max_buildings"]),
        )


@dataclass
class LegacyGenerated:
    """生成结果（内存态，Task 6 落盘）。"""

    city: str
    pipes: list[dict[str, Any]]                # 一级网段（from/to/length/diameter/capacity）
    secondary_pipes: list[dict[str, Any]]      # 二级网段（zone_id/length_m/diameter_mm）
    substations: list[dict[str, Any]]          # SubstationDef camelCase
    existing_sources: dict[int, dict[str, float]]  # zone → tech → MW
    remaining_capacity: list[float]            # 逐 zone [MW]
    zone_centroid_lon: np.ndarray              # 逐 zone 质心 WGS84 经度（Task 6 管线几何用）
    zone_centroid_lat: np.ndarray              # 逐 zone 质心 WGS84 纬度
    calibration: CalibrationInput
    coverage_check: float | None               # 覆盖率校验（供热面积/非工业面积）
    supply_temp_c: float = 95.0          # 一级网供水温度（假设参数，写入 meta）
    is_looped: bool = True               # 由拓扑推导：K=1 无环；K>=2 成环（K=2 双线平行）
    max_heat_transfer_mw: float = 0.0


# =============================================================================
# 标定参数装配
# =============================================================================


def build_calibration(
    city: str,
    *,
    cnki_db: str = "data/processed/statistical-data-cnki.db",
    heating_area_10k_m2: float | None = None,
) -> CalibrationInput:
    """装配标定输入——CNKI 命中 → L1；否则 L2/L3（容量/长度 None 由生成器推导）。

    Parameters
    ----------
    city : str
        城市名（传给 ``query_heating_indicators``）。
    cnki_db : str
        CNKI 数据库路径，透传给 ``query_heating_indicators``。
    heating_area_10k_m2 : float | None
        城市供热面积 [万 m²]，写入标定输入留痕。
    """
    from composer.demography import query_heating_indicators

    ind = query_heating_indicators(city, db_path=cnki_db)
    if ind["capacity_mw"] is not None:
        return CalibrationInput(
            source="cnki",
            heating_area_10k_m2=heating_area_10k_m2,
            primary_km=ind["primary_km"],
            secondary_km=ind["secondary_km"],
            capacity_mw=ind["capacity_mw"],
            chp_mw=ind["chp_mw"],
            boiler_mw=ind["boiler_mw"],
            assumptions=["CNKI 指标：#36/#37/#18/#21/#33"],
        )
    return CalibrationInput(
        source="virtual",
        heating_area_10k_m2=heating_area_10k_m2,
        assumptions=["无 CNKI 数据——容量/长度按城市自身推导（规模自洽）"],
    )


# =============================================================================
# 生成算法
# =============================================================================


def _zone_centroids_utm(
    centroids: np.ndarray, zone_id: np.ndarray, n_zones: int
) -> tuple[np.ndarray, np.ndarray]:
    """逐 zone 质心（WGS84 均值 → 近似的米制平面，小城市范围足够）。"""
    lon = np.array([centroids[zone_id == z, 0].mean() for z in range(n_zones)])
    lat = np.array([centroids[zone_id == z, 1].mean() for z in range(n_zones)])
    # 简化米制投影：以均值经度为中心等距圆柱（误差 < 0.1% 于 100km 范围）
    x = lon * 111320.0 * np.cos(np.deg2rad(lat.mean()))
    y = lat * 110540.0
    return x, y


def _kruskal_mst(n: int, edges: list[tuple[int, int, float]]) -> list[tuple[int, int]]:
    """Kruskal 最小生成树（并查集）。edges = (a, b, length)。"""
    parent = list(range(n))

    def find(u: int) -> int:
        while parent[u] != u:
            parent[u] = parent[parent[u]]
            u = parent[u]
        return u

    mst: list[tuple[int, int]] = []
    for a, b, _ in sorted(edges, key=lambda e: e[2]):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
            mst.append((a, b))
    return mst


def _build_primary_network(
    x: np.ndarray, y: np.ndarray, n_zones: int
) -> list[tuple[int, int, float]]:
    """一级网：完全图边按长度 Kruskal MST + 凸包补边闭合（环状）。

    拓扑规则（spec §拓扑）：K=1 无一级网；K=2 双线平行连接成环（互为反向
    的两条并行边——单边断供时另一条仍可输送）；K>=3 MST + 凸包补边出环。
    """
    if n_zones == 1:
        return []
    if n_zones == 2:
        d = float(np.hypot(x[0] - x[1], y[0] - y[1]))
        return [(0, 1, d), (1, 0, d)]  # 双线平行成环
    edges = [
        (i, j, float(np.hypot(x[i] - x[j], y[i] - y[j])))
        for i in range(n_zones) for j in range(i + 1, n_zones)
    ]
    mst = _kruskal_mst(n_zones, edges)
    mst_set = {tuple(sorted(e)) for e in mst}
    # 凸包补边：质心凸包相邻对中不在 MST 的最短边加入（成环）
    from scipy.spatial import ConvexHull

    if n_zones >= 3:
        hull = ConvexHull(np.column_stack([x, y]))
        hull_edges = [
            tuple(sorted((int(hull.vertices[i]), int(hull.vertices[i + 1]))))
            for i in range(len(hull.vertices) - 1)
        ]
        for e in sorted(hull_edges, key=lambda e: -np.hypot(x[e[0]] - x[e[1]], y[e[0]] - y[e[1]])):
            if e not in mst_set and len(mst_set) < 2 * n_zones:
                mst_set.add(e)
    return [(a, b, float(np.hypot(x[a] - x[b], y[a] - y[b]))) for a, b in mst_set]


def _pipe_capacity_mw(diameter_mm: float, params: LegacyParams) -> float:
    """管段输送能力 [MW] = c·ρ·ΔT·v·A（ΔT、v 为假设参数）。"""
    c = 4.186e3      # J/(kg·K)
    rho = 970.0      # kg/m³（~90°C 水）
    d = diameter_mm / 1000.0
    area = np.pi * d * d / 4.0
    return float(c * rho * params.supply_delta_t_c * params.flow_velocity_m_per_s * area / 1e6)


def _required_diameter_mm(load_mw: float, params: LegacyParams) -> float:
    """按段负荷选最小标准管径（序列见 defaults.yaml，硬编码默认）。"""
    c = 4.186e3
    rho = 970.0
    d = (
        4.0 * load_mw * 1e6
        / (np.pi * c * rho * params.supply_delta_t_c * params.flow_velocity_m_per_s)
    ) ** 0.5
    sequence = [100, 125, 150, 200, 250, 300, 350, 400, 450, 500, 600, 700, 800, 900, 1000]
    for std in sequence:
        if std / 1000.0 >= d:
            return float(std)
    return 1000.0


def _place_substations(
    heated_centroids: np.ndarray, zone_id: np.ndarray, zone_load_mw: np.ndarray,
    n_zones: int, params: LegacyParams, *, random_state: int = 0,
) -> list[dict[str, Any]]:
    """换热站：每 zone 负荷/单站区间中值 = 站数；负荷加权 KMeans 落位。

    每个换热站记录 ``cluster_idx``——本站簇内建筑在 zone 掩码点数组中的
    偏移列表（供 ``_build_secondary_pipes`` 只链本站建筑，避免跨站重复）。
    """
    from sklearn.cluster import KMeans

    stations: list[dict[str, Any]] = []
    for z in range(n_zones):
        mask = zone_id == z
        pts = heated_centroids[mask]
        load = zone_load_mw[z]
        if len(pts) == 0 or load <= 0:
            continue
        lo, hi = params.station_capacity_range_mw
        n_st = max(1, int(np.ceil(load / ((lo + hi) / 2.0))))
        kmeans = KMeans(n_clusters=min(n_st, len(pts)), n_init=10, random_state=random_state)
        labels = kmeans.fit_predict(pts)
        for c in range(kmeans.n_clusters):
            cluster = pts[labels == c]
            cap = len(cluster) / len(pts) * load
            stations.append({
                "id": f"sub_{z}_{c}",
                "zoneId": z,
                "capacityMW": round(float(cap), 2),
                "isExisting": True,
                "replacementValueCNY": round(float(cap) * params.station_replacement_cny_per_mw, 0),
                "centroid_lon": float(cluster[:, 0].mean()),
                "centroid_lat": float(cluster[:, 1].mean()),
                "cluster_idx": np.where(labels == c)[0].tolist(),
            })
    return stations


def _build_secondary_pipes(
    heated_centroids: np.ndarray, zone_id: np.ndarray, stations: list[dict[str, Any]],
    params: LegacyParams,
) -> list[dict[str, Any]]:
    """二级网：换热站为根的枝状——只链本站簇内建筑（cluster_idx），每枝 ≤ 上限建筑数。"""
    pipes: list[dict[str, Any]] = []
    max_n = params.secondary_branch_max_buildings
    for st in stations:
        z = st["zoneId"]
        mask = zone_id == z
        pts = heated_centroids[mask]
        idxs = st["cluster_idx"]          # 本站簇内建筑在 pts 中的偏移
        if len(idxs) == 0:
            continue
        pts_c = pts[np.asarray(idxs, dtype=int)]
        dx = pts_c[:, 0] - st["centroid_lon"]
        dy = pts_c[:, 1] - st["centroid_lat"]
        order = np.argsort(np.arctan2(dy, dx))
        chain: list[int] = []
        for k in order:
            if len(chain) >= max_n:
                chain = []          # 链满即断，开新枝
            if chain:
                prev = chain[-1]
                length = float(np.hypot(pts_c[k, 0] - pts_c[prev, 0],
                                        pts_c[k, 1] - pts_c[prev, 1]))
                pipes.append({
                    "zone_id": z,
                    "length_m": round(length, 1),
                    "diameter_mm": 100.0,  # 二级网最小管径（简化）
                })
            chain.append(int(k))
    return pipes


def _compute_zone_load(
    heated_centroids: np.ndarray, zone_id: np.ndarray, floor_area: np.ndarray,
    heat_index: float, n_zones: int,
) -> np.ndarray:
    """逐 zone 现状负荷 [MW] = Σ(已接网 floor_area) × 热指标。"""
    load = np.zeros(n_zones, dtype=float)
    for z in range(n_zones):
        mask = zone_id == z
        if mask.any():
            load[z] = float(floor_area[mask].sum()) * heat_index / 1e6
    return load


def generate_legacy(
    city: str,
    arrays: dict[str, np.ndarray],
    meta: dict[str, Any],
    *,
    seed: int,
    params: LegacyParams,
    calibration: CalibrationInput,
    heat_index: float = 55.0,
    default_coverage: float | None = None,
) -> LegacyGenerated:
    """核心生成：接网集 → 负荷 → 一级网 → 换热站 → 二级网 → 热源 → 剩余容量。

    Parameters
    ----------
    default_coverage : float | None, optional
        L3 兜底默认覆盖率（defaults.yaml）——无供热面积信息时按此比例
        重采样 is_heated mask（spec §L3：默认覆盖率 × 总建筑面积推算）。
        None = 不做兜底（保持 building_factory 的 is_heated 原样）。
    """
    centroids = arrays["centroids"]
    floor_area = arrays["floor_area"]
    is_heated = arrays["is_heated"]
    zone_id = arrays["zone_id"]
    n_zones = int(meta.get("n_zones", int(zone_id.max()) + 1))

    # 假设参数留痕（spec 原则 3——答辩可追溯）+ 覆盖率校验（供热面积 / 全量
    # 建筑面积，对 building_factory 非工业面积口径的近似；供热面积 10k m² ×
    # 1e4 → m²）。统一以 replace() 产出新的 CalibrationInput 追加假设字符串
    # （不改写调用方对象，重复调用不累积）。
    lo, hi = params.station_capacity_range_mw
    extra_assumptions = [
        f"容量裕度 {params.capacity_margin:.2f}",
        f"热指标 {heat_index:.0f} W/m²",
        f"供回水温差 {params.supply_delta_t_c:.0f} °C",
        f"设计流速 {params.flow_velocity_m_per_s:.1f} m/s",
        f"换热站单站容量区间 {lo:.0f}-{hi:.0f} MW",
    ]
    heating_area_10k = (meta.get("demographics") or {}).get("heating_area_10k_m2")
    total_floor_m2 = float(floor_area.sum())
    if heating_area_10k is not None and total_floor_m2 > 0:
        coverage_check = min(1.0, heating_area_10k * 1e4 / total_floor_m2)
        extra_assumptions.append(
            f"覆盖率校验：供热面积/总建筑面积 = {coverage_check * 100.0:.1f}%（近似口径）"
        )
    elif default_coverage is not None and 0.0 < default_coverage < 1.0:
        # L3 兜底（spec §L3）：供热面积缺失 → 按默认覆盖率重采样接网 mask。
        # building_factory 的 is_heated 默认 0.80 是需求侧口径；L3 用生成器
        # 参数覆盖为 0.6。种子确定性：同 seed 同重采样（rng.choice 不替换）。
        n_heated = int(round(default_coverage * len(is_heated)))
        rng = np.random.default_rng(seed)
        mask = np.zeros(len(is_heated), dtype=bool)
        mask[rng.choice(len(is_heated), size=n_heated, replace=False)] = True
        is_heated = mask
        coverage_check = default_coverage
        extra_assumptions.append(
            f"L3 兜底：无供热面积 → 默认覆盖率 {default_coverage * 100.0:.0f}%"
            f"（种子 {seed} 重采样）"
        )
    else:
        coverage_check = None

    heated_mask = is_heated
    hc = centroids[heated_mask]
    hz = zone_id[heated_mask]
    hfa = floor_area[heated_mask]

    calibration = replace(
        calibration, assumptions=[*calibration.assumptions, *extra_assumptions]
    )

    # 现状负荷
    zone_load = _compute_zone_load(hc, hz, hfa, heat_index, n_zones)

    # 一级网（环状）
    x, y = _zone_centroids_utm(centroids, zone_id, n_zones)
    primary = _build_primary_network(x, y, n_zones)
    pipes: list[dict[str, Any]] = []
    for a, b, length in primary:
        load_mw = float(zone_load[a] + zone_load[b]) / 2.0
        d = _required_diameter_mm(load_mw, params)
        pipes.append({
            "from": a, "to": b, "length_m": round(length, 1),
            "diameter_mm": d, "max_capacity_mw": round(_pipe_capacity_mw(d, params), 1),
        })

    # 换热站 + 二级网（seed 决定 KMeans 落位——同城同种子可复现）
    stations = _place_substations(hc, hz, zone_load, n_zones, params, random_state=seed)
    secondary = _build_secondary_pipes(hc, hz, stations, params)

    # L1 长度校准留痕（软校准，spec §3.2/§3.3）——CNKI #36/#37 为全市域口径、
    # composer 仅覆盖 GBA 主城区，差异 >30% 属预期：写 assumption 留痕，不做
    # 强制缩放（缩放会扭曲空间结构）。L2/L3 无标定总量，跳过。
    if calibration.source == "cnki":
        gen_primary_km = sum(p["length_m"] for p in pipes) / 1000.0
        gen_secondary_km = sum(s["length_m"] for s in secondary) / 1000.0
        length_notes: list[str] = []
        if calibration.primary_km:
            diff = (gen_primary_km - calibration.primary_km) / calibration.primary_km
            if abs(diff) > 0.3:
                length_notes.append(
                    f"一级网长度 vs CNKI #36：生成 {gen_primary_km:.0f} km / "
                    f"标定 {calibration.primary_km:.0f} km（差异 {diff:+.0%}，口径差异留痕）"
                )
        if calibration.secondary_km:
            diff = (gen_secondary_km - calibration.secondary_km) / calibration.secondary_km
            if abs(diff) > 0.3:
                length_notes.append(
                    f"二级网长度 vs CNKI #37：生成 {gen_secondary_km:.0f} km / "
                    f"标定 {calibration.secondary_km:.0f} km（差异 {diff:+.0%}，口径差异留痕）"
                )
        if length_notes:
            calibration = replace(
                calibration, assumptions=[*calibration.assumptions, *length_notes]
            )

    # 既有热源（总量按构成比例拆分 → 按 zone 负荷比例分配）
    mix = {"chp": 0.55, "gas_boiler": 0.25, "coal_boiler": 0.20}
    tech_map = {"chp": "coal_chp", "gas_boiler": "gas_boiler", "coal_boiler": "coal_boiler"}
    if calibration.capacity_mw is not None:
        total = calibration.capacity_mw
    else:
        total = float(zone_load.sum()) * (1.0 + params.capacity_margin)
    existing_sources: dict[int, dict[str, float]] = {}
    load_total = float(zone_load.sum())
    for z in range(n_zones):
        share = zone_load[z] / load_total if load_total > 0 else 1.0 / n_zones
        existing_sources[z] = {
            tech_map[k]: round(total * share * v, 1) for k, v in mix.items()
        }

    # 剩余容量（C17）：既有管网按现状负荷 (1+裕度) 设计，剩余 = 裕度 × 现状负荷
    # （spec §7 公式，与管径能力解耦——真实城市 zone 负荷 GW 级，DN1000 物理
    #  上限 ~160 MW，段能力口径无法覆盖 zone 级负荷；裕度隐含在设计容量里）
    remaining = [
        round(max(0.0, zone_load[z] * params.capacity_margin), 1)
        for z in range(n_zones)
    ]

    # 逐 zone 质心 WGS84（Task 6 管线几何用）
    zone_centroid_lon = np.array([centroids[zone_id == z, 0].mean() for z in range(n_zones)])
    zone_centroid_lat = np.array([centroids[zone_id == z, 1].mean() for z in range(n_zones)])

    return LegacyGenerated(
        city=city,
        pipes=pipes,
        secondary_pipes=secondary,
        substations=stations,
        existing_sources=existing_sources,
        remaining_capacity=remaining,
        zone_centroid_lon=zone_centroid_lon,
        zone_centroid_lat=zone_centroid_lat,
        calibration=calibration,
        coverage_check=coverage_check,
        supply_temp_c=params.supply_temp_c,
        is_looped=n_zones >= 2,  # 拓扑推导：K=1 无环；K>=2 成环（K=2 双线平行）
        max_heat_transfer_mw=sum(p["max_capacity_mw"] for p in pipes),
    )


# =============================================================================
# 输出写入
# =============================================================================


def _pipe_geometry(p: dict[str, Any], out: LegacyGenerated) -> LineString:
    """一级网段几何：from/to zone 质心连线（WGS84）。"""
    return LineString([
        (out.zone_centroid_lon[p["from"]], out.zone_centroid_lat[p["from"]]),
        (out.zone_centroid_lon[p["to"]], out.zone_centroid_lat[p["to"]]),
    ])


def write_legacy_meta(out_dir: str | Path, out: LegacyGenerated) -> Path:
    """写 legacy_meta.json（生成器自有 schema，zone id 整数，substations camelCase）。

    Parameters
    ----------
    out_dir : str | Path
        输出根目录（如 ``data/composed/city``），文件写入 ``{out_dir}/{city}/``。
    out : LegacyGenerated
        :func:`generate_legacy` 的生成结果。

    Returns
    -------
    Path
        ``{city}_legacy_meta.json`` 路径。
    """
    from datetime import UTC, datetime

    city_dir = Path(out_dir) / out.city
    city_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "city": out.city,
        "generator_version": "0.1.0",
        "composed_at": datetime.now(tz=UTC).isoformat(),
        "coverage_pct": round(out.coverage_check * 100.0, 1)
        if out.coverage_check is not None else None,
        "network": {
            "pipes": out.pipes,
            "max_heat_transfer_mw": round(out.max_heat_transfer_mw, 1),
            "supply_temp_c": out.supply_temp_c,
            "is_looped": out.is_looped,
            "pipe_unit_cost_CNY_per_MW_m": None,
            "per_zone_remaining_capacity_mw": out.remaining_capacity,
        },
        "existing_sources": {str(k): v for k, v in out.existing_sources.items()},
        # cluster_idx 是二级网构建的内部机制（站簇内建筑偏移），不属于 SubstationDef
        # 契约——落盘前剥离，避免泄漏内部实现细节
        "substations": [
            {k: v for k, v in s.items() if k != "cluster_idx"} for s in out.substations
        ],
        "calibration": {
            "source": out.calibration.source,
            "indicators": {
                k: getattr(out.calibration, k)
                for k in ("primary_km", "secondary_km", "capacity_mw", "chp_mw", "boiler_mw")
            },
            "assumptions": out.calibration.assumptions,
        },
    }
    path = city_dir / f"{out.city}_legacy_meta.json"
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_legacy_gpkg(out_dir: str | Path, out: LegacyGenerated) -> Path:
    """写 legacy_network.gpkg——4 个图层（前端可视化 + tile 多源合并用）。

    Parameters
    ----------
    out_dir : str | Path
        输出根目录（如 ``data/composed/city``），文件写入 ``{out_dir}/{city}/``。
    out : LegacyGenerated
        :func:`generate_legacy` 的生成结果。

    Returns
    -------
    Path
        ``{city}_legacy_network.gpkg`` 路径。
    """
    import geopandas as gpd

    city_dir = Path(out_dir) / out.city
    city_dir.mkdir(parents=True, exist_ok=True)
    path = city_dir / f"{out.city}_legacy_network.gpkg"
    # 与 gpkg_writer 一致：先删旧文件，防 SQLite 空闲页膨胀
    if path.exists():
        path.unlink()

    # 各图层统一用「列字典 + geometry= 列表」构造——空输入（如单 zone 空一级网）
    # 仍产出带几何列的合法空 GeoDataFrame，写盘不出错（records 风格在空输入下
    # 无列无几何，赋 CRS 直接抛 ValueError）。
    # 一级网：from/to zone 质心连线（WGS84）
    prim = gpd.GeoDataFrame(
        {
            "from_zone": [p["from"] for p in out.pipes],
            "to_zone": [p["to"] for p in out.pipes],
            "length_m": [p["length_m"] for p in out.pipes],
            "diameter_mm": [p["diameter_mm"] for p in out.pipes],
            "capacity_mw": [p["max_capacity_mw"] for p in out.pipes],
        },
        geometry=[_pipe_geometry(p, out) for p in out.pipes],
        crs="EPSG:4326",
    )
    prim.to_file(path, layer="existing_primary_pipes", driver="GPKG")

    # 二级网为站→建筑链段：LegacyGenerated 未携带建筑坐标，用原点零长线段占位
    # （已知简化——只落属性。实测 2026-08-01：tippecanoe 会丢弃零长线，
    # 该图层不进入 pmtiles；前端按 spec 仅渲染一级网/热源/换热站 3 层。
    # 若需二级网可视化，先在生成器产出真实站→建筑几何，再重跑 legacy + tile）
    sec = gpd.GeoDataFrame(
        {
            "zone_id": [s["zone_id"] for s in out.secondary_pipes],
            "length_m": [s["length_m"] for s in out.secondary_pipes],
            "diameter_mm": [s["diameter_mm"] for s in out.secondary_pipes],
        },
        geometry=[LineString([(0.0, 0.0), (0.0, 0.0)])] * len(out.secondary_pipes),
        crs="EPSG:4326",
    )
    sec.to_file(path, layer="existing_secondary_pipes", driver="GPKG")

    # 既有热源：逐 zone 质心落点（zone → tech → MW 平铺，同 zone 多 tech 同点）
    src_rows = [
        (z, t, cap)
        for z, techs in out.existing_sources.items()
        for t, cap in techs.items()
    ]
    srcs = gpd.GeoDataFrame(
        {
            "zone_id": [r[0] for r in src_rows],
            "technology": [r[1] for r in src_rows],
            "capacity_mw": [r[2] for r in src_rows],
        },
        geometry=[
            Point(out.zone_centroid_lon[z], out.zone_centroid_lat[z])
            for z, _, _ in src_rows
        ],
        crs="EPSG:4326",
    )
    srcs.to_file(path, layer="existing_sources", driver="GPKG")

    # 换热站：站质心落点（SubstationDef camelCase → snake_case 字段）
    st = gpd.GeoDataFrame(
        {
            "zone_id": [s["zoneId"] for s in out.substations],
            "capacity_mw": [s["capacityMW"] for s in out.substations],
        },
        geometry=[Point(s["centroid_lon"], s["centroid_lat"]) for s in out.substations],
        crs="EPSG:4326",
    )
    st.to_file(path, layer="substations", driver="GPKG")
    return path


def write_legacy_meta_summary(base_dir: str | Path, city: str) -> Path | None:
    """把 legacy 摘要写入 ``{base_dir}/{city}/{city}_meta.json`` 的 ``legacy_network`` 字段。

    摘要取 ``{city}_legacy_meta.json`` 顶层缩减视图——供前端判断 legacy
    资产存在性并驱动图层开关显隐（spec §3.1）。meta.json 或 legacy_meta.json
    缺失时返回 None（不动 meta）。

    Parameters
    ----------
    base_dir : str | Path
        Compose 输出 base 目录（含 ``{city}/`` 子目录——与 write_legacy_meta/
        write_legacy_gpkg 同约定）。
    city : str
        城市名。

    Returns
    -------
    Path | None
        更新后的 meta.json 路径；文件缺失时 None。
    """
    base = Path(base_dir)
    meta_path = base / city / f"{city}_meta.json"
    legacy_path = base / city / f"{city}_legacy_meta.json"
    if not (meta_path.exists() and legacy_path.exists()):
        return None
    with open(legacy_path, encoding="utf-8") as f:
        legacy = json.load(f)
    pipes = (legacy.get("network") or {}).get("pipes") or []
    sources = legacy.get("existing_sources") or {}
    summary = {
        "primary_pipes_km": round(
            sum(p.get("length_m", 0.0) for p in pipes) / 1000.0, 1
        ),
        "n_sources": sum(len(v) for v in sources.values()),
        "n_substations": len(legacy.get("substations") or []),
        "coverage_pct": legacy.get("coverage_pct"),
    }
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    meta["legacy_network"] = summary
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return meta_path


def legacy_outputs_exist(city_dir: str | Path, city: str) -> bool:
    """Return True if *city* has complete legacy outputs in *city_dir*.

    完整性 = ``{city}_legacy_meta.json`` 与 ``{city}_legacy_network.gpkg``
    同时存在且非空——镜像 :func:`composer.pipeline.is_city_composed` 的口径：
    写 meta 与写 gpkg 之间崩溃会留下 meta 在而 gpkg 缺的半成品，只查 meta
    会让后续无 ``--force`` 运行静默跳过损坏输出。
    """
    d = Path(city_dir)
    meta = d / f"{city}_legacy_meta.json"
    gpkg = d / f"{city}_legacy_network.gpkg"
    if not (meta.exists() and gpkg.exists()):
        return False
    # 要求非空文件（零字节 = 失败/中断的运行残留）
    return meta.stat().st_size > 0 and gpkg.stat().st_size > 0


# =============================================================================
# 输入装配
# =============================================================================


def load_compose_arrays(city_dir: str | Path, city: str) -> dict[str, np.ndarray]:
    """读取 compose 城市目录下的 .npz（centroids/floor_area/is_heated/zone_id）。

    Parameters
    ----------
    city_dir : str | Path
        Compose 输出目录（如 ``data/composed/city/{city}``）。
    city : str
        城市名——决定精确文件名 ``{city}.npz``（不用通配 glob，避免误读
        残留的其他 npz）。

    Raises
    ------
    FileNotFoundError
        目录下无 ``{city}.npz``。
    """
    npz_path = Path(city_dir) / f"{city}.npz"
    if not npz_path.exists():
        raise FileNotFoundError(f"No .npz found in {city_dir}")
    with np.load(npz_path) as data:
        return {k: data[k].copy() for k in ("centroids", "floor_area", "is_heated", "zone_id")}


def load_legacy_defaults(
    path: str = "data/config/legacy/defaults.yaml",
) -> dict[str, Any]:
    """加载形态参数字典（defaults.yaml）——heat_index/source_mix/管径序列/默认覆盖率。

    注：``source_mix`` 目前仅随字典返回（YAML 自带），generate_legacy 仍硬编码
    构成比例——留待后续接线消费。
    """
    data: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    data["heat_index_w_per_m2"] = {
        str(k): float(v) for k, v in data["heat_index_w_per_m2"].items()
    }
    return data


def resolve_heat_index(defaults: dict[str, Any], climate_zone: str) -> float:
    """按气候区号查设计热指标 [W/m²]——GB 50176 子区号归一化到主区再查表。

    compose meta 的 ``climate_zone`` 是原始 GB 50176 子区串（如 ``"1A"``/
    ``"2B"``），而 defaults.yaml 的 ``heat_index_w_per_m2`` 只按主区号（1–5）
    索引——取首字符归一化，避免子区号直接查表静默回退默认值（对 1/3/4 区
    误差最高 ~38%）。未知区号回退 55.0。

    Parameters
    ----------
    defaults : dict[str, Any]
        :func:`load_legacy_defaults` 的返回值（含 ``heat_index_w_per_m2``，
        key 为 str 主区号）。
    climate_zone : str
        气候区号（如 ``"2"`` 或 ``"2B"``）；空串按主区 2 处理。

    Returns
    -------
    float
        设计热指标 [W/m²]。
    """
    zone = climate_zone[0] if climate_zone else "2"
    return float(defaults["heat_index_w_per_m2"].get(zone, 55.0))
