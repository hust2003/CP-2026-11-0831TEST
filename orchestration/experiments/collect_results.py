"""实验汇总层（方案 B 补偿，spec §6）——扫描 experiments/ + 既有产物。

输出:
    - data/derived/experiments/experiments_summary.json
      —— 10 实验 × 3 档 × 关键指标总表（机器可读）
    - data/derived/experiments/report_tables/{章节}.md
      —— 按报告章节组织的 Markdown 表格

章节映射（spec §6 内置）：P0-2→聚类选型；P0-3→定容方法；P0-4→求解范式；
P0-1→端到端方案；P1-1→MPC 加速；P1-2→灵敏度；P1-3→调度基准；P1-4→能质匹配。

数据源:
    - experiments/{exp}_{sid}/result.json + meta.json（新脚本统一契约）
    - 既有脚本产物（不迁移格式）：clustering_compare_{sid}.json、
      sensitivity_tornado_{sid}.json、scaling_law_invest.json、
      mpc_compare_{city}.json（批次 3 每城拷贝）、
      data/derived/{sid}/ 下 S2 契约（operation_result / pareto_front / …）

用法::

    uv run python -m orchestration.experiments.collect_results
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_DERIVED = _PROJECT_ROOT / "data" / "derived"
_EXPERIMENTS = _DERIVED / "experiments"
_TIERS = ("virtual-north-001", "virtual-smallcity-001", "virtual-south-001")

_CHAPTER_MAP = {
    "P0-2": "P0-2-聚类选型",
    "P0-3": "P0-3-定容方法",
    "P0-4": "P0-4-求解范式",
    "P0-1": "P0-1-端到端方案",
    "P1-1": "P1-1-MPC加速",
    "P1-2": "P1-2-灵敏度",
    "P1-3": "P1-3-调度基准",
    "P1-4": "P1-4-能质匹配",
}


def collect_experiment_results(exp_root: Path) -> list[dict[str, Any]]:
    """扫描 ``{exp_root}/{exp}_{sid}/result.json`` + meta.json → 记录列表。

    缺 meta.json 的记录 ``meta=None`` 标注（不丢 result）。目录名非
    ``{exp}_{sid}`` 双段式（无下划线）跳过。
    """
    out: list[dict[str, Any]] = []
    if not exp_root.is_dir():
        return out
    for d in sorted(exp_root.iterdir()):
        if not d.is_dir():
            continue
        name = d.name
        # 目录名严格 {exp}_{sid} 双段式（sid 内无下划线）；多段名跳过
        if name.count("_") != 1:
            continue
        dir_exp, sid = name.split("_", 1)
        rp = d / "result.json"
        if not rp.is_file():
            continue
        try:
            result = json.loads(rp.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            # SLURM 作业被杀等导致的截断 result.json——跳过并告警，不崩整个汇总
            print(f"warn: 跳过损坏的 {rp}（{e}）", file=sys.stderr)
            continue
        out.append({
            # result.experiment 优先（规范 id 如 "P1-3"）；目录前缀（"baseline"）
            # 仅兜底——chapter_tables 按实验 id 匹配，前缀会静默丢章节
            "experiment": result.get("experiment", dir_exp),
            "scenario_id": sid,
            "dir": str(d),
            "result": result,
            "meta": (json.loads((d / "meta.json").read_text(encoding="utf-8"))
                     if (d / "meta.json").is_file() else None),
        })
    return out


def load_legacy_outputs(derived: Path, tiers: list[str]) -> dict[str, Any]:
    """既有脚本产物 → {键: 内容}（缺失键跳过，消费方 get() 兜底）。"""
    out: dict[str, Any] = {}

    def _load(key: str, path: Path) -> None:
        if path.is_file():
            out[key] = json.loads(path.read_text(encoding="utf-8"))

    _load("clustering", derived / "clustering_compare.json")
    _load("scaling_law", derived / "scaling_law_invest.json")
    for tier in tiers:
        _load(f"clustering_{tier}",
              derived / f"clustering_compare_{tier}.json")
        _load(f"tornado_{tier}",
              derived / f"sensitivity_tornado_{tier}.json")
        # S2 契约文件名（run_r1_end_to_end.py / make_deliverable_figures.py 生产者口径）；
        # 无生产者的 pareto.json / operation.json 不读。pareto_front.json 单独显式加载。
        for exp in ("operation_result", "typical_days", "energy_flow", "duals"):
            _load(f"{exp}_{tier}", derived / tier / f"{exp}.json")
        _load(f"pareto_front_{tier}", derived / tier / "pareto_front.json")
    for city in tiers + ["wuhan-001"]:
        _load(f"mpc_{city}", derived / f"mpc_compare_{city}.json")
    return out


def merge_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """记录 → 汇总 dict：按 (experiment, scenario_id) 保序合并，含 n_experiments。"""
    seen: set[tuple[str, str]] = set()
    merged: list[dict[str, Any]] = []
    for rec in records:
        key = (rec["experiment"], rec["scenario_id"])
        if key in seen:
            continue
        seen.add(key)
        merged.append(rec)
    return {"n_experiments": len(merged), "experiments": merged}


def _md_table(headers: list[str], rows: list[list[str]]) -> str:
    """Markdown 管道表格（表头 + 分隔行 + 数据行；单元格转义 ``|``）。"""
    h = "| " + " | ".join(headers) + " |"
    sep = "| " + " | ".join(["---"] * len(headers)) + " |"
    lines = [h, sep]
    lines += ["| " + " | ".join(str(v).replace("|", "\\|") for v in r) + " |"
              for r in rows]
    return "\n".join(lines) + "\n"


def _p03_row(rec: dict[str, Any]) -> list[str]:
    """P0-3 表格行——``knee`` 合法为 None（前沿 <2 点生产者形状），or {} 兜底空单元格。"""
    result = rec["result"]
    knee = result.get("knee") or {}
    return [rec["scenario_id"], str(result.get("n_frontier", "")),
            str(knee.get("cost", "")), str(knee.get("emission", ""))]


def _p14_row(rec: dict[str, Any]) -> list[str]:
    """P1-4 表格行——``exergy``/``investment`` 缺省或 None 均兜底（or {} 防御）。"""
    result = rec["result"]
    exergy = result.get("exergy") or {}
    on = exergy.get("on") or {}
    off = exergy.get("off") or {}
    return [rec["scenario_id"],
            f"{result.get('investment', {}).get('cost_inc_pct', '')}%",
            str(on.get("eta_ex", "")), str(off.get("eta_ex", "")),
            str(on.get("high_grade_share", "")),
            str(off.get("high_grade_share", ""))]


def chapter_tables(summary: dict[str, Any]) -> dict[str, str]:
    """汇总 → {章节文件名: markdown}。覆盖 P0-1..P1-4 八章节；数据缺失章节跳过。"""
    by_exp: dict[str, list[dict[str, Any]]] = {}
    for rec in summary.get("experiments", []):
        by_exp.setdefault(rec["experiment"], []).append(rec)

    tables: dict[str, str] = {}

    def _emit(exp: str, headers: list[str], rows: list[list[str]]) -> None:
        chapter = _CHAPTER_MAP.get(exp)
        if chapter and rows:
            tables[f"{chapter}.md"] = _md_table(headers, rows)

    for exp, recs in by_exp.items():
        if exp == "P0-3":
            _emit(exp, ["scenario", "n_frontier", "knee_cost_cny",
                        "knee_emission_tco2"],
                  [_p03_row(r) for r in recs])
        elif exp == "P1-3":
            _emit(exp, ["scenario", "cost_gap_pct", "emission_gap_pct",
                        "baseline_violations"],
                  [[r["scenario_id"], f"{r['result'].get('cost_gap_pct', '')}%",
                    f"{r['result'].get('emission_gap_pct', '')}%",
                    str(r["result"].get("baseline_violations", ""))]
                   for r in recs])
        elif exp == "P1-4":
            _emit(exp, ["scenario", "cost_inc_pct", "eta_ex_on", "eta_ex_off",
                        "high_grade_share_on", "high_grade_share_off"],
                  [_p14_row(r) for r in recs])
        # P0-1/P0-2/P0-4/P1-1/P1-2 表格在批次 1-3 产物就绪后于任务 9 补充
        # （本节先落核心三章——扩展时照 _md_table 模式追加 _emit 分支）。
    return tables


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=_EXPERIMENTS)
    args = parser.parse_args()

    records = collect_experiment_results(args.out)
    legacy = load_legacy_outputs(_DERIVED, list(_TIERS))
    summary = merge_summary(records)
    summary["legacy"] = legacy

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "experiments_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    tables = chapter_tables(summary)
    report_dir = args.out / "report_tables"
    report_dir.mkdir(parents=True, exist_ok=True)
    for name, md in tables.items():
        (report_dir / name).write_text(md, encoding="utf-8")
    print(
        f"summary: {summary['n_experiments']} experiments → "
        f"{args.out / 'experiments_summary.json'}; tables: {sorted(tables)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
