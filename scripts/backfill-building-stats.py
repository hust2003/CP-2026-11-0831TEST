#!/usr/bin/env python3
"""重算 composed 城市 meta.json 的 building_stats（供热口径 2026-08-16 P1-1）。

背景：``composer.pipeline._compute_building_stats`` 在 2026-08-16 新增
**采暖集聚合**（``*_heated`` 键：is_heated 面积加权 ACH/SHGC/几何/内热）
并将几何聚合改为多层高度还原（``height_m ≤ 3.0 且 n_floors > 1 → 总高
= 3.0 × n_floors``，与 ``contracts.sim_spec.building_total_height_m`` 同
规则）。既有 composed 城市（虚拟城 / 武汉等）的 meta.json 是旧公式产物
——本脚本用 composer 自己的 ``_compute_building_stats`` 在既有 gpkg 上
重算该块并原位更新（数据流仍走 composer 函数，无手写公式复制；重
compose 全流程成本高且虚拟城/武汉原始输入不可重放）。

用法::

    uv run python scripts/backfill-building-stats.py --city virtual-medium-001
    uv run python scripts/backfill-building-stats.py --city 武汉
    uv run python scripts/backfill-building-stats.py --all-composed  # 全部既有城市

幂等：重算后写入与既有块同构（仅几何/新增键变化），可重复运行。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pyogrio  # noqa: E402

from composer.pipeline import _compute_building_stats  # noqa: E402

_ROOT = Path(__file__).resolve().parents[1]


def _city_dirs() -> list[tuple[str, Path]]:
    """全部既有 composed 城市目录（data/composed/city/* 与 data/composed/virtual/*）。"""
    out: list[tuple[str, Path]] = []
    for root in (_ROOT / "data" / "composed" / "city", _ROOT / "data" / "composed" / "virtual"):
        if not root.is_dir():
            continue
        for d in sorted(root.iterdir()):
            if d.is_dir() and d.name != "cmab":
                out.append((d.name, d))
    return out


def backfill(city: str, city_dir: Path) -> None:
    gpkg = city_dir / f"{city}.gpkg"
    meta_path = city_dir / f"{city}_meta.json"
    if not gpkg.is_file() or not meta_path.is_file():
        print(f"  skip {city}: gpkg/meta 缺失（{gpkg}）")
        return
    df = pyogrio.read_dataframe(str(gpkg), layer="buildings")
    # 旧列契约（building_type_idx/era_idx，无字符串列）→ 还原字符串列
    # （idx 编码与 composer/building_factory 同表——虚拟城早期产出无
    # ACH/SHGC 列，聚合自然为空 dict，下游回退 archetype）
    from composer.building_factory import _BUILDING_TYPE_TO_IDX, _ERA_TO_IDX  # noqa: E402
    if "building_type" not in df.columns and "building_type_idx" in df.columns:
        _idx2type = {v: k for k, v in _BUILDING_TYPE_TO_IDX.items()}
        df["building_type"] = df["building_type_idx"].map(_idx2type)
    if "era" not in df.columns and "era_idx" in df.columns:
        _idx2era = {v: k for k, v in _ERA_TO_IDX.items()}
        df["era"] = df["era_idx"].map(_idx2era)
    # 旧契约缺列（persons/has_dhw/ACH/SHGC 等）→ 中性默认列（stats 函数
    # 需要列存在；缺值语义 = 无该数据，聚合自然为空/0）
    for col, default in (
        ("persons", 0.0), ("has_dhw", False), ("dhw_unit_L_per_person_day", 0.0),
        ("ACH", float("nan")), ("SHGC", float("nan")),
        ("internal_gains_W_per_m2", float("nan")), ("height_m", 3.0),
        ("cold_storage_capacity_MWh", 0.0), ("cold_storage_power_MW", 0.0),
        ("is_heated", True),
    ):
        if col not in df.columns:
            df[col] = default
    # 数值列安全化（gpkg 读入可能带 object dtype / NaN）
    for col in ("floor_area_m2", "n_floors", "height_m", "ACH", "SHGC",
                "internal_gains_W_per_m2", "zone_id", "is_heated",
                "building_type", "era", "persons", "dhw_unit_L_per_person_day",
                "has_dhw", "cold_storage_capacity_MWh", "cold_storage_power_MW"):
        if col not in df.columns:
            continue
        if col in ("zone_id", "building_type", "era", "is_heated", "has_dhw"):
            continue
        df[col] = df[col].astype(float)
    # 键骨架：与 composer meta_writer 一致（snake_case）
    climate_zone = (
        str(df.get("climate_zone", ["2"]).iloc[0])
        if "climate_zone" in df.columns
        else "2"
    )
    stats = _compute_building_stats(df, climate_zone)
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["building_stats"] = stats
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    z0 = stats.get("ach_floor_area_weighted_heated", {})
    print(f"  OK {city}: building_stats 键 {len(stats)} 个; heated ACH sample: "
          f"{list(z0.items())[:2]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", default=None, help="单城市重算（缺省 --all-composed）")
    parser.add_argument("--all-composed", action="store_true", help="全部既有 composed 城市")
    args = parser.parse_args()
    if args.city:
        dirs = [
            (args.city, _ROOT / "data" / "composed" / "city" / args.city),
            (args.city, _ROOT / "data" / "composed" / "virtual" / args.city),
        ]
        dirs = [(c, d) for c, d in dirs if d.is_dir()]
    elif args.all_composed:
        dirs = _city_dirs()
    else:
        parser.error("需 --city 或 --all-composed")
    for city, d in dirs:
        backfill(city, d)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
