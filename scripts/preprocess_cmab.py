"""CMAB (China Building Atlas) preprocessor.

Reads raw CMAB provincial zip files from ``data/external/cmab/provinces/`` and
writes analysis-ready GeoPackage files to ``data/processed/cmab/``.

Each input zip contains one shapefile per "natural city" with columns:
    merged_id, Height, Function, Age, Quality, Structure, Style, geometry

Output is one ``.gpkg`` per province with standardised columns aligned to
``contracts/physical.BuildingRecord``.

Usage::

    uv run --group composer python scripts/preprocess_cmab.py
    uv run --group composer python scripts/preprocess_cmab.py --provinces 陕西省 广东省
    uv run --group composer python scripts/preprocess_cmab.py --force
    uv run --group composer python scripts/preprocess_cmab.py --verify
"""

from __future__ import annotations

import argparse
import os
import re
import tempfile
import warnings
import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Geod

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

EXTERNAL_DIR = Path("data/external/cmab/provinces")
PROCESSED_DIR = Path("data/processed/cmab")

# ---------------------------------------------------------------------------
# Geodesic calculator (WGS84 ellipsoid)
# ---------------------------------------------------------------------------

_GEOD = Geod(ellps="WGS84")


def _geodesic_area_m2(geometry: object) -> float:
    """Compute geodesic area [m^2] for a shapely polygon/multipolygon."""
    try:
        area, _ = _GEOD.geometry_area_perimeter(geometry)
        return abs(area)
    except Exception:
        return 0.0


# ---------------------------------------------------------------------------
# Field mappings
# ---------------------------------------------------------------------------

# CMAB Function → BuildingRecord.building_type
_FUNCTION_TO_TYPE: dict[str, str] = {
    "Residence": "residential",
    "Business": "commercial",
    "Public service": "commercial",
    "Office": "commercial",
    "Industry": "industrial",
    "Other": "commercial",
}


def _age_to_era(age_str: str | None) -> str | None:
    """Map CMAB Age string to BuildingRecord.era.

    CMAB ages are strings: "1985"–"2018", "AF2018" (after 2018), or None.
    """
    if age_str is None:
        return None
    if age_str == "AF2018":
        return "post-2015"
    try:
        year = int(age_str)
    except ValueError:
        return None
    if year <= 1980:
        return "pre-1980"
    if year <= 2000:
        return "1980-2000"
    if year <= 2015:
        return "2001-2015"
    return "post-2015"


# ---------------------------------------------------------------------------
# City-ID extraction from filename
# ---------------------------------------------------------------------------

_CITY_ID_RE = re.compile(r"processed_(\w+)_\d{8}_all\.shp$")


def _extract_city_id(shp_name: str) -> str:
    """Extract the city identifier from a CMAB shapefile name.

    Examples
    --------
    >>> _extract_city_id("processed_267_20211110_all.shp")
    '267'
    >>> _extract_city_id("processed_xian20221010_all.shp")
    'xian'
    """
    m = _CITY_ID_RE.search(shp_name)
    return m.group(1) if m else ""


# ---------------------------------------------------------------------------
# Single-shapefile reader
# ---------------------------------------------------------------------------


def _read_one_shapefile(
    zf: zipfile.ZipFile,
    shp_name: str,
    tmp_dir: str,
) -> gpd.GeoDataFrame | None:
    """Read a single shapefile from an open zip into a GeoDataFrame.

    Returns None if the shapefile cannot be read.
    """
    base = shp_name.replace(".shp", "")
    # Extract the shapefile and its sidecar files (.dbf, .shx, .prj, .cpg).
    for n in zf.namelist():
        if n.startswith(base):
            zf.extract(n, tmp_dir)
    extracted = Path(tmp_dir) / shp_name
    if not extracted.exists():
        return None
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore")
            gdf = gpd.read_file(str(extracted))
    except Exception as e:
        print(f"  [WARN] Failed to read {shp_name}: {e}")
        return None
    if gdf.empty:
        return None
    return gdf


# ---------------------------------------------------------------------------
# Province-level processor
# ---------------------------------------------------------------------------


def process_province(
    zip_name: str,
    force: bool = False,
) -> Path | None:
    """Process one provincial zip into a GeoPackage.

    Parameters
    ----------
    zip_name : str
        Zip filename (e.g. ``"shanxisheng.zip"``).
    force : bool
        If ``True``, overwrite existing output.

    Returns
    -------
    Path or None
        Path to the written GPKG, or None if skipped.
    """
    zip_path = EXTERNAL_DIR / zip_name
    if not zip_path.exists():
        print(f"[SKIP] {zip_path} not found")
        return None

    # Province name = inner folder name (e.g. "shanxisheng.zip" → "陕西省").
    with zipfile.ZipFile(zip_path) as zf:
        folders = sorted({n.split("/")[0] for n in zf.namelist() if "/" in n})
    province_name = folders[0] if folders else zip_name.replace(".zip", "")
    out_path = PROCESSED_DIR / f"{province_name}.gpkg"

    if out_path.exists() and not force:
        print(f"[SKIP] {out_path} already exists (use --force)")
        return out_path

    print(f"[PROCESS] {zip_name} → {out_path.name}")

    frames: list[gpd.GeoDataFrame] = []
    n_cities = 0
    n_buildings = 0

    with zipfile.ZipFile(zip_path) as zf:
        shp_names = sorted(n for n in zf.namelist() if n.endswith(".shp"))
        print(f"  Found {len(shp_names)} shapefiles")

        for shp_name in shp_names:
            city_id = _extract_city_id(shp_name.split("/")[-1])
            with tempfile.TemporaryDirectory(prefix="cmab_") as tmp_dir:
                gdf = _read_one_shapefile(zf, shp_name, tmp_dir)
            if gdf is None:
                continue

            # Standardise columns.
            gdf = gdf.rename(columns={"merged_id": "building_id", "Height": "height_m"})
            gdf["building_id"] = gdf["building_id"].astype(int)
            gdf["building_type"] = gdf["Function"].map(_FUNCTION_TO_TYPE).fillna("commercial")
            gdf["era"] = gdf["Age"].apply(_age_to_era)
            gdf["n_floors"] = (
                np.maximum(1, np.round(gdf["height_m"].fillna(0) / 3.0))
                .astype("Int64")
            )
            gdf["city_id"] = city_id
            gdf["source"] = "cmab"

            frames.append(gdf)
            n_cities += 1
            n_buildings += len(gdf)

    if not frames:
        print(f"  [WARN] No valid shapefiles in {zip_name}")
        return None

    # Merge all shapefiles for this province.
    merged = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True))

    # CRS conversion: EPSG:3857 → EPSG:4326.
    merged = merged.to_crs("EPSG:4326")

    # Derived geometric columns.
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="Geometry is in a geographic CRS",
            category=UserWarning,
        )
        centroids = merged.geometry.centroid
    merged["centroid_lon"] = centroids.x
    merged["centroid_lat"] = centroids.y
    merged["footprint_area_m2"] = merged.geometry.apply(_geodesic_area_m2)
    merged["floor_area_m2"] = merged["footprint_area_m2"] * merged["n_floors"].fillna(1)

    # Final column order.
    ordered = [
        "building_id",
        "building_type",
        "era",
        "height_m",
        "n_floors",
        "footprint_area_m2",
        "floor_area_m2",
        "centroid_lon",
        "centroid_lat",
        "city_id",
        "source",
    ]
    extra = [c for c in merged.columns if c not in ordered and c != "geometry"]
    merged = merged[ordered + extra + ["geometry"]]

    # Write GeoPackage.
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    merged.to_file(str(out_path), driver="GPKG")
    print(f"  ✓ {n_buildings:,} buildings from {n_cities} cities → {out_path.name}")

    return out_path


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


def verify_outputs() -> bool:
    """Check that all expected GPKG files exist and are readable."""
    if not PROCESSED_DIR.exists():
        print("[VERIFY] FAIL: output directory does not exist")
        return False

    gpkgs = sorted(PROCESSED_DIR.glob("*.gpkg"))
    if not gpkgs:
        print("[VERIFY] FAIL: no .gpkg files found")
        return False

    ok = True
    total = 0
    for p in gpkgs:
        try:
            gdf = gpd.read_file(p, rows=1)
            n = len(gpd.read_file(p))
            total += n
            cols = {"building_id", "building_type", "era", "n_floors",
                    "footprint_area_m2", "centroid_lon", "centroid_lat"}
            missing = cols - set(gdf.columns)
            if missing:
                print(f"  [FAIL] {p.name}: missing columns {missing}")
                ok = False
            else:
                print(f"  [OK]   {p.name}: {n:,} buildings")
        except Exception as e:
            print(f"  [FAIL] {p.name}: {e}")
            ok = False

    print(f"\n[VERIFY] {len(gpkgs)} provinces, {total:,} total buildings")
    return ok


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Preprocess CMAB provincial zips into GeoPackage files.",
    )
    parser.add_argument(
        "--provinces",
        nargs="+",
        metavar="NAME",
        help="Province names (inner folder, e.g. 陕西省). Default: all.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing output files.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify existing output files and exit.",
    )
    args = parser.parse_args()

    if args.verify:
        ok = verify_outputs()
        if not ok:
            raise SystemExit(1)
        return

    # Discover provincial zips.
    all_zips = sorted(EXTERNAL_DIR.glob("*.zip"))
    if not all_zips:
        print(f"No zip files found in {EXTERNAL_DIR}")
        return

    if args.provinces:
        # Match by inner folder name.
        selected = []
        for zf in all_zips:
            with zipfile.ZipFile(zf) as z:
                folders = {n.split("/")[0] for n in z.namelist() if "/" in n}
                if args.provinces[0] in folders or any(p in folders for p in args.provinces):
                    selected.append(zf)
        zips = selected
    else:
        zips = all_zips

    print(f"Processing {len(zips)} provincial zips...")
    for zf in zips:
        process_province(zf.name, force=args.force)

    print("\nDone.")


if __name__ == "__main__":
    main()
