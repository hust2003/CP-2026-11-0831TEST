"""C2 — 投资 LP vs MILP 尺度律（N=5…50 扫描，N* 定位）。

在 ``virtual-sweep-{N}`` 场景族（Task 3 产物——固定 zones/负荷/管网，
只变热源数 N）上对比生产路径投资 LP 与 MILP 变体的求解时间，双对数拟合
LP 斜率 k 并定位 MILP 时间爆点 N*（首个 milp 超时档）。

用法::

    uv run python -m orchestration.experiments.scaling_law_invest --n 5 10 15 20 30 50
    # --dry-run 只打印计划：
    uv run python -m orchestration.experiments.scaling_law_invest --n 5 10 15 --dry-run

输出: ``data/derived/scaling_law_invest.json``::

    {
      "n_sweep": [5, ...],
      "rows": [{"n_sources": N, "lp_sec": ..., "milp_sec": ...,
                "lp_obj": ..., "milp_obj": ..., "gap_pct": ..., "status": ...,
                "caveat": "..." | 缺省}],
      "loglog_slope_lp": k, "n_star": N* 或 null,
      "fit_quality": {"r2": ..., "n_points": ..., "note": "..."}
    }

    status: "ok" | "milp_timeout" | "milp_infeasible" | "milp_error" | "lp_failed"
    caveat: 可选（2026-08-16 燃料路由修复后通常缺省；N≥15 历史退化观察
            以重跑实测复核）

MILP 侧二进制化方案（决策 + 理由，2026-08-13 实测驱动）
--------------------------------------------------------
生产投资模型是**纯 LP**（容量 x_new 连续、无启停变量）；模型内仅有的
二进制是 SOS2 定径排序 z（每新建管 17 个，``_pipe_cost`` 工厂）——而
``solver.py`` 的定径不动点（SLP）注释已揭示：二进制等价 B&B 在
virtual-small 上 100s 仍滞留根节点（根松弛 LP ~26s + 13.6% 结构 gap，
凹成本端点弦无法切割）。**直接把 SOS2 二进制当 MILP 求解 = 造出
不真实的"MILP 很慢"**（实测 N=5 即 60s 超时）——C2 口径必须与生产路径
（定径不动点 SLP）对齐，MILP 只承担真实存在的离散决策。备选方案实测
（N=5，60s 限时）：

1. **启停二进制化（empirical_gap 的 O8 模式）**：u[t,i,z] ∈ {0,1} +
   min-load 耦合——需 min-load 数据而 catalogue 无 must_run 源
   （``min_load_pct`` Param 不挂载，生产模型无此语义）；且全源启停
   288×N×4 二元变量在 N=5 即 60s 超时，"小场景跑通"前提破坏。**否决**。
2. **容量整数化（本方案）**：x_new[i,z] ∈ ℤ（设备离散容量，1 MW 粒度，
   LP 域单位）——容量按机组台数建设是规划问题的真实离散决策；LP 恰为
   MILP 的 **LP 松弛**（同约束集，仅容量域放宽）→ gap% 即真实整数间隙；
   整数数 = N×4 随 N 线性扩展。实测 N=5/10 分别 18s/32s 出解。**采纳**。

实现要点：

- **定径对齐生产路径**：MILP 的 SOS2 排序 z 固定到 LP 侧定径不动点收敛段
  （同生产路径口径）——两边的管成本口径一致，比较隔离在容量决策整数性
  上，不受凹成本 SOS2 伪 gap 干扰。
- **x_new 上界钳制（与生产上界取交集）**：``setub(min(ub, max(2×LP 容量,
  1)))`` MW——生产 LP 的 1e9 上界是松弛占位（虚拟场景无 max_capacity_mw
  override），整数域分支需要物理上界；但**不得翻倍有限 siting 上限、不得
  把 siting 钳零源（如 solar_max_mw=0）抬成 1 MW**——旧实现无条件
  ``setub(max(2×cap, 1))`` 破坏了"LP 为 MILP 同约束集松弛"前提。凸目标下
  MILP 最优容量不远离 LP 松弛（即使钳制切到理论最优，gap 只会高估——
  保守方向）。
- **mip_rel_gap=1e-3**（0.1% 证明容差，工程 MIP 实践）：实测 1e-4 在
  N=5 需 ~50s（会把 N* 压到 10 以下、模糊尺度律），1e-3 与 1e-2 耗时
  相同（18s）且目标同值。
- **N>9 克隆源经济参数注入（含燃料路由，2026-08-16 修复）**：Task 3 生成器
  注记克隆名（``{parent}_c{k}``）无 catalogue 经济参数（capex/燃料归零，
  仅 LP 规模用途）——实测免费克隆源使 N>9 档 LP 退化（目标 1e6 量级、管流
  归零、MILP 2.6s，时间曲线非单调）。C2 要消费 N 的规模效应——本脚本在
  config 层为克隆源注入父源 ``techno_economic.source_params``（capex/
  opex/efficiency/emission/ramp，不动场景 JSON）；``_base_model.py`` 的
  fuel_cost 路由（``_resolve_fuel_cost``，2026-08-16）对克隆名剥离 ``_c{k}``
  继承父源燃料价格（``_fuel_defaults`` 精确名优先，非克隆源行为零变化）。
  → N>9 档燃料成本口径恢复，LP/MILP 目标值重回经济性口径。2026-08-16
  重跑复核：历史 N≥15 退化观察（克隆源绕过 siting 上限 → 零管流、时间
  非单调）已消除——MILP 时间恢复单调、目标恢复经济性量级，rows 级
  ``caveat`` 注记整段移除（N=20/30/50 LP 目标相同为正确饱和行为：克隆源
  是父源经济副本，N=20 时最优源组合已达饱和，同构超集不改变 LP 最优值）。

LP 侧：``build_investment_model`` + ``solve``（生产默认 IPM + 定径不动点
SLP，``solver.py`` 并入）。LP 斜率取**全部** lp_sec 有效行（含 milp 超时
行）——LP 时间不依赖 MILP 状态，plan 骨架只取 "ok" 行会丢掉最大的 N 点
（偏离说明）。
"""

from __future__ import annotations

import argparse
import copy
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyomo.environ as pyo

from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.objectives import build_cost_objective
from thermanexus.optimization.solver import solve

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_MILP_TIMEOUT_S = 60.0
"""MILP 求解时限 [s]——超时记 milp_timeout（"不可行"口径，不阻塞 LP 侧）。"""

_LP_TIMEOUT_S = 600
"""LP 侧单档时限 [s]（生产路径含定径不动点 2-3 轮 LP）。"""

_MILP_REL_GAP = 1e-3
"""MILP 证明容差（0.1%——见模块 docstring 方案说明）。"""

_THREADS = 8
"""HiGHS 线程数——与 solver.py 生产默认（_IPM_THREADS=8）一致，公平对比。"""

_DERIVED = _PROJECT_ROOT / "data" / "derived"

_OPTIMAL_TCS = ("optimal", "globallyOptimal", "locallyOptimal")


def parse_timings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """行内补充 ``gap_pct = (milp_obj−lp_obj)/lp_obj×100``。

    ``milp_obj`` 为 None（超时/不可行）的行 gap_pct 记 None（原样保留）。
    """
    out: list[dict[str, Any]] = []
    for r in rows:
        gap: float | None = None
        if r.get("milp_obj") is not None and r.get("lp_obj"):
            gap = (r["milp_obj"] - r["lp_obj"]) / r["lp_obj"] * 100.0
        out.append({**r, "gap_pct": gap})
    return out


def fit_loglog_slope(
    xs: list[float], ys: list[float]
) -> tuple[float, float] | None:
    """双对数最小二乘斜率与 R²——``log(y) = k·log(x) + b``。

    Returns
    -------
    (k, r2) or None
        样本 < 2、长度不一致或存在 x, y ≤ 0 / 非有限值（零/负值无 log 定义
        域）时返回 None——调用方按"无拟合"处理，不产出 NaN。
    """
    x = np.asarray(xs, dtype=float)
    y = np.asarray(ys, dtype=float)
    if (
        x.size < 2
        or x.size != y.size
        or np.any(~np.isfinite(x))
        or np.any(~np.isfinite(y))
        or np.any(x <= 0.0)
        or np.any(y <= 0.0)
    ):
        return None
    lx = np.log(x)
    ly = np.log(y)
    k, b = np.polyfit(lx, ly, 1)
    ly_hat = k * lx + b
    ss_res = float(np.sum((ly - ly_hat) ** 2))
    ss_tot = float(np.sum((ly - np.mean(ly)) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0.0 else 1.0
    return float(k), r2


def _patch_clone_economics(config: Any) -> int:
    """为克隆源（``{parent}_c{k}``）注入父源 catalogue 经济参数（config 层）。

    Task 3 生成器注记：N>9 档克隆名无 catalogue 经济参数（capex/燃料归零，
    仅 LP 规模用途）——实测免费克隆源使 LP 退化（目标 1e6 量级、管流归零、
    MILP 时间非单调），破坏 C2 的 N-规模效应测量。此处按名称剥离 ``_c{k}``
    后缀找父源，深拷贝其 ``SourceParams`` 注入 ``techno_economic.source_params``
    ——不动场景 JSON，控制变量（热源数 N）不变，capex/opex/efficiency/
    emission/ramp 口径恢复父源语义。

    **燃料成本路由（2026-08-16 修复）**：``_base_model`` 的 fuel_cost 路由
    （``_resolve_fuel_cost``）对克隆名剥离 ``_c{k}`` 继承父源燃料价格——
    本函数注入 catalogue 经济参数后，燃料口径同步归位，不再失真。

    Returns
    -------
    int
        注入的克隆源数量（诊断用；无 catalogue 父源的未知源保持原样）。
    """
    te = getattr(config, "techno_economic", None)
    if te is None:
        return 0
    sp = te.source_params
    n = 0
    for sid in config.technologies.sources:
        if sid in sp:
            continue
        parent = sid.rsplit("_c", 1)[0]
        if parent in sp:
            sp[sid] = copy.deepcopy(sp[parent])
            n += 1
    return n


def _extract_segments(model: pyo.ConcreteModel) -> dict[str, dict[Any, int]]:
    """读取已求解（生产路径）模型的定径段选择——SOS2 排序 z 的收敛值。

    定径不动点收敛后 z 均被 fix 为 0/1 前缀；MILP 侧按同一段选择固定 z，
    使两边管成本口径一致（模块 docstring 方案说明）。
    """
    segments: dict[str, dict[Any, int]] = {}
    for comp in model.component_objects(pyo.Var, descend_into=True):
        if comp.name.startswith("_pipe_sos2_segment_"):
            segments[comp.name] = {
                k: round(float(v.value)) for k, v in comp.items()
            }
    return segments


def _milp_status_from_termination(tc: str) -> str:
    """Solver termination condition → MILP 行 status 口径。

    ``timeLimit`` / ``objectiveLimit`` / ``feasible``（有可行解但未证明
    最优）与其余非最优终止一律记超时（``milp_timeout``）——与模型求解器
    内联逻辑一致，独立成纯函数便于单测。
    """
    if tc in _OPTIMAL_TCS:
        return "ok"
    if tc == "infeasible":
        return "milp_infeasible"
    return "milp_timeout"


def _clamp_capacity_ub(v: pyo.Var, lp_capacity: float) -> None:
    """x_new 容量整数化上界钳制——与生产上界**取交集**（不无条件覆盖）。

    - ``v.ub == 0``（siting 钳零，如虚拟场景 solar_max_mw=0）：跳过，保持
      0——旧实现 ``setub(max(2×cap, 1))`` 把不可建源抬成 1 MW，破坏"LP 为
      MILP 同约束集松弛"前提；
    - 有限 ``v.ub``（siting 上限）：取 ``min(ub, max(2×cap, 1))``——不翻倍
      有限 siting 上限；
    - ``v.ub`` 为 None / 1e9 松弛占位：钳到 ``max(2×cap, 1)``（物理上界）。
    """
    ub = v.ub
    if ub is not None and ub <= 0.0:
        return  # siting 已钳零——保持 0
    cap_ub = max(2.0 * lp_capacity, 1.0)
    v.setub(min(ub, cap_ub) if ub is not None else cap_ub)


def _row_caveat(n_sources: int) -> str | None:
    """rows 级口径注记（可选字符串；schema 兼容占位，恒 None）。

    2026-08-16 克隆源燃料路由修复（``_base_model._resolve_fuel_cost`` 继承
    父源燃料价格）后全部档位无注记：N>9 燃料失真与 N≥15 实测退化（零管流、
    时间非单调）均已随修复消失——重跑实测 MILP 时间恢复单调
    （N=5→50: 17.95→67.69s，修复前 N=15 退化至 4.5s）、LP 目标值重回
    经济性量级（~13.5 亿 CNY，修复前 N≥15 全部 2.35 亿）。保留函数与
    ``caveat`` 字段（恒 null）维持输出 schema 稳定。
    """
    return None


def _solve_milp(
    config: Any,
    model_input: Any,
    segments: dict[str, dict[Any, int]],
    lp_capacities: dict[Any, float],
    timeout_s: float,
) -> tuple[str, float | None, float]:
    """MILP 变体：容量整数化（x_new ∈ ℤ）+ 定径对齐生产路径（z 固定）。

    返回 ``(status, obj, elapsed_s)``——status: "ok" | "milp_timeout" |
    "milp_infeasible" | "milp_error"（超时/不可行不阻塞调用方）。
    """
    model = build_investment_model(config, model_input)
    build_cost_objective(model, config)

    # 定径对齐生产路径：z 固定到 LP 不动点收敛段（见模块 docstring）。
    for comp in model.component_objects(pyo.Var, descend_into=True):
        if comp.name.startswith("_pipe_sos2_segment_"):
            for k, v in comp.items():
                v.fix(segments[comp.name][k])

    # 容量整数化：x_new ∈ ℤ，上界与生产上界取交集（siting 钳零源保持 0）。
    for idx, v in model.x_new.items():
        _clamp_capacity_ub(v, lp_capacities[idx])
        v.domain = pyo.Integers

    solver = pyo.SolverFactory("appsi_highs")
    solver.options["solver"] = "simplex"  # MIP 节点 LP 用 simplex（IPM 节点慢）
    solver.options["threads"] = _THREADS
    solver.options["mip_rel_gap"] = _MILP_REL_GAP
    t0 = time.perf_counter()
    try:
        result = solver.solve(model, timelimit=timeout_s, load_solutions=False)
    except Exception:
        return "milp_error", None, time.perf_counter() - t0
    elapsed = time.perf_counter() - t0
    status = _milp_status_from_termination(
        str(result.solver.termination_condition)
    )
    if status == "ok":
        try:
            model.solutions.load_from(result)
        except Exception:
            return "milp_error", None, elapsed
        return "ok", float(pyo.value(model.objective)), elapsed
    if status == "milp_infeasible":
        return "milp_infeasible", None, elapsed
    # timeLimit / objectiveLimit / feasible（有可行解但未证明最优）→ 超时口径
    return "milp_timeout", None, elapsed


def solve_one(
    n_sources: int,
    *,
    scenario_dir: Path | None = None,
    milp_timeout_s: float = _MILP_TIMEOUT_S,
    lp_timeout_s: int = _LP_TIMEOUT_S,
) -> dict[str, Any]:
    """单档：virtual-sweep-{N} 场景 → 生产路径投资 LP + MILP（容量整数化）。

    Parameters
    ----------
    n_sources : int
        热源数 N（场景 id ``virtual-sweep-{N}``）。
    scenario_dir : Path or None
        场景根目录（缺省 ``data/derived``）。
    milp_timeout_s : float
        MILP 时限（超时记 milp_timeout，不阻塞）。
    lp_timeout_s : int
        LP 侧时限（生产路径，含定径不动点）。

    Returns
    -------
    dict
        ``{"n_sources", "lp_sec", "milp_sec", "lp_obj", "milp_obj", "status",
        "caveat"}``——caveat 为历史口径注记（可选，None 时 JSON 序列化
        为 null，见 ``_row_caveat``）。
    """
    scenario_dir = scenario_dir or _DERIVED
    path = scenario_dir / f"virtual-sweep-{n_sources}" / "scenario.json"
    if not path.exists():
        # 回退：复用 Task 3 生成器就地生成（compose 产物已就绪时幂等）。
        # virtual_scenario_gen 留驻 scripts/（工具类）——已知耦合：依赖项目根在
        # sys.path（python -m 自根目录运行成立）
        from scripts.virtual_scenario_gen import generate, sweep_specs

        path = generate(sweep_specs([n_sources])[0], f"virtual-sweep-{n_sources}")

    pipeline = run_scenario_pipeline(f"virtual-sweep-{n_sources}", scenario_path=path)
    config, model_input = pipeline.config, pipeline.model_input
    n_patched = _patch_clone_economics(config)

    # -- LP 侧：生产路径（IPM + 定径不动点 SLP，solver.py） -------------------
    model = build_investment_model(config, model_input)
    result = solve(model, solver_timeout_s=lp_timeout_s)
    row: dict[str, Any] = {
        "n_sources": n_sources,
        "lp_sec": round(result.solver_time_s, 3),
        "milp_sec": None,
        "lp_obj": result.objective,
        "milp_obj": None,
        "status": "lp_failed",
        "caveat": _row_caveat(n_sources),
    }
    if result.status != "optimal":
        return row

    # -- MILP 侧：容量整数化（z 固定到 LP 定径段） -----------------------------
    segments = _extract_segments(model)
    lp_capacities = {idx: float(model.x_new[idx].value) for idx in model.x_new}
    status, milp_obj, milp_sec = _solve_milp(
        config, model_input, segments, lp_capacities, milp_timeout_s
    )
    row.update(
        status=status,
        lp_obj=result.objective,
        milp_obj=milp_obj,
        milp_sec=round(milp_sec, 3),
    )
    if n_patched:
        print(f"  [N={n_sources}] 注入 {n_patched} 个克隆源 catalogue 经济参数", flush=True)
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", nargs="+", type=int, default=[5, 10, 15, 20, 30, 50])
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不求解")
    parser.add_argument("--milp-timeout", type=float, default=_MILP_TIMEOUT_S)
    parser.add_argument("--lp-timeout", type=int, default=_LP_TIMEOUT_S)
    args = parser.parse_args()

    if args.dry_run:
        for n in args.n:
            print(f"sweep N={n}: LP (IPM+定径不动点) + MILP (容量整数化, "
                  f"timeout={args.milp_timeout:.0f}s)")
        return 0

    rows: list[dict[str, Any]] = []
    for n in args.n:
        print(f"solving N={n} ...", flush=True)
        rows.append(solve_one(
            n, milp_timeout_s=args.milp_timeout, lp_timeout_s=args.lp_timeout
        ))
    rows = parse_timings(rows)

    # LP 斜率：全部 lp_sec 有效行（含 milp 超时行——LP 时间与 MILP 状态无关）。
    lp_ok = [r for r in rows if r["status"] != "lp_failed"]
    lp_fit = (
        fit_loglog_slope([r["n_sources"] for r in lp_ok], [r["lp_sec"] for r in lp_ok])
        if len(lp_ok) >= 3
        else None
    )
    lp_slope = lp_fit[0] if lp_fit else None
    # N*：按 n_sources 升序取首个超时档（传参乱序不语义失真）。
    ordered = sorted(rows, key=lambda r: r["n_sources"])
    n_star = next(
        (r["n_sources"] for r in ordered if r["status"] == "milp_timeout"), None
    )
    fit_quality: dict[str, Any] = {
        "r2": lp_fit[1] if lp_fit else None,
        "n_points": len(lp_ok),
        "note": (
            "双对数最小二乘（log y = k·log x + b），样本为全部 LP 有效行（含 "
            "MILP 超时行）"
            if lp_fit is not None
            else "拟合不可用：有效 LP 行 < 3 或存在 x, y ≤ 0 / 非有限值"
        ),
    }

    out = {
        "n_sweep": args.n,
        "rows": rows,
        "loglog_slope_lp": lp_slope,
        "n_star": n_star,
        "fit_quality": fit_quality,
    }
    path = _DERIVED / "scaling_law_invest.json"
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")

    for r in rows:
        print(
            f"  N={r['n_sources']:>2}: LP {r['lp_sec']:>8.2f}s "
            f"obj={r['lp_obj'] or float('nan'):>15,.0f} | "
            f"MILP {r['milp_sec'] if r['milp_sec'] is not None else float('nan'):>8.2f}s "
            f"obj={r['milp_obj'] or float('nan'):>15,.0f} "
            f"gap={r['gap_pct'] if r['gap_pct'] is not None else float('nan'):>7.3f}% "
            f"{r['status']}",
            flush=True,
        )
    print(
        f"loglog_slope_lp={lp_slope}  r2={fit_quality['r2']}  "
        f"n_star={n_star}  (fit rows={fit_quality['n_points']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
