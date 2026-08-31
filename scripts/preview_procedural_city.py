"""生成程序化城市预览图（建筑按高度染色）。

用法::
    uv run python scripts/preview_procedural_city.py
    uv run python scripts/preview_procedural_city.py --scenario virtual-north-001 --output docs/deliverables/figures/
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

SCENARIOS = ["virtual-north-001", "virtual-smallcity-001", "virtual-south-001"]


def preview_scenario(scenario_id: str, output_dir: Path, *, sample: int = 5000) -> Path:
    """生成单场景预览图。"""
    gpkg_path = _PROJECT_ROOT / "data" / "composed" / "virtual" / scenario_id / f"{scenario_id}.gpkg"
    npz_path = _PROJECT_ROOT / "data" / "composed" / "virtual" / scenario_id / f"{scenario_id}_terrain.npz"

    print(f"[ {scenario_id} ] 读取 {gpkg_path} ...", file=sys.stderr)
    gdf = gpd.read_file(gpkg_path)
    print(f"  {len(gdf)} 栋建筑", file=sys.stderr)

    # 采样（避免 100K 渲染过慢）
    if len(gdf) > sample:
        gdf = gdf.sample(sample, random_state=42)

    # 加载地形
    terrain = np.load(npz_path) if npz_path.exists() else None

    # 绘图
    fig, axes = plt.subplots(1, 2, figsize=(18, 8))

    # ── 左图：建筑高度 ------------------------------------------------
    ax = axes[0]
    heights = gdf["height_m"].to_numpy()
    vmin, vmax = np.percentile(heights, [2, 98])
    gdf.plot(
        column="height_m",
        ax=ax,
        legend=True,
        cmap="viridis",
        vmin=vmin,
        vmax=vmax,
        markersize=2,
        alpha=0.8,
    )
    ax.set_title(f"{scenario_id}\nBuilding Height [m] (n={len(gdf):,})", fontsize=12)
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")

    # ── 右图：建筑类型 ------------------------------------------------
    ax = axes[1]
    type_colors = {
        "residential": "#4E79A7",
        "commercial": "#F5A623",
        "industrial": "#6B8E23",
        "public": "#D62728",
    }
    for btype, color in type_colors.items():
        subset_gdf = gdf[gdf["building_type"] == btype]
        if len(subset_gdf) == 0:
            continue
        subset_gdf.plot(ax=ax, color=color, markersize=2, alpha=0.7, label=btype)
    ax.set_title(f"{scenario_id}\nBuilding Type Distribution (n={len(gdf):,})", fontsize=12)
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.legend(loc="upper right", fontsize=9)

    plt.tight_layout()
    out_path = output_dir / f"{scenario_id}_preview.png"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  写入 {out_path}", file=sys.stderr)
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenario", choices=SCENARIOS, help="场景 id",
    )
    parser.add_argument(
        "--output", default="docs/deliverables/figures/",
        help="输出目录",
    )
    parser.add_argument("--sample", type=int, default=5000, help="采样数")
    args = parser.parse_args()

    output_dir = Path(args.output)
    preview_scenario(args.scenario, output_dir, sample=args.sample)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
