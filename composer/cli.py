"""CLI entry point for composer.

Usage:
    uv run python -m composer compose 西安
    uv run python -m composer compose 西安 济南 武汉
    uv run python -m composer compose --all
    uv run python -m composer compose 西安 --force
    uv run python -m composer compose 西安 --seed 42 --out-dir data/composed
    uv run python -m composer compose --all -j 4
    uv run python -m composer tile 西安
    uv run python -m composer reindex
    uv run python -m composer legacy 西安
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from composer.pipeline import CITY_TO_PINYIN, rebuild_cities_json


def _discover_cities(pbf_dir: str = "data/processed/osm") -> list[str]:
    """Discover composable cities from available OSM PBF files."""
    pinyin_to_cn = {v: k for k, v in CITY_TO_PINYIN.items()}
    pbf = Path(pbf_dir)
    if not pbf.exists():
        return []
    suffix = ".osm.pbf"
    cities = []
    for f in sorted(pbf.glob(f"*{suffix}")):
        # Strip the full ``.osm.pbf`` suffix to isolate the pinyin stem
        # (``.stem`` only strips ``.pbf``, leaving ``chengdu.osm``).
        cn = pinyin_to_cn.get(f.name[:-len(suffix)])
        if cn:
            cities.append(cn)
    return cities


def main() -> None:
    """Parse CLI arguments and dispatch to the compose pipeline."""
    # 让 composer 各模块（zone_partition/connector/…）的 logger.info 进度可见
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    parser = argparse.ArgumentParser(
        prog="composer",
        description="Generate physical-world model for a city",
    )
    sub = parser.add_subparsers(dest="command")

    compose_parser = sub.add_parser("compose", help="Compose one or more cities")
    compose_parser.add_argument(
        "city",
        nargs="*",
        help="City name(s) in Chinese (e.g. 西安 济南). Use --all for every available city.",
    )
    compose_parser.add_argument(
        "--all",
        action="store_true",
        help="Compose all cities that have an OSM PBF file available.",
    )
    compose_parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Random seed (default: hash of city name)",
    )
    compose_parser.add_argument(
        "--max-zones",
        type=int,
        default=None,
        help="Override the dynamic zone-count cap (default: auto-scale "
        "with city size via recommended_max_zones).",
    )
    compose_parser.add_argument(
        "--force",
        action="store_true",
        help="Re-run even if a matching compose already exists.",
    )
    compose_parser.add_argument(
        "--out-dir",
        default="data/composed/city",
        help="Output directory (default: data/composed)",
    )
    compose_parser.add_argument(
        "--pbf-dir",
        default="data/processed/osm",
        help="OSM PBF directory (default: data/osm)",
    )
    compose_parser.add_argument(
        "--gba-dir",
        default="data/external/gba",
        help="GBA data directory (default: data/external/gba)",
    )
    compose_parser.add_argument(
        "--cnki-db",
        default="data/processed/statistical-data-cnki.db",
        help="Path to CNKI statistical database",
    )
    compose_parser.add_argument(
        "--xauat-db",
        default="data/processed/buildingdata-xauat.db",
        help="Path to xauat weather station database",
    )
    compose_parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=min(os.cpu_count() or 1, 4),
        help="Max parallel compose workers (default: min(cpu_count, 4))",
    )

    tile_parser = sub.add_parser("tile", help="Generate pmtiles for a city")
    tile_parser.add_argument(
        "city",
        help="City name in Chinese (e.g. 西安)",
    )
    tile_parser.add_argument(
        "--out-dir",
        default="data/composed/city",
        help="Directory containing composed data (default: data/composed)",
    )
    tile_parser.add_argument(
        "--public-dir",
        default="frontend/public/data",
        help="Directory for frontend static files (default: frontend/public/data)",
    )

    reindex_parser = sub.add_parser(
        "reindex",
        help="Rebuild cities.json index from existing compose outputs",
    )
    reindex_parser.add_argument(
        "--out-dir",
        default="data/composed/city",
        help="Compose output directory to scan (default: data/composed/city)",
    )

    virtual_parser = sub.add_parser(
        "virtual",
        help="Generate a virtual city from YAML config (no real data needed)",
    )
    virtual_parser.add_argument(
        "config",
        help="Path to virtual city YAML config (e.g. data/config/virtual/small-city.yaml)",
    )
    virtual_parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Override random seed (default: from YAML config)",
    )
    virtual_parser.add_argument(
        "--out-dir",
        default="data/composed/virtual",
        help="Output directory (default: data/composed/virtual)",
    )

    legacy_parser = sub.add_parser(
        "legacy",
        help="Generate synthetic existing district-heating assets for a composed city",
    )
    legacy_parser.add_argument("city", help="City name (Chinese or virtual-city id)")
    legacy_parser.add_argument(
        "--city-dir",
        default="data/composed/city",
        help="Composer output base directory (default: data/composed/city)",
    )
    legacy_parser.add_argument(
        "--seed", type=int, default=None,
        help="Random seed (default: compose meta.json random_seed)",
    )
    legacy_parser.add_argument(
        "--force", action="store_true",
        help="Regenerate even if legacy outputs exist",
    )
    legacy_parser.add_argument(
        "--legacy-config",
        default="data/config/legacy/legacy.yaml",
        help="Path to legacy morphology config YAML (default: data/config/legacy/legacy.yaml)",
    )
    legacy_parser.add_argument(
        "--defaults-config",
        default="data/config/legacy/defaults.yaml",
        help="Path to legacy defaults YAML (heat index, source mix)",
    )

    args = parser.parse_args()

    if args.command == "compose":
        from composer.pipeline import compose_city

        if args.all:
            cities = _discover_cities(args.pbf_dir)
            if not cities:
                print("No cities discovered in --pbf-dir.", file=sys.stderr)
                sys.exit(1)
            print(f"--all: composing {len(cities)} cities: {', '.join(cities)}", file=sys.stderr)
        elif args.city:
            cities = list(args.city)
        else:
            parser.error("provide city names or use --all")

        jobs = max(1, min(args.jobs, len(cities)))
        print(
            f"Composing {len(cities)} cities with {jobs} parallel worker(s).",
            file=sys.stderr,
        )

        # Single-city or single-worker: skip the pool overhead.
        if len(cities) == 1 or jobs == 1:
            for city in cities:
                warnings = compose_city(
                    city,
                    seed=args.seed,
                    force=args.force,
                    out_dir=args.out_dir,
                    pbf_dir=args.pbf_dir,
                    gba_dir=args.gba_dir,
                    cnki_db=args.cnki_db,
                    xauat_db=args.xauat_db,
                    max_zones=args.max_zones,
                )
                if warnings:
                    print(
                        f"\n{len(warnings)} validation warning(s) for {city}:",
                        file=sys.stderr,
                    )
                    for w in warnings:
                        print(f"  ⚠ {w}", file=sys.stderr)
        else:
            # Multi-worker: one process per city, skip-if-done guarded inside
            # compose_city so races on the same city cannot happen (each city
            # is processed by exactly one worker).
            with ProcessPoolExecutor(max_workers=jobs) as executor:
                futures = {
                    executor.submit(
                        compose_city,
                        city,
                        seed=args.seed,
                        force=args.force,
                        out_dir=args.out_dir,
                        pbf_dir=args.pbf_dir,
                        gba_dir=args.gba_dir,
                        cnki_db=args.cnki_db,
                        xauat_db=args.xauat_db,
                        max_zones=args.max_zones,
                    ): city
                    for city in cities
                }
                for future in as_completed(futures):
                    city = futures[future]
                    try:
                        warnings = future.result()
                    except Exception as exc:
                        print(f"\nERROR composing {city}: {exc}", file=sys.stderr)
                        continue
                    if warnings:
                        print(
                            f"\n{len(warnings)} validation warning(s) for {city}:",
                            file=sys.stderr,
                        )
                        for w in warnings:
                            print(f"  ⚠ {w}", file=sys.stderr)

        # Rebuild the full index once after a batch, so it stays consistent.
        if len(cities) > 1 or args.all:
            n = rebuild_cities_json(args.out_dir)
            print(f"\nRebuilt cities.json index: {n} cities.", file=sys.stderr)

        sys.exit(0)  # Never fail on warnings
    elif args.command == "tile":
        from composer.tile import tile_city

        tile_city(
            args.city,
            output_dir=args.out_dir,
            public_dir=args.public_dir,
        )
    elif args.command == "reindex":
        n = rebuild_cities_json(args.out_dir)
        print(f"Rebuilt cities.json index from {args.out_dir}: {n} cities.")
    elif args.command == "virtual":
        from composer.virtual_city import compose_virtual_city

        warnings = compose_virtual_city(
            args.config,
            seed=args.seed,
            out_dir=args.out_dir,
        )
        if warnings:
            print(f"\n{len(warnings)} validation warning(s):", file=sys.stderr)
            for w in warnings:
                print(f"  ⚠ {w}", file=sys.stderr)
        sys.exit(0)
    elif args.command == "legacy":
        from composer.legacy_generator import (
            LegacyParams,
            build_calibration,
            generate_legacy,
            legacy_outputs_exist,
            load_compose_arrays,
            load_legacy_defaults,
            resolve_heat_index,
            write_legacy_gpkg,
            write_legacy_meta,
            write_legacy_meta_summary,
        )

        city = args.city
        city_dir = Path(args.city_dir) / city
        meta_path = city_dir / f"{city}_meta.json"
        if not meta_path.exists():
            print(f"SKIP {city}: compose output not found at {city_dir}", file=sys.stderr)
            sys.exit(1)
        if legacy_outputs_exist(city_dir, city) and not args.force:
            print(
                f"SKIP {city}: legacy assets already generated "
                "(--force to regenerate)", file=sys.stderr,
            )
            sys.exit(0)
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        seed = args.seed if args.seed is not None else int(meta["random_seed"])
        arrays = load_compose_arrays(city_dir, city)
        params = LegacyParams.from_yaml(args.legacy_config)
        defaults = load_legacy_defaults(args.defaults_config)
        climate_zone = str(meta.get("climate_zone") or "2")
        heat_index = resolve_heat_index(defaults, climate_zone)
        cal = build_calibration(city)
        demo = meta.get("demographics") or {}
        heating_area = demo.get("heating_area_10k_m2")
        if cal.source != "cnki" and heating_area is not None:
            cal.heating_area_10k_m2 = heating_area
        out = generate_legacy(
            city, arrays, meta, seed=seed, params=params,
            calibration=cal, heat_index=heat_index,
            default_coverage=defaults.get("default_coverage"),
        )
        meta_out = write_legacy_meta(args.city_dir, out)
        write_legacy_gpkg(args.city_dir, out)
        write_legacy_meta_summary(args.city_dir, city)
        print(f"legacy done: {meta_out} ({len(out.pipes)} primary pipes, "
              f"{len(out.secondary_pipes)} secondary pipes, "
              f"{len(out.substations)} substations)", file=sys.stderr)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
