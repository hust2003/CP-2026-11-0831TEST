"""S2 T3: 4 城 + virtual-small 场景重生成（delta_p_pa 回填落盘 + LP 可行校验）。

背景（spec S2 §3.2）：``ScenarioBuilder.build()`` 已接回填钩子——重生成出的
scenario.json 每根 pipe 自动带 ``delta_p_pa``（初始管径 v_max 容量流量满流压降，
ΔT=30 K；不可算管段为 null）。本脚本重放 forge 管线重建 4 个城市场景：

- 重生成：``build_scenario_from_composer(..., builder=MultiZoneBuilder)`` →
  写 ``data/derived/{meta.id}/scenario.json``（与 API ``_save_scenario`` 同格式：
  ``model_dump_json(by_alias=True)`` + ``json.dumps(ensure_ascii=False, indent=2)``）
- 校验：读回 ``ScenarioModel.model_validate`` + 投资 LP 求解（``run_scenario_pipeline``
  → ``build_investment_model`` → ``solve``），断言 status ∈ {"ok", "optimal"}
- 对比：重生成前先快照旧场景 zones/pipes 数；不一致则报错退出（不强行继续）

分区口径：composer 现状态（S3 分区改造未做，计划允许的"现状分区先做一次"）。

求解加速（2026-08-06 profiling 结论，见 ``data/derived/README.md`` 维护记录）：
投资 LP 在 HiGHS dual simplex 下因退化病态慢（xian 单次 LP >15 min、
chengdu 1800s 超时，根因 = 1e9/1e8 系数尺度）；IPM 内点法已验证修复
（xian 1420s→248s），并已于 a32244c 并入 ``optimization/solver.py`` 生产
默认。本脚本 ``_patch_solver_factory`` 仍保留：IPM 注入现为冗余幂等，
**threads=8 注入承担限流作用**（4 worker × 8 线程，未 patch 时 HiGHS
线程数不受控），并钉死 worker 行为一致。

并行加速：4 城互相独立，默认 ``--workers 4`` 并行重生成+校验，总墙钟 ≈ 最慢单城。

用法::

    uv run python scripts/regenerate_scenarios_s2.py                 # 重生成 + IPM 校验（4 城并行）
    uv run python scripts/regenerate_scenarios_s2.py --skip-verify   # 只重生成不跑 LP
    uv run python scripts/regenerate_scenarios_s2.py --only-verify   # 只校验现有 JSON
    uv run python scripts/regenerate_scenarios_s2.py --city xian-001 # 单城
    uv run python scripts/regenerate_scenarios_s2.py --workers 1     # 串行（调试）
    uv run python scripts/regenerate_scenarios_s2.py --timeout 3600  # 放宽求解时限

数据位置：``data/composed`` 与 ``data/derived`` 为 gitignored 派生产物，worktree
内经 symlink 直写主 checkout（``data/derived/README.md`` 有维护记录）。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# (composer 目录名, 期望 scenario id, composer city_dir 覆盖)
# virtual-small-001 的 slug 已带 "-001"，构建器会追加成 "-001-001"——脚本回正为
# 规范 id "virtual-small-001"（旧场景 id，消费方路径约定依赖它）。
CITIES: list[tuple[str, str, str | None]] = [
    ("西安", "xian-001", None),
    ("成都", "chengdu-001", None),
    ("武汉", "wuhan-001", None),
    ("virtual-small-001", "virtual-small-001", "data/composed/virtual/virtual-small-001"),
]

# 求解时限放宽（xian 投资 LP 基线 ~342 s；chengdu 20 zone 量级更大）。
_DEFAULT_TIMEOUT_S = 1800

# 与旧场景对比：zones/pipes 数不一致视为 composer 数据变更，必须停下报告。
_OLD_COUNTS = {
    "xian-001": (54, 146),
    "chengdu-001": (20, 50),
    "wuhan-001": (47, 130),
    "virtual-small-001": (4, 6),
}


def _patch_solver_factory(threads: int = 8) -> None:
    """把 appsi_highs 默认求解器注入为 IPM（内点法）+ 有限线程。

    仅脚本进程内生效（thermanexus/optimization/solver.py 的 ``solve()`` 内部
    ``pyo.SolverFactory("appsi_highs")`` 拿到的是这里 patch 后的实例）。
    IPM 对退化 LP 远快于默认 dual simplex（profiling：xian iter0 129.8s
    kOptimal vs 默认 simplex >15min）；HiGHS 在 IPM 后自动做 simplex cleanup
    得基解（dual 提取不受影响）。
    """
    import pyomo.environ as pyo

    _orig_factory = pyo.SolverFactory

    def _factory(name: str, *args: Any, **kwargs: Any) -> Any:
        solver = _orig_factory(name, *args, **kwargs)
        if name == "appsi_highs":
            solver.options["solver"] = "ipm"
            solver.options["threads"] = max(1, threads)
        return solver

    pyo.SolverFactory = _factory  # type: ignore[method-assign]


def _derived_dir(scenario_id: str) -> Path:
    return Path("data/derived") / scenario_id


def _load_old_counts(scenario_id: str) -> tuple[int, int] | None:
    """读取旧 scenario.json 的 zones/pipes 数（重生成前快照）。"""
    path = _derived_dir(scenario_id) / "scenario.json"
    if not path.exists():
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    return len(doc["spatial"]["zones"]), len(doc["spatial"]["network"]["pipes"])


def _stat_from_model(model: Any) -> dict[str, Any]:
    pipes = model.spatial.network.pipes
    return {
        "wall_s": 0.0,
        "zones": len(model.spatial.zones),
        "pipes": len(pipes),
        "dn_distribution": dict(
            sorted((float(k), v) for k, v in Counter(p.diameter_mm for p in pipes).items())
        ),
        "delta_p_pa_nonnull": sum(1 for p in pipes if p.delta_p_pa is not None),
        "delta_p_pa_null_pipes": [(p.from_zone, p.to_zone) for p in pipes if p.delta_p_pa is None],
    }


def _regenerate(composer_city: str, scenario_id: str, city_dir: str | None) -> dict[str, Any]:
    """forge 管线重建场景并写盘，返回统计（构建本身走全量 Pydantic 校验）。"""
    from contracts.scenario import ScenarioModel
    from thermanexus.forge.scenario_builder import (
        MultiZoneBuilder,
        build_scenario_from_composer,
    )

    t0 = time.perf_counter()
    scenario = build_scenario_from_composer(
        composer_city,
        builder=MultiZoneBuilder,
        city_dir=city_dir,
    )
    if scenario.meta.id != scenario_id:
        # 仅 virtual-small-001 触发（slug 已带 "-001" → 构建器产出 "-001-001"）。
        print(f"  note: builder meta.id={scenario.meta.id!r} -> canonical {scenario_id!r}")
        scenario.meta.id = scenario_id

    path = _derived_dir(scenario_id) / "scenario.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(scenario.model_dump_json(by_alias=True))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    # 读回重新校验（模拟 API _load_scenario 路径）。
    ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))

    stat = _stat_from_model(scenario)
    stat["wall_s"] = round(time.perf_counter() - t0, 1)
    return stat


def _verify_lp(scenario_id: str, timeout_s: int) -> dict[str, Any]:
    """投资 LP 求解（/optimize 同路径，求解器经 _patch_solver_factory 注入 IPM）。"""
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    scenario_path = _derived_dir(scenario_id) / "scenario.json"
    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id=scenario_id, scenario_path=scenario_path)
    model = build_investment_model(pipeline.config, pipeline.model_input)
    result = solve(model, solver_timeout_s=timeout_s)
    return {
        "status": result.status,
        "objective": result.objective,
        "solver_time_s": round(result.solver_time_s, 2),
        "wall_time_s": round(time.perf_counter() - t0, 2),
    }


def _run_city(
    args: tuple[str, str, str | None, bool, int, int],
) -> dict[str, Any]:
    """单城流水线（可并行）：重生成或仅校验 + 可选投资 LP 校验。"""
    composer_city, scenario_id, city_dir, run_lp, timeout_s, threads = args
    # 旧快照必须在 _regenerate 写盘之前读取——否则读到的是刚写的新文件，
    # zones/pipes 对比恒等，guard 永不触发（S2 T3 review 修复）。
    old = _load_old_counts(scenario_id)
    if city_dir is None:
        stat = _regenerate(composer_city, scenario_id, None)
    else:
        stat = _regenerate(composer_city, scenario_id, city_dir)
    if old is not None and (old[0], old[1]) != (stat["zones"], stat["pipes"]):
        return {
            "id": scenario_id,
            "error": (
                f"zones/pipes 与旧场景不一致 old={old} "
                f"new=({stat['zones']},{stat['pipes']})——composer 数据可能变更，按计划要求停下报告"
            ),
        }
    if stat["delta_p_pa_null_pipes"]:
        print(
            f"  [{scenario_id}] note: delta_p_pa 为 null 的管段（不可算）: "
            f"{stat['delta_p_pa_null_pipes']}"
        )
    if len(stat["dn_distribution"]) == 1 and 300.0 in stat["dn_distribution"]:
        print(f"  [{scenario_id}] WARNING: 管径清一色 DN300（forge 兜底）——backlog #4 产物未保持")

    stat["id"] = scenario_id
    if not run_lp:
        return stat

    _patch_solver_factory(threads=threads)  # fork/spawn 后 worker 进程也需 IPM 注入
    print(f"  [{scenario_id}] 投资 LP 求解中（IPM）...", flush=True)
    stat.update(_verify_lp(scenario_id, timeout_s))
    return stat


def _verify_only(scenario_id: str) -> dict[str, Any]:
    """--only-verify：读回现有 JSON 做 model_validate + 统计（不写盘不跑 LP）。"""
    from contracts.scenario import ScenarioModel

    path = _derived_dir(scenario_id) / "scenario.json"
    if not path.exists():
        return {"id": scenario_id, "error": f"{path} 不存在（需先重生成）"}
    model = ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))
    stat = _stat_from_model(model)
    stat["id"] = scenario_id
    return stat


def _format_dn(dist: dict[float, int]) -> str:
    return ", ".join(f"DN{int(k)}×{v}" for k, v in dist.items())


def _print_table(rows: list[dict[str, Any]]) -> None:
    print("\n" + "=" * 120)
    header = (
        f"{'scenario':<18} {'zones':>6} {'pipes':>6} {'Δp非null':>8} "
        f"{'DN 分布':<46} {'LP status':<12} {'objective':>16} {'solver(s)':>10}"
    )
    print(header)
    print("-" * 120)
    for r in rows:
        obj = f"{r.get('objective'):,.0f}" if r.get("objective") is not None else "n/a"
        print(
            f"{r['id']:<18} {r.get('zones','-'):>6} {r.get('pipes','-'):>6} "
            f"{r.get('delta_p_pa_nonnull','-')}/{r.get('pipes','-')} "
            f"{r.get('dn_text', ''):<46} "
            f"{r.get('status', '-'):<12} {obj:>16} "
            f"{r.get('solver_time_s', 0):>10.2f}"
        )
    print("=" * 120 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", nargs="*", default=None, help="场景 id（默认 4 城）")
    parser.add_argument("--skip-verify", action="store_true", help="重生成后不跑投资 LP")
    parser.add_argument("--only-verify", action="store_true", help="只校验现有 JSON，不写盘")
    parser.add_argument(
        "--timeout", type=int, default=_DEFAULT_TIMEOUT_S, help="投资 LP 求解时限秒（默认 1800）"
    )
    parser.add_argument(
        "--workers", type=int, default=4, help="并行城市数（multiprocessing，默认 4）"
    )
    parser.add_argument(
        "--threads", type=int, default=8, help="HiGHS threads（IPM/cleanup，默认 8）"
    )
    args = parser.parse_args()

    selected = [item for item in CITIES if not args.city or item[1] in args.city]
    if not selected:
        parser.error(f"未知场景 id: {args.city}（可选 {[c[1] for c in CITIES]}）")

    run_lp = not args.skip_verify and not args.only_verify
    if run_lp:
        # 校验前注入 IPM（仅在主进程；multiprocessing worker 由 fork 继承 patch）
        _patch_solver_factory(threads=args.threads)

    rows: list[dict[str, Any]] = []
    if args.only_verify:
        for scenario_id in [item[1] for item in selected]:
            rows.append(_verify_only(scenario_id))
    elif args.workers > 1 and len(selected) > 1:
        run_args = [(*item, run_lp, args.timeout, args.threads) for item in selected]
        with Pool(args.workers) as pool:
            rows = pool.map(_run_city, run_args)
    else:
        for item in selected:
            rows.append(_run_city((*item, run_lp, args.timeout, args.threads)))

    # LP 非 optimal（不可行/超时/error）与流水线 error 同样视为失败——
    # 只打印不退出非零会让 CI/脚本消费者误判成功（S2 T3 review 修复）。
    failed = any("error" in r or r.get("status") not in (None, "ok", "optimal") for r in rows)
    for r in rows:
        r["dn_text"] = _format_dn(r.get("dn_distribution", {}))
    _print_table(rows)

    for r in rows:
        if "error" in r:
            print(f"ERROR [{r['id']}]: {r['error']}")
        elif r.get("status") not in (None, "ok", "optimal"):
            print(f"ERROR [{r['id']}]: LP status={r['status']}——投资 LP 不可行/超时")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
