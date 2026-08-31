#!/usr/bin/env python3
"""Extract city-level OSM data from a planet PBF file.

Single-pass algorithm: streams the planet file once, writing to all city writers
simultaneously.  No NodeLocationsForWays needed — node coordinates are obtained
directly from the node stream, and way/relation membership is resolved via ID lookup.

Usage:
    uv run python scripts/extract_cities.py ../planet-260706.osm.pbf -o data/processed/osm/
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import NamedTuple

import osmium


# ── city bounding boxes ─────────────────────────────────────────────
# Each bbox = (min_lon, min_lat, max_lon, max_lat).
# ~0.3°–0.6° buffer around urban centre — captures built-up area + heating network extent.
#
#   沈阳  Shenyang  1B    西安  Xi'an     2A
#   济南  Jinan     2B    乌海  Wuhai     1C
#   酒泉  Jiuquan   1B    武汉  Wuhan     3 (夏热冬冷)
#   成都  Chengdu   3 (夏热冬冷)


class City(NamedTuple):
    name: str
    name_cn: str
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float


CITIES: list[City] = [
    City("shenyang",  "沈阳", 122.90, 41.50, 124.00, 42.00),
    City("xian",      "西安", 108.50, 34.00, 109.50, 34.50),
    City("jinan",     "济南", 116.50, 36.20, 117.50, 36.90),
    City("wuhai",     "乌海", 106.50, 39.30, 107.20, 39.90),
    City("jiuquan",   "酒泉",  98.20, 39.50,  98.80, 39.90),
    City("wuhan",     "武汉", 113.80, 30.20, 114.60, 30.90),
    City("chengdu",   "成都", 103.60, 30.30, 104.40, 30.90),
]

# Climate zones (GB 50736)
CLIMATE_ZONE: dict[str, str] = {
    "shenyang": "1B", "xian": "2A", "jinan": "2B", "wuhai": "1C",
    "jiuquan": "1B", "wuhan": "3", "chengdu": "3",
}


def in_bbox(lon: float, lat: float, c: City) -> bool:
    """Check whether (lon, lat) falls inside a city's bounding box."""
    return c.min_lon <= lon <= c.max_lon and c.min_lat <= lat <= c.max_lat


def which_cities(lon: float, lat: float) -> list[int]:
    """Return indices of all cities whose bbox contains (lon, lat)."""
    hits: list[int] = []
    for i, c in enumerate(CITIES):
        if in_bbox(lon, lat, c):
            hits.append(i)
    return hits


# ── single-pass extractor ───────────────────────────────────────────

class MultiCityExtractor(osmium.SimpleHandler):
    """Single-pass handler: streams planet once, writes to N city PBF files.

    PBF block ordering guarantees nodes → ways → relations, so:
      - node_ids[i]  is fully populated before the first way is seen
      - way_ids[i]   is fully populated before the first relation is seen
    """

    def __init__(self, writers: list[osmium.SimpleWriter], indices: list[int]) -> None:
        super().__init__()
        self.writers = writers  # one per selected city
        self.indices = indices  # which CITIES indices are being extracted

        # per-city state
        n_cities = len(indices)
        self.node_ids: list[set[int]] = [set() for _ in range(n_cities)]
        self.way_ids: list[set[int]] = [set() for _ in range(n_cities)]
        self.counts_nodes = [0] * n_cities
        self.counts_ways = [0] * n_cities
        self.counts_rels = [0] * n_cities

        self._scanned_nodes = 0
        self._scanned_ways = 0
        self._scanned_rels = 0
        self._last_report = time.monotonic()

    # -- helpers --

    def _report_progress(self, phase: str) -> None:
        now = time.monotonic()
        if now - self._last_report >= 30:
            total_nodes = sum(self.counts_nodes)
            total_ways = sum(self.counts_ways)
            print(
                f"  [{phase}] nodes:{self._scanned_nodes / 1e6:.1f}M "
                + f"ways:{self._scanned_ways / 1e3:.0f}k "
                + f"rels:{self._scanned_rels / 1e3:.0f}k → "
                + f"kept n:{total_nodes:,} w:{total_ways:,}",
                file=sys.stderr,
            )
            self._last_report = now

    # -- entity handlers (called in order: nodes → ways → relations) --

    def node(self, n: osmium.osm.Node) -> None:
        self._scanned_nodes += 1
        if not n.location.valid():
            return

        lon, lat = n.location.lon, n.location.lat
        for j, city_idx in enumerate(self.indices):
            if in_bbox(lon, lat, CITIES[city_idx]):
                self.node_ids[j].add(n.id)
                self.writers[j].add_node(n)
                self.counts_nodes[j] += 1

        self._report_progress("nodes")

    def way(self, w: osmium.osm.Way) -> None:
        self._scanned_ways += 1
        # pre-extract refs once (tuple of ints)
        refs = [ref.ref for ref in w.nodes]
        for j in range(len(self.indices)):
            if any(r in self.node_ids[j] for r in refs):
                self.writers[j].add_way(w)
                self.way_ids[j].add(w.id)
                self.counts_ways[j] += 1

        self._report_progress("ways")

    def relation(self, r: osmium.osm.Relation) -> None:
        self._scanned_rels += 1
        members = list(r.members)
        for j in range(len(self.indices)):
            emit = False
            for m in members:
                if m.type == "w" and m.ref in self.way_ids[j]:
                    emit = True
                    break
                if m.type == "n" and m.ref in self.node_ids[j]:
                    emit = True
                    break
            if emit:
                self.writers[j].add_relation(r)
                self.counts_rels[j] += 1

        self._report_progress("rels")

    def summary(self) -> list[tuple[int, int, int]]:
        """Return (nodes, ways, rels) per selected city."""
        return list(zip(self.counts_nodes, self.counts_ways, self.counts_rels))


# ── main ─────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract city-level OSM data from a planet PBF file (single-pass)"
    )
    parser.add_argument("planet", help="Path to planet .osm.pbf file")
    parser.add_argument(
        "-o", "--out-dir", default="data/processed/osm",
        help="Output directory (default: data/processed/osm)",
    )
    parser.add_argument(
        "--cities", nargs="*", choices=[c.name for c in CITIES],
        help="Specific cities to extract (default: all 7)",
    )
    args = parser.parse_args()

    planet_path = os.path.abspath(args.planet)
    if not os.path.isfile(planet_path):
        print(f"Error: planet file not found: {planet_path}", file=sys.stderr)
        sys.exit(1)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # select cities
    if args.cities:
        indices = [i for i, c in enumerate(CITIES) if c.name in args.cities]
    else:
        indices = list(range(len(CITIES)))

    cities_selected = [CITIES[i] for i in indices]
    file_size_gb = os.path.getsize(planet_path) / 1e9
    print(f"Planet: {planet_path} ({file_size_gb:.1f} GiB)", file=sys.stderr)
    print(
        f"Extracting {len(cities_selected)} cities: "
        + ", ".join(f"{c.name_cn}({c.name})" for c in cities_selected),
        file=sys.stderr,
    )

    # open writers
    writers: list[osmium.SimpleWriter] = []
    out_paths: list[Path] = []
    for city in cities_selected:
        p = out_dir / f"{city.name}.osm.pbf"
        out_paths.append(p)
        writers.append(osmium.SimpleWriter(str(p)))

    # single-pass extraction
    print("Extracting (single pass, streaming from planet)...", file=sys.stderr)
    t0 = time.monotonic()
    extractor = MultiCityExtractor(writers, indices)
    extractor.apply_file(planet_path, locations=False)
    elapsed = time.monotonic() - t0

    # close writers
    for w in writers:
        w.close()

    # summary
    summary = extractor.summary()
    print(f"\nDone in {elapsed:.0f}s ({elapsed / 60:.1f} min).", file=sys.stderr)
    for (city, out_path, (n, w, r)) in zip(cities_selected, out_paths, summary):
        size_mb = out_path.stat().st_size / (1024 * 1024)
        print(
            f"  {city.name_cn} ({city.name}): "
            + f"nodes={n:,} ways={w:,} relations={r:,}  {size_mb:.1f} MiB",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
