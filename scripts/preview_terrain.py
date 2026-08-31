"""生成虚拟城市 GIS 地形图（高程/坡/水/可开发性/用地）。

用法::
    uv run python scripts/preview_terrain.py
    uv run python scripts/preview_terrain.py --scenario virtual-north-001 --output docs/deliverables/figures/
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

# Use non-interactive backend
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

SCENARIOS = ["virtual-north-001", "virtual-smallcity-001", "virtual-south-001"]


def preview_terrain(scenario_id: str, output_dir: Path) -> Path:
    """生成单场景地形图（2x3 子图）。"""
    npz_path = (
        _PROJECT_ROOT / "data" / "composed" / "virtual" / scenario_id / f"{scenario_id}_terrain.npz"
    )

    if not npz_path.exists():
        print(f"ERROR: {npz_path} not found", file=sys.stderr)
        return None

    print(f"[ {scenario_id} ] 读取 {npz_path} ...", file=sys.stderr)
    terrain = np.load(npz_path)

    fig, axes = plt.subplots(2, 3, figsize=(20, 12))

    # ── 1. 高度图 --------------------------------------------------
    ax = axes[0, 0]
    hm = terrain["heightmap"]
    vmin, vmax = np.percentile(hm, [2, 98])
    im = ax.imshow(hm, cmap="terrain", vmin=vmin, vmax=vmax)
    ax.set_title(f"{scenario_id}\nElevation [m]", fontsize=12)
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")
    fig.colorbar(im, ax=ax, shrink=0.8)

    # ── 2. 坡度图 --------------------------------------------------
    ax = axes[0, 1]
    sm = np.degrees(terrain["slope_map"])  # rad -> deg
    vmin, vmax = np.percentile(sm, [2, 98])
    im = ax.imshow(sm, cmap="hot", vmin=vmin, vmax=vmax)
    ax.set_title(f"{scenario_id}\nSlope [deg]", fontsize=12)
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")
    fig.colorbar(im, ax=ax, shrink=0.8)

    # ── 3. 水体掩膜 --------------------------------------------------
    ax = axes[0, 2]
    river = terrain["river_mask"].astype(float)
    # 背景：可开发性；前景：河流
    build = terrain["buildability"]
    ax.imshow(build, cmap="Greys", alpha=0.5, label="buildability")
    ax.imshow(river, cmap="Blues", label="river")
    n_river = int(river.sum())
    ax.set_title(f"{scenario_id}\nRiver Mask ({n_river:,} px)", fontsize=12)
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")

    # ── 4. 可开发性掩膜 --------------------------------------------
    ax = axes[1, 0]
    bm = terrain["buildability"]
    vmin, vmax = np.percentile(bm, [2, 98])
    im = ax.imshow(bm, cmap="RdYlGn", vmin=vmin, vmax=vmax)
    n_buildable = int((bm > 0.5).sum())
    ax.set_title(f"{scenario_id}\nBuildability ({n_buildable:,} px)", fontsize=12)
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")
    fig.colorbar(im, ax=ax, shrink=0.8)

    # ── 5. 功能分区 ------------------------------------------------
    ax = axes[1, 1]
    lu = terrain["land_use_raster"]
    # Custom colormap: 0=nodata, 1=residential, 2=commercial, 3=industrial
    from matplotlib.colors import ListedColormap
    cmap = ListedColormap(["#2b2b2b", "#4E79A7", "#F5A623", "#6B8E23"])
    im = ax.imshow(lu, cmap=cmap, vmin=-0.5, vmax=3.5)
    n_res = int((lu == 1).sum())
    n_com = int((lu == 2).sum())
    n_ind = int((lu == 3).sum())
    ax.set_title(
        f"{scenario_id}\nLand Use (Res:{n_res:,}/Com:{n_com:,}/Ind:{n_ind:,})", fontsize=11)
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")

    # ── 6. 3D 高度阴影 -------------------------------------------
    ax = axes[1, 2]
    # Hillshade effect: blend terrain with slope shading
    from matplotlib.colors import LightSource
    ls = LightSource(azdeg=315, altdeg=45)
    rgb = ls.shade(hm, cmap=plt.cm.terrain, vert_exag=0.1)
    ax.imshow(rgb)
    ax.set_title(f"{scenario_id}\n3D Hillshade", fontsize=12)
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")

    plt.tight_layout()
    out_path = output_dir / f"{scenario_id}_terrain.png"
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
    args = parser.parse_args()

    output_dir = Path(args.output)
    preview_terrain(args.scenario, output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
