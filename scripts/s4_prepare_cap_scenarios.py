"""S4 前置 — 生成 xian 54/100-zone 场景（compose 重分区 → forge 重生成 → LP 校验）。

背景（spec v2 §3.1 + 实施前更新）：S4 网格 50/100 档需要 >13 zone 的
xian 场景；S3 只产出了分区诊断报告（zone_report），54-zone **场景**未重
生成。本脚本用 **composer 完整重跑**（``compose 西安 --max-zones {54,100}
``）产出 cap 目录——与 zone_count_sweep 的 cap 目录先例一致，且：

- **建筑集同源**：与现状 13-zone 一样走 GBA 路径（``--gba-dir`` 指向主
  checkout 的 data/external/gba；worktree 无 gba 数据），同一瓦片 + 默认
  seed → 同一 543,275 栋 building 集。不同 zone 数 = 同一建筑集的不同
  分区 → 网格目标对比才是"粒度敏感度"（spec v2 §3.1 (b)）。
- **管网自洽**：完整 compose 为每个分区重新生成 pipe candidates
  （13-zone 骨架的候选管道端点 zone id 与新分区不匹配，仅改 npz/gpkg
  的 zone_id 会产生孤立 zone——S4 调查结论，勿用该捷径）。
- **不覆盖现状**：输出 ``data/composed/city/cap_{cap}/``（独立目录），
  13-zone 的 ``data/composed/city/西安/`` 原样保留。

场景 id：``xian-{cap}-001``（xian-54-001 / xian-100-001），场景重生成
复用 ``scripts/regenerate_scenarios_s2.py`` 的核心函数（forge
MultiZoneBuilder + delta_p_pa 回填 + 读回校验），LP 校验走 IPM。

用法::

    # 两个 cap 串行（sbatch 全量；54 万点 OPTICS 分区 + LP 校验，数小时）
    uv run python scripts/s4_prepare_cap_scenarios.py

    # 只跑 54（调试/拆批）
    uv run python scripts/s4_prepare_cap_scenarios.py --caps 54
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# ``scripts/`` is not a package — make the project root importable.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# worktree 无 GBA——compose 时指向主 checkout（与现状 13-zone 同瓦片，
# 保证建筑集同源）。主 checkout 与 worktree 同仓（git worktree）。
_MAIN_CHECKOUT_GBA = "/home/ZWZ/ZWZ/CP-202611/data/external/gba"

# 输出目录（cap 标签，不覆盖 data/composed/city/西安/）。
_COMPOSED_ROOT = Path("data/composed/city")
# LP 校验超时（前置任务不受网格 1800s 预算约束——100-zone K=12 投资 LP
# IPM 可能 30-60 分钟）。
_VERIFY_TIMEOUT_S = 3600

_CITY = "西安"
_CAPS = (54, 100)
_SEED = 42  # 固定 seed → 确定性 compose（与默认 hash 无关的显式钉死）


def compose_cap(cap: int, out_dir: Path, gba_dir: Path) -> float:
    """composer compose 西安 --max-zones {cap} → cap 目录（subprocess）。

    ``--out-dir`` 必须是 ``cap_{cap}`` 目录本身——若传 composed 根目录，
    ``is_city_composed`` 会命中现有 西安 产物（seed-agnostic by city name）
    而 SKIP（S4 实测踩坑：compose 54 "done in 2.1s" 即此）。
    """
    t0 = time.perf_counter()
    subprocess.run(
        [
            sys.executable, "-m", "composer", "compose", _CITY,
            "--max-zones", str(cap),
            "--out-dir", str(out_dir),
            "--gba-dir", str(gba_dir),
            "--seed", str(_SEED),
        ],
        check=True,
        cwd=_PROJECT_ROOT,
    )
    return time.perf_counter() - t0


def regenerate_scenario(cap: int, cap_dir: Path, verify: bool) -> dict[str, Any]:
    """forge 重生成 xian-{cap}-001（复用 regenerate_scenarios_s2 核心）。"""
    from scripts.regenerate_scenarios_s2 import (
        _patch_solver_factory,
        _regenerate,
        _verify_lp,
    )

    scenario_id = f"xian-{cap}-001"
    t0 = time.perf_counter()
    # compose --out-dir 输出含 city 子目录（cap_54/西安/）——city_dir 必须指向
    # cap_dir/{city} 而非 cap_dir 本身（3430/3440 踩坑：ComposeOutput 找不到 meta）
    stat = _regenerate(_CITY, scenario_id, str(cap_dir / _CITY))
    print(
        f"  [{scenario_id}] zones={stat['zones']} pipes={stat['pipes']} "
        f"wall={stat['wall_s']}s",
        flush=True,
    )
    if stat["delta_p_pa_null_pipes"]:
        print(
            f"  [{scenario_id}] note: delta_p_pa null 管段: "
            f"{stat['delta_p_pa_null_pipes']}",
            flush=True,
        )
    if verify:
        _patch_solver_factory(threads=8)
        print(f"  [{scenario_id}] 投资 LP 校验（IPM, timeout={_VERIFY_TIMEOUT_S}s）...", flush=True)
        stat.update(_verify_lp(scenario_id, _VERIFY_TIMEOUT_S))
        print(
            f"  [{scenario_id}] LP status={stat['status']} "
            f"objective={stat.get('objective')} solve={stat.get('solver_time_s')}s",
            flush=True,
        )
    stat["wall_s"] = round(time.perf_counter() - t0, 1)
    stat["scenario_id"] = scenario_id
    return stat


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--caps", type=int, nargs="+", default=list(_CAPS),
        help="cap 列表（默认 54 100）",
    )
    parser.add_argument(
        "--composed-root", type=Path, default=_COMPOSED_ROOT,
        help="compose 输出根（默认 data/composed/city）",
    )
    parser.add_argument(
        "--gba-dir", type=Path, default=Path(_MAIN_CHECKOUT_GBA),
        help="GBA 数据目录（默认主 checkout 路径）",
    )
    parser.add_argument(
        "--skip-compose", action="store_true", help="跳过 compose（只重生成+校验）",
    )
    parser.add_argument(
        "--force-compose", action="store_true", help="强制重跑 compose（忽略已有产物）",
    )
    parser.add_argument(
        "--skip-verify", action="store_true", help="跳过投资 LP 校验",
    )
    args = parser.parse_args(argv)

    if not args.gba_dir.exists():
        print(f"FATAL: GBA dir not found: {args.gba_dir}", file=sys.stderr)
        return 2

    results: dict[str, Any] = {}
    for cap in args.caps:
        cap_dir = args.composed_root / f"cap_{cap}"
        city_dir = cap_dir / _CITY
        # compose 产物含 city 子目录（cap_54/西安/）——city_dir 存在即视为已 compose
        # （3430 后：compose 54 已完成，重跑自动跳过，避免 3.6h 重复计算）
        if city_dir.exists() and not args.force_compose:
            print(f"[{_CITY}] cap {cap} 已 compose（{city_dir}）——跳过 compose", flush=True)
            compose_s = 0.0
        elif not args.skip_compose:
            print(f"[{_CITY}] compose --max-zones {cap} -> {cap_dir}", flush=True)
            compose_s = compose_cap(cap, cap_dir, args.gba_dir)
            print(f"[{_CITY}] compose {cap} done in {compose_s:.1f}s", flush=True)
        else:
            if not city_dir.exists():
                print(f"FATAL: cap dir missing (--skip-compose): {city_dir}", file=sys.stderr)
                return 2
            compose_s = 0.0

        stat = regenerate_scenario(cap, cap_dir, verify=not args.skip_verify)
        stat["compose_s"] = round(compose_s, 1)
        results[f"xian-{cap}-001"] = stat
        print(json.dumps(stat, ensure_ascii=False, indent=2), flush=True)

    out = Path("data/derived/s4_calibration")
    out.mkdir(parents=True, exist_ok=True)
    (out / "cap_scenarios.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
