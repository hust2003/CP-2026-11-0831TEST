"""S4 T1 — SLURM 标定实验网格：单格求解入口 + 12 格网格定义。

spec v2 §3.1 网格（12 格）：

- **xian：zone {13, 54, 100} × K {3, 5, 9} = 9 格**（13 = 现状场景
  xian-001；54 = S3 实际分区数，近似 spec 50 档（场景 id
  xian-54-001）；100 = composer --max-zones 100 分区）
- **virtual-small：K {3, 5, 9} = 3 格**（zone 固定 4）

**timeout 分档（S4 收口实证）**：13-zone/virtual-small 格保持
time_limit=1800s 预算钉死（首轮实测 19.9-171.9s，裕量充足）；54/100-zone
格投资 LP 实测 ≥4174s（cap 校验，K=12）——放宽到 7200s（sbatch 传
``--timeout 7200``，见 ``scripts/s1_calibration.sbatch``），并同步放宽
Hardy-Cross 阶段（HC 复用同场景 K=12 定径再解一次投资 LP）。

**分段语义调整（实施前更新授权 + 代码实证）**：spec 原"分段 {3,5,9}"指
SOS2 分段数（spec v1 标题），但 S1 实现后 SOS2 造价表固定 18 档
（``contracts.DN_MM``）且精确 SOS2 MIP 在 HiGHS 上不可行
（``pyo.SOSConstraint`` NotImplementedError；二进制等价 B&B 100s 滞留根
节点、13.6% 结构 gap）——生产求解路径为**定径不动点（SLP）LP**（2-3 轮，
``_solve_pipe_cost_fixed_point``）。不动点路径下 SOS2 表仅做精确计费（PWL
查表，每 P_new 管 18 δ + 17 z 变量，占模型变量 ~1%），分段数 {3,5,9} 不
改变 LP 规模 → 无时间-精度实验意义。故 N_seg 维度调整为**典型日聚类 K**
（{3,5,9}，默认 12）——``audit_aggregation_error`` 先例同维度，K×24 时间
步线性改变投资 LP 规模，是真实的时间-精度杠杆。报告记录此调整
（spec v2 §3.1 聚合误差口径 (a) 先例即该维度）。

每格输出（spec v2 §3.1）：求解时间**投资/操作/MPC 逐阶段单列**、目标值、
成本构成（管径 CAPEX/泵耗单列）、w_p 管径分布、**实际管段数 m**、Hardy-
Cross 验证层红绿，JSON 落盘 ``data/derived/s4_calibration/{label}.json``。

用法::

    # 网格定义（12 格）
    uv run python scripts/s1_calibration_grid.py --list

    # 单格求解（调试直跑：virtual-small 约 1-2 分钟；xian 走 sbatch）
    uv run python scripts/s1_calibration_grid.py --run virtual-small-001-k3 --timeout 600

    # sbatch 全网格（scripts/s1_calibration.sbatch，数组作业 0-11%2）
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

# ``scripts/`` is not a package — make the project root importable.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# HiGHS 预算钉死（spec v2 §3.2 P2）：小格 time_limit=1800s / 64GB；
# 54/100-zone 格经 sbatch 传 --timeout 7200（实测 ≥4174s，见模块 docstring）。
DEFAULT_TIMEOUT_S = 1800
# 大 zone（54/100）格的 solver timeout：投资 LP 实测 4174s（K=12 校验）
# 仍超时 → 网格放宽到 7200s（任务时间预算对应 sbatch --time=24:00:00）。
LARGE_ZONE_TIMEOUT_S = 7200
# 默认 JSON 落盘目录（gitignored 派生数据，不作答辩材料）。
DEFAULT_OUT_DIR = Path("data/derived/s4_calibration")

# MPC 阶段模拟步数（每步 LP 回退 ~0.5s；仅时间测量，非全季闭环）。
MPC_STEPS = 24


# ---------------------------------------------------------------------------
# 网格定义（spec v2 §3.1，12 格）
# ---------------------------------------------------------------------------

# (scenario_id, zone_expected, 说明) —— zone_expected 为场景就绪时核对值。
_SCENARIOS: list[tuple[str, int, str]] = [
    ("xian-001", 13, "现状场景（13 zone，S2 重生成）"),
    ("xian-54-001", 54, "S3 实际 54 zone 分区（≈ spec 50 档）"),
    ("xian-100-001", 100, "composer --max-zones 100 分区"),
    ("virtual-small-001", 4, "固定 4 zone fixture"),
]
_K_VALUES = (3, 5, 9)

GRID: list[dict[str, Any]] = [
    {
        "label": f"{scenario_id}-k{k}",
        "scenario_id": scenario_id,
        "zone_expected": zone_expected,
        "n_typical_days": k,
        "note": note,
    }
    for scenario_id, zone_expected, note in _SCENARIOS
    for k in _K_VALUES
]


def scenario_path(scenario_id: str) -> Path:
    return Path("data/derived") / scenario_id / "scenario.json"


# ---------------------------------------------------------------------------
# 阶段 1：投资 LP（K 典型日，手动管线——zone_count_sweep 先例）
# ---------------------------------------------------------------------------


def _invest_stage(
    scenario_id: str,
    n_typical_days: int,
    timeout_s: int = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """投资 LP：K 典型日切片 → build → solve（IPM + 定径不动点路径）。

    管线复刻 ``scripts/zone_count_sweep.py::run_investment_lp`` 前半段
    （weather → demand → K-medoids 聚类 → medoid 日切片 → assemble）。
    ``K = n_typical_days`` 是网格的"分段"维度（SOS2 分段数不可参数化，
    见模块 docstring）。返回求解时间/目标/成本构成/管径分布/m/zone 数。
    """
    import numpy as np

    from contracts import (
        ScenarioModel,
        load_techno_economic,
        scenario_to_config,
    )
    from thermanexus.data.clustering import select_typical_days
    from thermanexus.data.demand import generate_demand_profiles
    from thermanexus.data.pipeline import assemble_model_input
    from thermanexus.data.station_registry import station_to_latlon
    from thermanexus.data.weather import load_weather
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import (
        invested_pipe_diameters_mm,
        solve,
    )

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario not found: {path}")

    t0 = time.perf_counter()
    scenario = ScenarioModel.model_validate(
        json.loads(path.read_text(encoding="utf-8")),
    )
    config = scenario_to_config(
        scenario, techno_economic=load_techno_economic(),
    )
    n_zones = len(config.spatial.zones)
    lat, lon = station_to_latlon(config.meta.station_id) or (40.0, 116.0)

    weather = load_weather(
        lat=lat, lon=lon,
        year=getattr(config.temporal, "year", 2023),
        season_start=config.temporal.heating_season.start,
        season_end=config.temporal.heating_season.end,
    )
    demand_dict = generate_demand_profiles(
        zones=config.spatial.zones,
        T_out=weather.T_out,
        I_solar=weather.GHI,
        T_indoor=config.comfort.T_max,
    )
    n_timesteps = len(weather.T_out)
    n_days = n_timesteps // 24
    demand_2d = np.zeros((n_days, 24 * n_zones))
    for d in range(n_days):
        for z_idx, z in enumerate(config.spatial.zones):
            for h in range(24):
                t = d * 24 + h
                demand_2d[d, z_idx * 24 + h] = demand_dict.get((t, z.id), 0.0)

    cluster_result = select_typical_days(demand_2d, n_clusters=n_typical_days)
    medoid_indices, _ = cluster_result

    typical_timesteps: list[int] = []
    typical_demand: dict[tuple[int, str], float] = {}
    for day_idx in medoid_indices:
        for h in range(24):
            old_t = day_idx * 24 + h
            new_t = len(typical_timesteps)
            typical_timesteps.append(old_t)
            for z in config.spatial.zones:
                typical_demand[(new_t, z.id)] = demand_dict.get((old_t, z.id), 0.0)

    idx = np.array(typical_timesteps)
    from thermanexus.data.weather import WeatherData

    typical_weather = WeatherData(
        timestamps=[weather.timestamps[t] for t in typical_timesteps],
        T_out=weather.T_out[idx],
        GHI=weather.GHI[idx],
        DNI=None,
        DHI=None,
        relative_humidity=weather.relative_humidity[idx],
        wind_speed=weather.wind_speed[idx],
        ground_temp=weather.ground_temp[idx],
    )
    model_input = assemble_model_input(
        config, typical_weather, typical_demand, cluster_result,
    )
    t_pipeline = time.perf_counter() - t0

    t1 = time.perf_counter()
    model = build_investment_model(config, model_input)
    t_build = time.perf_counter() - t1

    t2 = time.perf_counter()
    result = solve(model, solver_timeout_s=timeout_s)
    t_solve_wall = time.perf_counter() - t2

    pipe_capex = result.pipe_capex_CNY
    pump_cost = result.pump_cost_CNY
    dn_mm = invested_pipe_diameters_mm(model)
    dn_distribution: dict[str, int] = {}
    for _, d in sorted(dn_mm.items()):
        key = f"{d:.0f}"
        dn_distribution[key] = dn_distribution.get(key, 0) + 1

    pipe_defs = getattr(model, "_pipe_defs", None)
    n_pipes = len(pipe_defs) if pipe_defs else len(list(getattr(model, "P", [])))

    return {
        "status": result.status,
        "objective": result.objective,
        "solver_time_s": result.solver_time_s,
        "wall_s": round(t_solve_wall, 2),
        "pipeline_s": round(t_pipeline, 2),
        "build_s": round(t_build, 2),
        "pipe_capex_cny": pipe_capex,
        "pump_cost_cny": pump_cost,
        "is_local_optimum": result.is_local_optimum,
        "zone_actual": n_zones,
        "n_pipes_m": n_pipes,
        "dn_distribution": dn_distribution,
        "typical_hours": len(typical_timesteps),
    }


# ---------------------------------------------------------------------------
# 阶段 2：操作 LP（全季 3648h 调度；投资定径经 in-memory 传递）
# ---------------------------------------------------------------------------


def _patch_solve_timeout(timeout_s: int) -> None:
    """进程内把 solve() 默认超时钉到预算（函数内 import 读模块属性）。"""

    import thermanexus.optimization.solver as solver_mod

    _orig = solver_mod.solve

    def _solve_with_timeout(*args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("solver_timeout_s", timeout_s)
        return _orig(*args, **kwargs)

    solver_mod.solve = _solve_with_timeout  # type: ignore[method-assign]


def _operation_stage(
    scenario_id: str,
    timeout_s: int = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """操作 LP：/operation 同路径（``run_operation_pipeline`` 全季调度）。

    返回 status/objective/solver_time_s/wall（键与 orchestration 返回对齐）。
    """
    from orchestration.core.planning import run_operation_pipeline

    _patch_solve_timeout(timeout_s)
    t0 = time.perf_counter()
    result = run_operation_pipeline(scenario_id)
    wall_s = time.perf_counter() - t0
    return {
        "status": result.get("status"),
        "objective": result.get("objective"),
        "solver_time_s": result.get("solver_time_s"),
        "wall_s": round(wall_s, 2),
        "season_hours": result.get("season_hours"),
    }


# ---------------------------------------------------------------------------
# 阶段 3：MPC（闭环小跑，仅时间测量；mode="lp" 无模型文件依赖）
# ---------------------------------------------------------------------------


def _mpc_stage(scenario_id: str, n_steps: int = MPC_STEPS) -> dict[str, Any]:
    """MPC 闭环 n_steps 步（LP 回退路径，/mpc 同路径）计时。"""
    from orchestration.api.routes.mpc import _run_mpc_pipeline

    t0 = time.perf_counter()
    try:
        result = _run_mpc_pipeline(scenario_id, n_steps=n_steps, mode="lp")
        status = "ok"
    except Exception as exc:  # noqa: BLE001 —— 网格健壮性：MPC 失败不拖垮整格
        status = f"error: {exc}"
        result = {}
    return {
        "status": status,
        "n_steps": n_steps,
        "wall_s": round(time.perf_counter() - t0, 2),
        "metrics": result.get("metrics") if isinstance(result, dict) else None,
    }


# ---------------------------------------------------------------------------
# 阶段 4：Hardy-Cross 水力后验（spec P1-3 验证层红绿）
# ---------------------------------------------------------------------------


def _hydraulic_check(
    scenario_id: str,
    timeout_s: int = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """定径管网 Hardy-Cross 校核（/hydraulic 同路径，红绿 = is_feasible）。

    HC 需再解一次投资 LP（同场景默认 K=12 定径）——54/100-zone 格经
    run_cell 透传大 zone timeout（7200s），小格保持 1800s 预算。
    """
    import pyomo.environ as pyo

    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import (
        invested_pipe_diameters_mm,
        solve,
    )
    from thermanexus.physics.network import (
        HydraulicInput,
        check_hydraulic_feasibility,
    )

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario not found: {path}")

    pipeline_result = run_scenario_pipeline(scenario_id=scenario_id, scenario_path=path)
    config = pipeline_result.config
    inv_model = build_investment_model(config, pipeline_result.model_input)
    inv_result = solve(inv_model, solver_timeout_s=timeout_s)
    if inv_result.status != "optimal":
        return {
            "is_feasible": None,
            "note": f"invest status={inv_result.status} — HC 未执行",
        }

    # 定径后管网：P_new 管径用投资解档位（P2-15 内存回填），P_old 用场景径。
    pipe_defs = getattr(inv_model, "_pipe_defs", None) or []
    invested_dn = invested_pipe_diameters_mm(inv_model)
    pipes = [
        pipe.model_copy(update={"diameter_mm": invested_dn[p]})
        if p in invested_dn
        else pipe
        for p, pipe in enumerate(pipe_defs)
    ]
    flows_mw: dict[int, float] = {}
    for p in inv_model.P:
        if p >= len(pipe_defs):
            continue
        if not hasattr(inv_model, "q_plus") or len(inv_model.T) == 0:
            flows_mw[p] = 0.0
            continue
        flows_mw[p] = max(
            (pyo.value(inv_model.q_plus[t, p]) or 0.0)
            + (pyo.value(inv_model.q_minus[t, p]) or 0.0)
            for t in inv_model.T
        )

    hyd_inp = HydraulicInput(
        pipes=pipes,
        flows_mw=flows_mw,
        supply_temp_c=config.network_params.supply_temp_C,
        return_temp_c=config.network_params.return_temp_C,
        pump_max_head_m=config.spatial.network.pump_max_head_m,
        pump_efficiency=config.spatial.network.pump_efficiency,
        heat_loss_coeff_w_per_mk=(
            config.network_params.heat_loss_coefficient_W_per_mK_default
        ),
    )
    report = check_hydraulic_feasibility(hyd_inp)
    return {
        "is_feasible": bool(report.is_feasible),
        "max_velocity_m_s": report.max_velocity_m_s,
        "min_node_pressure_bar": report.min_node_pressure_bar,
        "required_pump_head_bar": report.required_pump_head_bar,
        "iterations": report.iterations,
        "residual": report.residual,
        "n_violating_pipes": len(report.violating_pipes),
        "note": "invest 复用同场景默认 K=12 定径",
    }


# ---------------------------------------------------------------------------
# 单格运行器
# ---------------------------------------------------------------------------


def run_cell(
    cell: dict[str, Any],
    out_dir: Path = DEFAULT_OUT_DIR,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    *,
    skip_operation: bool = False,
    skip_mpc: bool = False,
) -> dict[str, Any]:
    """跑单格，返回结果 dict（并落盘 ``out_dir/{label}.json``）。"""
    label = cell.get("label") or f'{cell["scenario_id"]}-k{cell["n_typical_days"]}'
    scenario_id = cell["scenario_id"]
    k = cell["n_typical_days"]

    # 场景未就绪（如 54/100-zone 前置 compose 未完成）→ 记录 SKIPPED 不抛
    # 异常——数组作业 12 格全收口，前置完成后单独重跑跳过的格。
    if not scenario_path(scenario_id).exists():
        out: dict[str, Any] = {
            "cell": label,
            "scenario_id": scenario_id,
            "zone_expected": cell["zone_expected"],
            "zone_actual": None,
            "n_typical_days": k,
            "stage_times_s": {},
            "invest": {"status": "skipped"},
            "operation": {"status": "skipped"},
            "mpc": {"status": "skipped"},
            "hardy_cross": {"is_feasible": None},
            "notes": [f"scenario not found: {scenario_path(scenario_id)}"],
        }
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{label}.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return out

    invest = _invest_stage(scenario_id, k, timeout_s=timeout_s)
    operation = _operation_stage(scenario_id, timeout_s=timeout_s)
    mpc = _mpc_stage(scenario_id)
    hc = _hydraulic_check(scenario_id, timeout_s=timeout_s)

    if invest["status"] != "optimal":
        m = f"invest status={invest['status']}"
    elif operation["status"] not in ("ok", "optimal"):
        m = f"operation status={operation['status']}"
    else:
        m = None

    out: dict[str, Any] = {
        "cell": label,
        "scenario_id": scenario_id,
        "zone_expected": cell["zone_expected"],
        "zone_actual": invest["zone_actual"],
        "n_typical_days": k,
        "stage_times_s": {
            "invest": invest["wall_s"],
            "operation": operation.get("wall_s"),
            "mpc": mpc.get("wall_s"),
        },
        "invest": invest,
        "operation": operation,
        "mpc": mpc,
        "hardy_cross": hc,
        "notes": [m] if m else [],
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{label}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="打印 12 格定义")
    parser.add_argument("--run", metavar="LABEL", help="单格求解（如 xian-001-k3）")
    parser.add_argument(
        "--timeout", type=int, default=DEFAULT_TIMEOUT_S, help="HiGHS 时限秒",
    )
    parser.add_argument(
        "--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="JSON 落盘目录",
    )
    parser.add_argument(
        "--skip-operation", action="store_true", help="跳过操作 LP（调试）",
    )
    parser.add_argument(
        "--skip-mpc", action="store_true", help="跳过 MPC 阶段（调试）",
    )
    args = parser.parse_args(argv)

    if args.list:
        for cell in GRID:
            print(cell["label"])
        return 0

    if args.run:
        matches = [c for c in GRID if c["label"] == args.run]
        if not matches:
            print(f"unknown cell: {args.run}", file=sys.stderr)
            return 2
        result = run_cell(
            matches[0],
            out_dir=args.out_dir,
            timeout_s=args.timeout,
            skip_operation=args.skip_operation,
            skip_mpc=args.skip_mpc,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
