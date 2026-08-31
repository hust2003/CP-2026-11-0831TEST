"""Backfill rich building attributes into composed city gpkg buildings layers.

2026-08-02: `_BUILDING_COLUMNS_FRONTEND` in composer/gpkg_writer.py was
extended with ``era_idx`` / ``n_floors`` / ``U_wall_W_per_m2K`` /
``floor_area_m2`` / ``is_heated``.  Cities composed *before* that change were
written with the old 7-column whitelist (西安 / 济南) or with the
pre-whitelist full column set (成都 / 酒泉 / 沈阳 / 乌海 / 武汉, which carry
the string columns ``building_type`` / ``era`` but lack the ``*_idx`` columns
the frontend consumes).  This script normalises every composed city's
``buildings`` layer to the current frontend contract.

Per-city strategy:

- **Idx-contract cities with a ``{city}.npz``** (西安 / 济南): ``era_idx``,
  ``floor_area_m2``, ``is_heated`` come straight from the npz — its rows are
  the same in-memory buildings DataFrame that was written to the gpkg, and
  alignment is *verified* element-wise via ``zone_id`` before anything is
  written.  ``n_floors`` is recomputed deterministically from ``height_m``
  (``max(1, round(h / 3))`` clipped to [1, 50] — the same formula
  gba_reader.py uses).  ``U_wall_W_per_m2K`` uses the deterministic GB 50736
  base value: the original per-building ±10 % noise lives in the compose RNG
  stream and is unrecoverable without replaying the whole pipeline, and the
  base value is within ±10 % of every original value.
- **String-contract cities** (成都 / 酒泉 / 沈阳 / 乌海 / 武汉): ``building_type_idx``
  / ``era_idx`` are derived from the existing ``building_type`` / ``era``
  string columns; the original ``n_floors`` / ``U_wall_W_per_m2K`` /
  ``floor_area_m2`` / ``is_heated`` values are kept verbatim.
- **Virtual cities** (no rich data): skipped with a notice.

Layers other than ``buildings`` are copied through untouched; the file is
replaced atomically (write to a ``.tmp`` sibling, then ``os.replace``).

Usage::

    uv run python scripts/backfill-city-building-attrs.py             # all cities
    uv run python scripts/backfill-city-building-attrs.py --city 西安  # one city

Idempotent: cities whose buildings layer already carries ``era_idx`` are
skipped.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# 允许 `python scripts/x.py` 直接运行（repo 根入 sys.path 以 import composer）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import geopandas as gpd
import numpy as np
import pandas as pd

from composer.building_factory import _resolve_gb50736_zone  # noqa: PLC2701 (composer 内部复用)
from composer.constants import ERA_BINS, GB50736_TABLE
from composer.gpkg_writer import _BUILDING_COLUMNS_FRONTEND

# ---------------------------------------------------------------------------
# Contracts
# ---------------------------------------------------------------------------

#: composer/building_factory.py:40 `_BUILDING_TYPE_TO_IDX` 的同构映射（脚本自包含）。
BUILDING_TYPE_TO_IDX: dict[str, int] = {
    "residential": 0,
    "commercial": 1,
    "industrial": 2,
    "public": 3,
}

ERA_TO_IDX: dict[str, int] = {era: i for i, era in enumerate(ERA_BINS)}

#: 与 building_factory._lookup_envelope 相同的兜底值。
_FALLBACK_PARAMS = {"U_wall": 0.60, "U_roof": 0.45, "SHGC": 0.50, "ACH": 0.80}

#: gba_reader._FLOOR_HEIGHT_M —— n_floors = max(1, round(height / 3))。
_FLOOR_HEIGHT_M = 3.0


def _gb50736_base_u_wall(
    climate_zone: str,
    era_idx: np.ndarray,
    type_idx: np.ndarray,
) -> np.ndarray:
    """Deterministic GB 50736 base U_wall (the ±10 % noise is not recoverable).

    Mirrors the lookup logic of :func:`composer.building_factory._lookup_envelope`
    with ``noise = 1.0``: era-specific params first, then any-era fallback,
    then the hard fallback.
    """
    gb_zone = _resolve_gb50736_zone(climate_zone)
    table = GB50736_TABLE.get(gb_zone, {})
    out = np.full(len(type_idx), float(_FALLBACK_PARAMS["U_wall"]))
    for type_name, type_i in BUILDING_TYPE_TO_IDX.items():
        for era_name, era_i in ERA_TO_IDX.items():
            mask = (type_idx == type_i) & (era_idx == era_i)
            if not mask.any():
                continue
            params = table.get(era_name, {}).get(type_name)
            if params is None:
                for e in ERA_BINS:
                    if type_name in table.get(e, {}):
                        params = table[e][type_name]
                        break
            if params is None:
                params = _FALLBACK_PARAMS
            out[mask] = float(params.get("U_wall", _FALLBACK_PARAMS["U_wall"]))
    return out


def _n_floors_from_height(height_m: pd.Series) -> pd.Series:
    """Recompute n_floors from height_m (gba_reader formula, clipped to [1, 50]).

    Null heights get 1 floor (gba_reader emits ``<NA>``; the MVT contract
    prefers a concrete value — the npz route's 5 null-height buildings in 西安
    are indistinguishable from 1-floor sheds either way).
    """
    h = pd.to_numeric(height_m, errors="coerce")
    floors = np.clip(np.maximum(1.0, np.round(h.to_numpy() / _FLOOR_HEIGHT_M)), 1, 50)
    # null height → 1 层（见函数 docstring）
    return pd.Series(np.nan_to_num(floors, nan=1.0).astype(np.int64), index=height_m.index)


def _normalize_buildings(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Return *gdf* with exactly the frontend whitelist columns (in order).

    Missing whitelist columns are silently skipped and the geometry column is
    always appended (mirrors :func:`composer.gpkg_writer._safe_select_columns`).
    """
    cols = [c for c in _BUILDING_COLUMNS_FRONTEND if c in gdf.columns]
    if "geometry" not in cols:
        cols.append("geometry")
    return gdf[cols].copy()


# ---------------------------------------------------------------------------
# Per-city transform
# ---------------------------------------------------------------------------


def _backfill_buildings(
    gdf: gpd.GeoDataFrame,
    city_dir: Path,
    city: str,
) -> tuple[gpd.GeoDataFrame, str]:
    """Return (normalized buildings gdf, what was done)."""
    if "era_idx" in gdf.columns:
        return _normalize_buildings(gdf), "already patched (era_idx present)"

    has_strings = "building_type" in gdf.columns and "era" in gdf.columns
    if has_strings:
        # 旧契约：字符串列已含全部富属性——只补 idx 列，原值逐字保留
        gdf = gdf.copy()
        gdf["building_type_idx"] = (
            gdf["building_type"].map(BUILDING_TYPE_TO_IDX).fillna(0).astype(np.int8)
        )
        gdf["era_idx"] = gdf["era"].map(ERA_TO_IDX).fillna(0).astype(np.int8)
        return _normalize_buildings(gdf), "string contract → derived idx columns"

    # idx 契约 + npz：行序对齐验证后从 npz 补列
    npz_path = city_dir / f"{city}.npz"
    if not npz_path.exists():
        return gdf, f"SKIP: no {city}.npz and no string columns — cannot backfill"

    data = np.load(npz_path)
    n = len(gdf)
    if n != data["zone_id"].shape[0]:
        raise SystemExit(
            f"{city}: npz rows ({data['zone_id'].shape[0]}) != gpkg rows ({n})"
        )
    if not np.array_equal(data["zone_id"], gdf["zone_id"].to_numpy()):
        raise SystemExit(f"{city}: npz/gpkg row alignment FAILED (zone_id mismatch)")

    gdf = gdf.copy()
    gdf["era_idx"] = data["archetype_idx"][:, 1].astype(np.int8)
    # 虚拟城市无高度列——n_floors 无从推导，退化为 1
    if "height_m" in gdf.columns:
        gdf["n_floors"] = _n_floors_from_height(gdf["height_m"])
    else:
        gdf["n_floors"] = 1
    gdf["U_wall_W_per_m2K"] = np.nan
    gdf["floor_area_m2"] = data["floor_area"].astype(np.float32)
    gdf["is_heated"] = data["is_heated"]
    return _normalize_buildings(gdf), "npz contract → row-aligned backfill"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def _composed_city_dirs() -> list[tuple[str, Path]]:
    base = Path("data/composed")
    dirs: list[tuple[str, Path]] = []
    for root in (base / "city", base / "virtual"):
        if not root.exists():
            continue
        for city_dir in sorted(root.iterdir()):
            if not city_dir.is_dir():
                continue
            city = city_dir.name
            gpkg = city_dir / f"{city}.gpkg"
            if gpkg.exists():
                dirs.append((city, city_dir))
    return dirs


def backfill_city(city: str, city_dir: Path) -> None:
    """Normalise one city's ``buildings`` layer; other layers copied through."""
    gpkg_path = city_dir / f"{city}.gpkg"
    layer_names = list(gpd.list_layers(gpkg_path)["name"])

    layers: list[tuple[str, gpd.GeoDataFrame]] = []
    what = ""
    for layer in layer_names:
        gdf = gpd.read_file(gpkg_path, layer=layer)
        if layer == "buildings":
            meta_path = city_dir / f"{city}_meta.json"
            climate_zone = "寒冷A"
            if meta_path.exists():
                import json

                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                climate_zone = meta.get("climate_zone", climate_zone)
            gdf, what = _backfill_buildings(gdf, city_dir, city)
            if what.startswith(("SKIP", "already")):
                print(f"  {city}: {what}")
                return
            if "U_wall_W_per_m2K" in gdf.columns:
                need = gdf["U_wall_W_per_m2K"].isna().any()
                if need:
                    gdf["U_wall_W_per_m2K"] = _gb50736_base_u_wall(
                        climate_zone,
                        gdf["era_idx"].to_numpy(),
                        gdf["building_type_idx"].to_numpy(),
                    )
        layers.append((layer, gdf))

    # 原子替换：写 .tmp 再 os.replace
    tmp_path = gpkg_path.with_suffix(".gpkg.tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    for layer, gdf in layers:
        gdf.to_file(tmp_path, layer=layer, driver="GPKG")
    os.replace(tmp_path, gpkg_path)

    bld = layers[0][1]
    sample = bld.head(3)[
        [
            "building_id",
            "building_type_idx",
            "era_idx",
            "n_floors",
            "U_wall_W_per_m2K",
            "floor_area_m2",
            "is_heated",
        ]
    ].to_string(index=False)
    print(f"  {city}: {what} → {len(bld):,} rows\n{sample}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", help="Only backfill this city (default: all)")
    args = parser.parse_args()

    for city, city_dir in _composed_city_dirs():
        if args.city and city != args.city:
            continue
        backfill_city(city, city_dir)


if __name__ == "__main__":
    sys.exit(main())
