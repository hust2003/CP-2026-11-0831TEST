"""Tile generation — gpkg → GeoJSON → pmtiles via tippecanoe.

Usage::

    >>> from composer.tile import tile_city
    >>> tile_city("西安")
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path
from typing import Any

from pmtiles.convert import mbtiles_to_pmtiles

# ---------------------------------------------------------------------------
# GPKG 源文件（相对城市目录）→ 图层 → tippecanoe source-layer 名
# （两层结构——支持 {city}.gpkg 与 {city}_legacy_network.gpkg 多源合并）
# ---------------------------------------------------------------------------

GPKG_TO_SOURCE_LAYER: dict[str, dict[str, str]] = {
    "{city}.gpkg": {
        "buildings": "buildings",
        "road_network": "roads",
        "land_use": "landuse",
    },
    "{city}_legacy_network.gpkg": {
        "existing_primary_pipes": "existing_primary_pipes",
        "existing_secondary_pipes": "existing_secondary_pipes",
        "existing_sources": "existing_sources",
        "substations": "substations",
    },
}

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def tile_city(
    city: str,
    output_dir: str = "data/composed/city",
    public_dir: str = "frontend/public/data",
) -> None:
    """Generate pmtiles for a composed city.

    Pipeline
    --------
    1. Read gpkg layers, export each to temporary GeoJSON.
    2. Call tippecanoe to generate .mbtiles.
    3. Convert .mbtiles → .pmtiles.
    4. Copy ``{city}_meta.json`` to the public directory.
    5. Update ``cities.json`` index.
    6. Clean up temporary GeoJSON files.

    Parameters
    ----------
    city : str
        City name in Chinese, e.g. ``"西安"``.
    output_dir : str
        Base directory containing composed data (gpkg + meta.json).
    public_dir : str
        Base directory for frontend static files (pmtiles output destination).
    """
    gpkg_path = Path(output_dir) / city / f"{city}.gpkg"
    meta_path = Path(output_dir) / city / f"{city}_meta.json"
    # pmtiles land under public_dir/city/{city}/ so the frontend read path
    # (/data/city/{city}/{city}.pmtiles → data/composed/city/{city}/) resolves.
    city_public_dir = Path(public_dir) / "city" / city
    pmtiles_path = city_public_dir / f"{city}.pmtiles"

    # ---- Pre-flight checks ---------------------------------------------------
    if not shutil.which("tippecanoe"):
        print(
            "ERROR: tippecanoe is not installed or not on PATH.\n"
            "  Install it via: https://github.com/felt/tippecanoe",
            file=sys.stderr,
        )
        sys.exit(1)

    if not gpkg_path.exists():
        print(
            f"ERROR: GeoPackage not found: {gpkg_path}\n"
            f"  Run 'python -m composer compose {city}' first.",
            file=sys.stderr,
        )
        sys.exit(1)

    if not meta_path.exists():
        print(
            f"ERROR: Meta file not found: {meta_path}\n"
            f"  Run 'python -m composer compose {city}' first.",
            file=sys.stderr,
        )
        sys.exit(1)

    city_public_dir.mkdir(parents=True, exist_ok=True)

    tmp_dir = Path(tempfile.mkdtemp(prefix=f"tile_{city}_"))
    try:
        # ---- Step 1: Export GPKG layers to temporary GeoJSON -----------------
        print("[1/5] Exporting GPKG layers to GeoJSON...", file=sys.stderr)

        layer_args: list[str] = []

        import geopandas as gpd  # lazy import — heavy but only needed here

        for template, layer_map in GPKG_TO_SOURCE_LAYER.items():
            src = gpkg_path.parent / template.replace("{city}", city)
            if not src.exists():
                continue  # legacy 文件缺失——行为不变
            for gpkg_layer, source_layer in layer_map.items():
                tmp_geojson = tmp_dir / f"{source_layer}.geojson"
                print(f"  Reading {src.name}:{gpkg_layer}...", file=sys.stderr)
                gdf = gpd.read_file(src, layer=gpkg_layer)
                print(
                    f"  Writing {len(gdf):,} features → {tmp_geojson.name}",
                    file=sys.stderr,
                )
                gdf.to_file(tmp_geojson, driver="GeoJSON")
                layer_args.extend(["-L", f"{source_layer}:{tmp_geojson}"])

                # Building centroids (Point) — derived from polygon geometry at
                # tile time. Lets re-tiling produce the centroid source-layer
                # for any existing gpkg without a re-compose. The frontend
                # renders centroids as a MapLibre circle layer (circles need
                # Point geometry — they can't render from the polygon
                # source-layer).
                if gpkg_layer == "buildings":
                    carry = [
                        c
                        for c in (
                            "building_id",
                            "building_type_idx",
                            "zone_id",
                            "height_m",
                            "floor_area_m2",
                        )
                        if c in gdf.columns
                    ]
                    # 地理坐标系下求质心——对城市级建筑（小多边形）误差可忽略，
                    # 且前端地图消费的正是 WGS84 经纬度，直接算即可。
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", UserWarning)
                        centroid_geom = gdf.geometry.centroid
                    valid = centroid_geom.is_valid & ~centroid_geom.is_empty
                    centroid_gdf = gpd.GeoDataFrame(
                        gdf.loc[valid, carry],
                        geometry=centroid_geom[valid],
                        crs=gdf.crs,
                    )
                    centroid_geojson = tmp_dir / "building_centroids.geojson"
                    centroid_gdf.to_file(centroid_geojson, driver="GeoJSON")
                    layer_args.extend([
                        "-L",
                        f"building_centroids:{centroid_geojson}",
                    ])

        # ---- Step 2: Run tippecanoe → .mbtiles ----------------------------------
        print("[2/5] Running tippecanoe (mbtiles)...", file=sys.stderr)

        mbtiles_path = tmp_dir / f"{city}.mbtiles"

        cmd: list[str] = [
            "tippecanoe",
            "-o",
            str(mbtiles_path),
            *layer_args,
            "--minimum-zoom=10",
            "--maximum-zoom=18",
            "--coalesce-densest-as-needed",
            "--drop-rate=0",
            "--no-feature-limit",
            "--no-tile-size-limit",
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=600,
            )
            if result.returncode != 0 and (
                not mbtiles_path.exists() or mbtiles_path.stat().st_size < 1024
            ):
                # Some tippecanoe versions print non-fatal "Internal error" to stderr
                # but still produce valid output. Check if mbtiles was actually created.
                    print(
                        f"ERROR: tippecanoe failed (exit {result.returncode}):\n"
                        f"{result.stderr}",
                        file=sys.stderr,
                    )
                    sys.exit(1)
        except FileNotFoundError:
            print(
                "ERROR: tippecanoe command not found. Is it installed?",
                file=sys.stderr,
            )
            sys.exit(1)
        except subprocess.TimeoutExpired:
            print(
                "ERROR: tippecanoe timed out after 10 minutes.",
                file=sys.stderr,
            )
            sys.exit(1)

        print(
            f"  Generated {mbtiles_path} "
            f"({mbtiles_path.stat().st_size / 1e6:.1f} MB)",
            file=sys.stderr,
        )

        # ---- Step 3: Convert mbtiles → pmtiles ----------------------------------
        print("[3/5] Converting mbtiles → pmtiles...", file=sys.stderr)

        # Ensure mbtiles metadata has required fields for conversion
        _ensure_mbtiles_metadata(mbtiles_path, min_zoom=10, max_zoom=18)

        # pmtiles 3.x ships py.typed but ``mbtiles_to_pmtiles`` is unannotated
        mbtiles_to_pmtiles(
            input=mbtiles_path,
            output=pmtiles_path,
            maxzoom=18,
        )  # type: ignore[no-untyped-call]

        print(
            f"  Generated {pmtiles_path} "
            f"({pmtiles_path.stat().st_size / 1e6:.1f} MB)",
            file=sys.stderr,
        )

        # ---- Step 4: Copy meta.json to public dir ----------------------------
        print("[4/5] Copying metadata...", file=sys.stderr)
        public_meta_path = city_public_dir / f"{city}_meta.json"
        # When public_dir is symlinked to output_dir (the common case), source
        # and destination resolve to the same file — skip the no-op copy.
        if meta_path.resolve() == public_meta_path.resolve():
            print(f"  {public_meta_path} (already in place, skipped)", file=sys.stderr)
        else:
            shutil.copy2(meta_path, public_meta_path)
            print(f"  {public_meta_path}", file=sys.stderr)

        # ---- Step 5: Update cities.json index --------------------------------
        print("[5/5] Updating cities.json...", file=sys.stderr)
        _update_cities_json(Path(public_dir), Path(output_dir))


        print("Done.", file=sys.stderr)
    finally:
        # Clean up temporary GeoJSON files
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ensure_mbtiles_metadata(mbtiles_path: Path, min_zoom: int, max_zoom: int) -> None:
    """Ensure mbtiles metadata has all required fields for pmtiles conversion.

    Some tippecanoe versions omit standard metadata fields.
    """
    required = {
        "format": "pbf",
        "minzoom": str(min_zoom),
        "maxzoom": str(max_zoom),
        "type": "overlay",
    }
    conn = sqlite3.connect(str(mbtiles_path))
    try:
        cursor = conn.cursor()
        for name, value in required.items():
            cursor.execute(
                "INSERT OR IGNORE INTO metadata (name, value) VALUES (?, ?)",
                (name, value),
            )
        conn.commit()
    finally:
        conn.close()


def _parse_tippecanoe_tile_count(stderr: str) -> int | None:
    """Extract tile count from tippecanoe's stderr summary line.

    Matches lines like: ``  123456 tiles, ...``
    """
    match = re.search(r"(\d[\d,]*)\s+tiles", stderr)
    if match:
        return int(match.group(1).replace(",", ""))
    return None


def _read_city_meta(meta_path: Path) -> dict[str, Any] | None:
    """Read a city's meta.json file, returning the parsed dict or None."""
    try:
        with open(meta_path, encoding="utf-8") as f:
            result: dict[str, Any] = json.load(f)
            return result
    except (OSError, json.JSONDecodeError):
        return None


def _get_pmtiles_tile_count(pmtiles_path: Path) -> int | None:
    """Get tile count from a .pmtiles file.

    Tries the ``pmtiles`` CLI first; falls back to reading the header
    with the ``pmtiles`` Python package (``tile_count()``).
    """
    # --- Try the pmtiles CLI -----------------------------------------------
    if shutil.which("pmtiles"):
        try:
            result = subprocess.run(
                ["pmtiles", "show", str(pmtiles_path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            # pmtiles show outputs metadata JSON; look for "num_tiles" or "tileCount"
            match = re.search(r'"num_tiles"\s*:\s*(\d+)', result.stdout)
            if match:
                return int(match.group(1))
            match = re.search(r'"tileCount"\s*:\s*(\d+)', result.stdout)
            if match:
                return int(match.group(1))
        except (subprocess.TimeoutExpired, OSError):
            pass

    # --- Fall back to the Python package -----------------------------------
    try:
        import mmap

        from pmtiles.reader import Reader

        with open(pmtiles_path, "rb") as f:
            mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                # pmtiles ships py.typed but Reader/header are unannotated
                reader = Reader(lambda o, o_len: mm[o : o + o_len])  # type: ignore[no-untyped-call]
                header = reader.header()  # type: ignore[no-untyped-call]
                # pmtiles header dict exposes ``addressed_tiles_count``.
                count = header.get("addressed_tiles_count")
                if count is not None:
                    return int(count)
            finally:
                mm.close()
    except Exception:
        pass
    return None


def _update_cities_json(
    public_dir: Path,
    output_dir: Path,
) -> None:
    """Build or update ``cities.json`` from all cities that have pmtiles + meta.

    Parameters
    ----------
    public_dir : Path
        ``frontend/public/data`` directory.
    output_dir : Path
        ``data/composed`` directory.
    """
    cities: list[dict[str, Any]] = []

    if not public_dir.exists():
        public_dir.mkdir(parents=True, exist_ok=True)

    # Collect candidate city directories: both the legacy flat layout
    # (``public_dir/{city}/``) and the nested layout (``public_dir/city/{city}/``).
    candidates: list[Path] = []
    for child in sorted(public_dir.iterdir()):
        if not child.is_dir():
            continue
        if child.name == "city":
            # Nested layout — scan the ``city/`` subdirectory.
            candidates.extend(d for d in sorted(child.iterdir()) if d.is_dir())
        else:
            candidates.append(child)

    # Build entries keyed by city name; if a city appears in both layouts,
    # keep the entry with valid demographics (non-zero population) so the
    # nested layout (which carries full meta) wins over the legacy stub.
    entries: dict[str, dict[str, Any]] = {}
    for city_dir in candidates:
        city = city_dir.name
        pmtiles_path = city_dir / f"{city}.pmtiles"
        if not pmtiles_path.exists():
            continue

        # Try multiple possible meta locations: the nested layout stores
        # meta under ``output_dir/{city}/``, virtual cities under
        # ``output_dir/virtual/{city}/``, and some legacy cities use
        # ``output_dir/city/{city}/``.
        meta_path = output_dir / city / f"{city}_meta.json"
        if not meta_path.exists():
            meta_path = output_dir / "virtual" / city / f"{city}_meta.json"
        if not meta_path.exists():
            meta_path = output_dir / "city" / city / f"{city}_meta.json"
        meta = _read_city_meta(meta_path) if meta_path.exists() else None

        demographics: dict[str, Any] = (meta or {}).get("demographics", {}) or {}
        population_total = demographics.get("population_total") or 0
        heating_area = demographics.get("heating_area_10k_m2") or 0
        tile_count = _get_pmtiles_tile_count(pmtiles_path) or 0

        new_entry = {
            "name": city,
            "populationWan": round(population_total / 1e4, 1),
            "totalFloorAreaWanM2": round(heating_area, 1),
            "tileCount": tile_count,
        }

        existing = entries.get(city)
        if existing is None or (
            existing.get("populationWan", 0) == 0 and population_total > 0
        ):
            entries[city] = new_entry

    cities = sorted(entries.values(), key=lambda c: c["name"])

    index_path = public_dir / "cities.json"
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump(cities, f, ensure_ascii=False, indent=2)

    print(f"  {index_path} ({len(cities)} cities)", file=sys.stderr)
