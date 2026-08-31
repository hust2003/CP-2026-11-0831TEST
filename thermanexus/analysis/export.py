"""仿真结果数据表导出——纯函数，零 Pyomo 依赖。

将优化/运行/Pareto 结果 dict 落盘为 CSV（表格交付物）+ JSON（全量数据）。
赛题硬交付物"仿真结果数据表"由此模块生成；消费方还包括 WP-6 的 API/CLI
导出入口。

每个函数同时写两个文件（同名 basename）::

    {out_dir}/{kind}_{scenario_id}.csv    # 表格（CSV）
    {out_dir}/{kind}_{scenario_id}.json   # 全量（JSON，含 CSV 之外的所有字段）

输入 dict 形状与 orchestration/core/planning 管线返回一致：

- ``export_investment_result`` —— ``orchestration.core.planning`` 的
  ``run_full_optimize_pipeline()`` 返回 dict（含 capacities/objective/
  total_emission_tco2/cost_breakdown/dispatch/demand 等字段）；
- ``export_operation_result`` —— ``orchestration.core.planning`` 的
  ``run_operation_pipeline()`` 返回 dict。**铁律：只做全季导出
  （season_hours，如 xian-001 为 3624h）；``orchestration/api/routes/validate.py``
  的 hourly 结果是 168h 验证窗口，不可作全季导出源。**
- ``export_pareto`` —— ``orchestration.core.planning`` 的 ``run_pareto_pipeline()``
  返回的 ``points`` 列表（dict），或 ``optimization/pareto.py`` 的
  ``run_epsilon_constraint()`` 返回的 ``list[SolveResult]``（读
  ``dual_values`` 保留键 ``_cost``/``_emission``/``_capacities``/
  ``_renewable_share``/``_lcoh``）。

数值一律写原始浮点（``str(float)`` 最短往返表示），不做舍入，
保证 CSV 与 JSON 数值一致。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


def _write_json(path: Path, payload: dict[str, Any] | list[Any]) -> None:
    """Dump payload as UTF-8 JSON with a ``default=str`` fallback.

    ``default=str`` 兜底非 JSON 原生类型（如 numpy 标量），保证导出
    函数在真实管线输出上不因类型问题中断。
    """
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, default=str)


def export_investment_result(
    scenario_id: str,
    result: dict[str, Any],
    out_dir: Path,
) -> Path:
    """Export the investment LP result to CSV + JSON.

    CSV 为容量表（``[source, zone, capacity_mw]``，取自 ``capacities``
    {source: {zone: MW}}）；JSON 为结果 dict 全量（objective、
    total_emission_tco2、cost_breakdown、dispatch、demand、flows 等）。

    Parameters
    ----------
    scenario_id : str
        Scenario identifier（用于文件名 ``investment_{scenario_id}.csv``）。
    result : dict
        ``run_full_optimize_pipeline()`` 返回的扁平 dict。关键字段：
        ``capacities`` {src: {zone: MW}}、``objective``、``solver_time_s``、
        ``cost_breakdown``、``total_emission_tco2``、``lcoh_cny_per_mwh``、
        ``renewable_share``、``dispatch`` {src: {zone: [t]}}、
        ``demand`` [zone][t]、``zone_ids``、``timestep_labels``、``flows``。
    out_dir : Path
        输出目录（自动 ``mkdir(parents=True)``）。

    Returns
    -------
    Path
        CSV 文件路径（JSON 为同 basename 的 ``.json``）。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"investment_{scenario_id}.csv"
    json_path = out_dir / f"investment_{scenario_id}.json"

    capacities = result.get("capacities", {})
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["source", "zone", "capacity_mw"])
        for src, zones in capacities.items():
            for zone, cap in zones.items():
                writer.writerow([src, zone, float(cap)])

    _write_json(json_path, result)
    return csv_path


def export_operation_result(
    scenario_id: str,
    op_result: dict[str, Any],
    out_dir: Path,
) -> Path:
    """Export the full-season operation LP result to CSV + JSON.

    CSV 为逐时表（每小时一行，共 ``season_hours`` 行）：:

        [t, source1..sourceN, supply_mw, demand_mw, balance_mw]

    - ``t``：时序索引（0..season_hours-1）；
    - ``source*``：各源逐时出力列——仅当 ``supply_by_source`` 的值为
      逐时序列（``list[float]``，长度 season_hours）时输出；
    - ``supply_mw``：逐时总供热量。优先取 ``hourly_supply`` 键；缺省按
      恒等式 ``supply = demand + balance`` 精确构造；
    - ``demand_mw``：逐时总需求（``demand`` 矩阵 [zone][t] 按 t 求和）；
    - ``balance_mw``：``hourly_balance``（供-需差，含损耗/储能）。

    口径说明：当前 ``run_operation_pipeline()`` 返回的
    ``supply_by_source`` 是**全季合计标量**（{source: 全季 MWh}，见
    ``orchestration.core.planning.run_operation_pipeline`` 与
    ``OperationResult`` schema），不含逐时源级序列——因此真实全季导出中
    源级逐时列不出现，逐时总供热量由 ``supply_mw = demand_mw + balance_mw``
    恒等式构造。本函数同时兼容逐时序列输入（值为 list 时输出源列），供带
    模型访问的调用方使用。JSON 为结果 dict 全量。

    **铁律**：本函数只接受全季结果（``run_operation_pipeline()`` 返回，
    ``season_hours`` 为采暖季小时数，如 xian-001 为 3624）。validate 端点的
    hourly 结果是 168h 验证窗口，不可作全季导出源。

    Parameters
    ----------
    scenario_id : str
        Scenario identifier（用于文件名 ``operation_{scenario_id}.csv``）。
    op_result : dict
        ``run_operation_pipeline()`` 返回的扁平 dict。关键字段：
        ``season_hours``、``hourly_balance`` [t]、``demand`` [zone][t]、
        ``supply_by_source``（标量合计或逐时序列）、``demand_by_zone``、
        ``total_supply_mwh``、``total_demand_mwh``、``zone_ids``、
        ``timestep_labels``、``flows``、``comfort_violation_hours``。
    out_dir : Path
        输出目录（自动 ``mkdir(parents=True)``）。

    Returns
    -------
    Path
        CSV 文件路径（JSON 为同 basename 的 ``.json``）。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"operation_{scenario_id}.csv"
    json_path = out_dir / f"operation_{scenario_id}.json"

    hourly_balance = op_result.get("hourly_balance", [])
    n_t = len(hourly_balance)
    if "season_hours" in op_result:
        n_t = int(op_result["season_hours"])

    # Hourly demand [MW]: demand 矩阵 [zone][t] 按 t 求和
    demand_matrix = op_result.get("demand", [])
    hourly_demand = [
        sum(float(row[t]) for row in demand_matrix if t < len(row))
        for t in range(n_t)
    ]

    # Hourly total supply [MW]: 优先显式字段，缺省用恒等式 supply = demand + balance
    hourly_supply = op_result.get("hourly_supply")
    if hourly_supply is None:
        hourly_supply = [
            hourly_demand[t] + float(hourly_balance[t])
            for t in range(n_t)
        ]

    # 逐时序列形式的 supply_by_source → 每源一列；标量合计 → 不输出源列
    source_ids: list[str] = []
    source_series: dict[str, list[float]] = {}
    for src, val in op_result.get("supply_by_source", {}).items():
        if isinstance(val, (list, tuple)):
            source_ids.append(str(src))
            source_series[str(src)] = [float(v) for v in val]

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["t", *source_ids, "supply_mw", "demand_mw", "balance_mw"])
        for t in range(n_t):
            row: list[float] = [float(t)]
            for src in source_ids:
                series = source_series[src]
                row.append(series[t] if t < len(series) else 0.0)
            row.extend([
                float(hourly_supply[t]),
                float(hourly_demand[t]),
                float(hourly_balance[t]) if t < len(hourly_balance) else 0.0,
            ])
            writer.writerow(row)

    _write_json(json_path, op_result)
    return csv_path


def _normalize_pareto_point(point: Any) -> dict[str, Any]:
    """Normalize a Pareto point to the route shape flat dict.

    兼容两种输入：``run_pareto_pipeline()["points"]`` 的 dict，或
    ``run_epsilon_constraint()`` 的 ``SolveResult``（读 ``dual_values``
    保留键 ``_cost``/``_emission``/``_capacities``/``_renewable_share``/
    ``_lcoh``）。
    """
    if isinstance(point, dict):
        cost_raw = point.get("cost_cny", point.get("_cost", 0.0))
        emission_raw = point.get("emission_tco2", point.get("_emission", 0.0))
        ren_share_raw = point.get(
            "renewable_share", point.get("_renewable_share", 0.0)
        )
        lcoh_raw = point.get("lcoh_cny_per_mwh", point.get("_lcoh", 0.0))
        return {
            "cost_cny": float(cost_raw) if cost_raw is not None else 0.0,
            "emission_tco2": float(emission_raw) if emission_raw is not None else 0.0,
            "capacities": point.get("capacities", point.get("_capacities", {})),
            "renewable_share": float(ren_share_raw) if ren_share_raw is not None else 0.0,
            "lcoh_cny_per_mwh": float(lcoh_raw) if lcoh_raw is not None else 0.0,
        }
    duals = dict(getattr(point, "dual_values", None) or {})
    objective = getattr(point, "objective", None)
    return {
        "cost_cny": float(duals.get("_cost", objective or 0.0)),
        "emission_tco2": float(duals.get("_emission", 0.0)),
        "capacities": duals.get("_capacities", {}),
        "renewable_share": float(duals.get("_renewable_share", 0.0)),
        "lcoh_cny_per_mwh": float(duals.get("_lcoh", 0.0)),
    }


def export_pareto(
    scenario_id: str,
    pareto_points: list[Any],
    out_dir: Path,
) -> Path:
    """Export the Pareto frontier to CSV + JSON.

    CSV 为两列逐点表（``[cost_cny, emission_tco2]``，成本 CNY / 排放 tCO₂）；
    JSON 为 ``{"scenario_id": ..., "points": [{cost_cny, emission_tco2,
    capacities, renewable_share, lcoh_cny_per_mwh}, ...]}``。

    Parameters
    ----------
    scenario_id : str
        Scenario identifier（用于文件名 ``pareto_{scenario_id}.csv``）。
    pareto_points : list
        前沿点列表。兼容 ``run_pareto_pipeline()["points"]`` 的 dict
        （键 cost_cny/emission_tco2/capacities/renewable_share/
        lcoh_cny_per_mwh），或 ``run_epsilon_constraint()`` 的
        ``list[SolveResult]``。空列表导出仅含表头的 CSV。
    out_dir : Path
        输出目录（自动 ``mkdir(parents=True)``）。

    Returns
    -------
    Path
        CSV 文件路径（JSON 为同 basename 的 ``.json``）。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"pareto_{scenario_id}.csv"
    json_path = out_dir / f"pareto_{scenario_id}.json"

    points = [_normalize_pareto_point(pt) for pt in pareto_points]

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["cost_cny", "emission_tco2"])
        for pt in points:
            writer.writerow([pt["cost_cny"], pt["emission_tco2"]])

    _write_json(json_path, {"scenario_id": scenario_id, "points": points})
    return csv_path


def export_all(
    scenario_id: str,
    results: dict[str, Any],
    out_dir: Path,
) -> list[Path]:
    """Export investment + operation + pareto results in one call.

    Parameters
    ----------
    scenario_id : str
        Scenario identifier。
    results : dict
        键为 ``"investment"``（``run_full_optimize_pipeline()`` dict）、
        ``"operation"``（``run_operation_pipeline()`` dict）、
        ``"pareto"``（点列表）。缺失的键跳过。
    out_dir : Path
        输出目录。

    Returns
    -------
    list[Path]
        实际生成的 CSV 文件路径列表（顺序与输入键一致）。
    """
    paths: list[Path] = []
    if "investment" in results:
        paths.append(export_investment_result(scenario_id, results["investment"], out_dir))
    if "operation" in results:
        paths.append(export_operation_result(scenario_id, results["operation"], out_dir))
    if "pareto" in results:
        paths.append(export_pareto(scenario_id, results["pareto"], out_dir))
    return paths
