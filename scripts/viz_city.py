#!/usr/bin/env python3
"""Offline visualisation of extracted city OSM PBF files.

Renders roads and buildings with matplotlib — no network, no external tiles.
Output: data/processed/osm/{city}.svg

Usage:
    uv run python scripts/viz_city.py data/processed/osm/chengdu.osm.pbf
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

import matplotlib
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import osmium
from matplotlib.collections import LineCollection, PatchCollection

matplotlib.use("Agg")  # headless


class CityVisualizer(osmium.SimpleHandler):
    """Collect node locations and way geometries."""

    def __init__(self) -> None:
        super().__init__()
        self._node_lookup: dict[int, tuple[float, float]] = {}
        self.road_coords: list[list[tuple[float, float]]] = []
        self.building_coords: list[list[tuple[float, float]]] = []

    def node(self, n: osmium.osm.Node) -> None:
        if n.location.valid():
            self._node_lookup[n.id] = (n.location.lon, n.location.lat)

    def way(self, w: osmium.osm.Way) -> None:
        tags = {t.k: t.v for t in w.tags}
        is_building = "building" in tags
        is_highway = "highway" in tags
        if not (is_building or is_highway):
            return

        coords: list[tuple[float, float]] = []
        for ref in w.nodes:
            loc = self._node_lookup.get(ref.ref)
            if loc:
                coords.append(loc)

        if len(coords) < 2:
            return

        if is_building and len(coords) >= 3:
            self.building_coords.append(coords)
        elif is_highway:
            self.road_coords.append(coords)


def render_city(pbf_path: str, dpi: int = 150) -> str:
    """Extract and render one city as a PNG."""
    print(f"Reading {pbf_path} ...", file=sys.stderr)
    t0 = time.monotonic()

    viz = CityVisualizer()
    viz.apply_file(pbf_path, locations=False)

    elapsed = time.monotonic() - t0
    n_roads = len(viz.road_coords)
    n_bld = len(viz.building_coords)
    print(f"  roads:{n_roads:,}  buildings:{n_bld:,}  ({elapsed:.1f}s)", file=sys.stderr)

    # ── matplotlib rendering ──────────────────────────────────────

    # determine figure extent from road data (lon, lat)
    all_lons: list[float] = []
    all_lats: list[float] = []
    for seg in viz.road_coords:
        for lon, lat in seg:
            all_lons.append(lon)
            all_lats.append(lat)
    if not all_lons:  # fallback to buildings
        for seg in viz.building_coords:
            for lon, lat in seg:
                all_lons.append(lon)
                all_lats.append(lat)

    if not all_lons:
        print("  Warning: no geometry to render!", file=sys.stderr)
        return ""

    min_lon, max_lon = min(all_lons), max(all_lons)
    min_lat, max_lat = min(all_lats), max(all_lats)

    # pad 2%
    pad_lon = (max_lon - min_lon) * 0.02
    pad_lat = (max_lat - min_lat) * 0.02

    # figure size proportional to aspect ratio
    aspect = (max_lon - min_lon) / (max_lat - min_lat)
    fig_w = max(8, min(20, 12 * aspect))
    fig_h = max(6, min(16, 12 / aspect))

    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=dpi)
    ax.set_xlim(min_lon - pad_lon, max_lon + pad_lon)
    ax.set_ylim(min_lat - pad_lat, max_lat + pad_lat)
    # equal aspect: compensate for longitude narrowing at higher latitudes
    mid_lat = (min_lat + max_lat) / 2
    cos_lat = max(0.5, min(1.0, math.cos(math.radians(mid_lat))))
    ax.set_aspect(1 / cos_lat)
    ax.set_facecolor("#f8f4ec")  # warm paper background

    # roads
    if viz.road_coords:
        lc = LineCollection(
            viz.road_coords, colors="#3a6ea5", linewidths=0.3, alpha=0.7
        )
        ax.add_collection(lc)

    # buildings (sampled if too many)
    bld = viz.building_coords
    if len(bld) > 30_000:
        step = len(bld) // 30_000
        bld = bld[::step]

    if bld:
        patches = [
            mpatches.Polygon(coords, closed=True) for coords in bld if len(coords) >= 3
        ]
        pc = PatchCollection(
            patches, facecolor="#c44e52", edgecolor="none",
            alpha=0.08, rasterized=True,
        )
        ax.add_collection(pc)

    # clean axes
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)

    name = Path(pbf_path).stem
    ax.set_title(
        f"{name}  —  {n_roads:,} roads  {n_bld:,} buildings",
        fontfamily="sans-serif", fontsize=10, pad=6, color="#333333",
    )

    fig.tight_layout(pad=0.5)
    out_path = str(Path(pbf_path).with_suffix(".svg"))
    fig.savefig(out_path, format="svg", bbox_inches="tight", pad_inches=0.2)
    plt.close(fig)

    print(f"Saved: {out_path}", file=sys.stderr)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Offline visualisation of city OSM PBF"
    )
    parser.add_argument("pbf", help="Path to city .osm.pbf file")
    parser.add_argument("--dpi", type=int, default=150, help="Output DPI (default: 150)")
    args = parser.parse_args()

    pbf = Path(args.pbf)
    if not pbf.exists():
        print(f"Error: file not found: {pbf}", file=sys.stderr)
        sys.exit(1)

    render_city(str(pbf), dpi=args.dpi)


if __name__ == "__main__":
    main()
