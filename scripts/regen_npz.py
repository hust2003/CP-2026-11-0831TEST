"""npz 增量重生成——gpkg → .npz（含逐栋热工数组），分钟级。

背景：npz 新数组落盘后，既有 compose 产物的 .npz 缺新键；全量
``compose --force`` 1.5h/城（OPTICS 瓶颈），本脚本仅重写 npz 与
_columns.json，不动 gpkg/meta。

用法::

    PYTHONPATH=. uv run python scripts/regen_npz.py 西安
    PYTHONPATH=. uv run python scripts/regen_npz.py --all
"""

import argparse
import sys
import warnings
from pathlib import Path

import geopandas as gpd
import numpy as np

from composer.connector import connect_buildings_to_roads
from composer.gba_reader import _geodesic_area_m2
from composer.pipeline import _write_matrices


def _recompute_derived_columns(buildings: gpd.GeoDataFrame) -> None:
    """从 WGS84 geometry 重算 gpkg 未落盘的派生列。

    gpkg buildings 层 39 列白名单不含 centroid_lon/centroid_lat/
    footprint_area_m2——此处按 gba_reader/osm_reader 同式重算
    （``geometry.centroid`` + :func:`_geodesic_area_m2`），与 compose
    时刻位级一致（西安 543k 栋实证 maxdiff = float32 存储量化级）。
    """
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="Geometry is in a geographic CRS",
            category=UserWarning,
        )
        centroids = buildings.geometry.centroid
    buildings["centroid_lon"] = centroids.x
    buildings["centroid_lat"] = centroids.y
    buildings["footprint_area_m2"] = buildings.geometry.apply(_geodesic_area_m2)


def _carry_connector_arrays(buildings: gpd.GeoDataFrame, npz_path: Path) -> None:
    """旧 npz 连接器数组透传——gpkg buildings 层不含 demand_node 映射，
    regen 增量重写不得丢列（缺失时下游 forge 优雅降级为 None）。"""
    if not npz_path.exists():
        return
    with np.load(npz_path, allow_pickle=False) as old:
        for col, key in (
            ("demand_node_id", "demand_node_id"),
            ("road_segment_id", "road_segment_id"),
            ("fraction_along", "fraction_along"),
        ):
            if key in old and col not in buildings.columns:
                arr = old[key]
                if arr.shape[0] == len(buildings):
                    buildings[col] = arr


def _recover_connector_arrays(
    buildings: gpd.GeoDataFrame, gpkg_path: Path
) -> bool:
    """gpkg 未落盘的连接器三列——确定性重跑 connector 恢复（成功才写回）。

    以 gpkg 内 demand_nodes 层为锚：重跑结果与存储层逐字段一致才
    采用 writeback，否则不写——下游按可选列优雅降级。西安实证：75467
    节点 node_id/zone_id/road_segment_id/fraction_along 四列逐字段一致
    （connector 无 RNG，输入相同输出位级相同）。

    ``connect_buildings_to_roads`` 原地写回 buildings——本函数先 copy
    再跑，校验失败不污染调用方主 df；校验通过才把三列显式写回。
    """
    try:
        roads = gpd.read_file(gpkg_path, layer="road_network")
        stored = gpd.read_file(gpkg_path, layer="demand_nodes")
    except Exception as exc:
        print(f"[regen-npz] connector 恢复失败: 读取 gpkg 连接器层异常 {exc!r}——"
              f"npz 将不含连接器列（可选列，下游优雅降级）")
        return False
    if len(stored) == 0:
        print("[regen-npz] connector 恢复失败: demand_nodes 层为空——"
              "npz 将不含连接器列（可选列，下游优雅降级）")
        return False
    try:
        work = buildings.copy()
        nodes, _ = connect_buildings_to_roads(work, roads)
    except Exception as exc:
        print(f"[regen-npz] connector 恢复失败: 重跑异常 {exc!r}——"
              f"npz 将不含连接器列（可选列，下游优雅降级）")
        return False
    if len(nodes) != len(stored):
        print(f"[regen-npz] connector 恢复失败: 节点数 {len(nodes)} != 存储 "
              f"{len(stored)}——npz 将不含连接器列（可选列，下游优雅降级）")
        return False
    sc = stored.sort_values("node_id")
    nc = nodes.sort_values("node_id")
    for col in ("node_id", "zone_id", "road_segment_id"):
        if not (sc[col].to_numpy() == nc[col].to_numpy()).all():
            print(f"[regen-npz] connector 恢复失败: {col} 与存储层不一致——"
                  f"npz 将不含连接器列（可选列，下游优雅降级）")
            return False
    frac_d = np.abs(
        sc["fraction_along"].to_numpy(dtype=float)
        - nc["fraction_along"].to_numpy(dtype=float)
    )
    if not (frac_d < 1e-6).all():
        print("[regen-npz] connector 恢复失败: fraction_along 超差——"
              "npz 将不含连接器列（可选列，下游优雅降级）")
        return False
    # 校验通过：把三列显式写回主 df（connector 已在 work 副本上落列）
    for col in ("demand_node_id", "road_segment_id", "fraction_along"):
        if col not in work.columns:
            print(f"[regen-npz] connector 恢复失败: 重跑结果缺 {col} 列——"
                  f"npz 将不含连接器列（可选列，下游优雅降级）")
            return False
        buildings[col] = work[col]
    return True


CONNECTOR_COLS = ("demand_node_id", "road_segment_id", "fraction_along")


def regen(city: str, out_dir: str) -> None:
    gpkg_path = Path(out_dir) / city / f"{city}.gpkg"
    if not gpkg_path.exists():
        raise FileNotFoundError(f"gpkg 不存在: {gpkg_path}")
    buildings = gpd.read_file(gpkg_path, layer="buildings")
    _recompute_derived_columns(buildings)
    _carry_connector_arrays(buildings, gpkg_path.with_suffix(".npz"))
    if set(CONNECTOR_COLS) <= set(buildings.columns):
        status = "carry"
    elif _recover_connector_arrays(buildings, gpkg_path):
        status = "recovered"
    else:
        status = "dropped"
    _write_matrices(out_dir, city, buildings)
    print(f"[regen-npz] {city}: {len(buildings)} buildings -> npz rewritten")
    print(f"[regen-npz] {city}: 连接器三列状态 = {status}"
          f"（carry=旧 npz 透传 / recovered=gpkg 确定性重跑 / dropped=缺失）")


def main() -> int:
    parser = argparse.ArgumentParser(description="重写城市 npz（gpkg → npz）")
    parser.add_argument("city", nargs="?", help="城市名（中文）")
    parser.add_argument("--all", action="store_true", help="全部已 compose 城市")
    parser.add_argument("--out-dir", default="data/composed/city", help="composer 输出根目录")
    args = parser.parse_args()

    if args.all:
        for p in sorted(Path(args.out_dir).iterdir()):
            if p.is_dir() and (p / f"{p.name}.gpkg").exists():
                regen(p.name, args.out_dir)
    elif args.city:
        regen(args.city, args.out_dir)
    else:
        parser.error("需要 city 参数或 --all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
