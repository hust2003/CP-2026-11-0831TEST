"""Virtual city stress test — compose performance spectrum (tiny → small).

Run with::

    uv run python -m scripts.stress_test_virtual
"""
from __future__ import annotations

import time
import tempfile
from pathlib import Path

import numpy as np
import yaml

CENTER = {"lon": 108.94, "lat": 34.26}
TYPE_MIX = {"residential": 0.65, "commercial": 0.20, "public": 0.10, "industrial": 0.05}


def main() -> None:
    test_scales = ["tiny", "small"]
    seed = 42
    rng = np.random.default_rng(seed)

    with tempfile.TemporaryDirectory(prefix="stress_") as tmp:
        out_dir = Path(tmp)
        print(f"{'scale':<10} {'buildings':>10} {'roads':>8} {'zones':>8} {'compose_s':>10} {'pts/min':>10}")
        print("-" * 64)
        for scale in test_scales:
            preset = yaml.safe_load(
                Path("data/config/virtual/scale_presets.yaml").read_text()
            )["scales"][scale]
            n_buildings = preset["n_buildings"][0]
            n_clusters = preset["n_clusters"][0]
            radius_km = preset["radius_km"][0]
            population = preset["population"][0]

            cfg = {
                "city": f"stress-{scale}",
                "province": "陕西省",
                "climate_zone": "2",
                "center": CENTER,
                "seed": int(rng.integers(1, 100000)),
                "scale": {"preset": scale},
                "layout": {
                    "cluster_std_km": 0.8,
                    "road_grid_spacing_m": 200,
                    "building_type_mix": TYPE_MIX,
                },
                "demographics": {
                    "population_total": population,
                    "heating_area_10k_m2": population * 0.04,
                    "heating_area_residential_10k_m2": population * 0.03,
                    "heating_area_public_10k_m2": population * 0.01,
                },
            }
            cfg_path = out_dir / f"{scale}.yaml"
            cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")

            from composer.virtual_city import compose_virtual_city
            try:
                t0 = time.perf_counter()
                compose_virtual_city(str(cfg_path), out_dir=str(out_dir))
                wall = time.perf_counter() - t0

                import json
                meta_path = out_dir / f"stress-{scale}" / f"stress-{scale}_meta.json"
                meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
                n_bld = meta.get("n_buildings", 0)
                n_zones = len(meta.get("zone_stats", {}))
                n_roads = meta.get("n_roads", 0)
                rate = n_bld / wall * 60 if wall > 0 else 0
                print(f"{scale:<10} {n_bld:>10,} {n_roads:>8,} {n_zones:>8} {wall:>10.2f} {rate:>10,.0f}")
            except Exception as exc:
                print(f"{scale:<10} {'ERROR':>10} {'---':>8} {'---':>8} {'---':>10} {str(exc)[:30]:>10}")


if __name__ == "__main__":
    main()
