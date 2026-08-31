"""方案评价 CLI 薄壳——调 orchestration.core.evaluation 产出 Markdown + JSON。

用法
----
    uv run python scripts/evaluate_plan.py virtual-small-001 [--k 12]
        [--with-closed-loop] [--closed-loop-steps 168] [--closed-loop-timeout 900]
        [--with-k-sweep] [--k-sweep 3,6,9]
        [--json-out data/derived/virtual-small-001/evaluation_virtual-small-001.json]
        [--md-out docs/demo/evaluation_virtual-small-001.md]

默认执行路径（时间预算）：pipeline → 投资 LP（K 默认 12）→ 操作 LP →
L1/L2/L3/L4 全算；L5（闭环实测）与 L6（多 K 扫描）为可选 flag，默认关闭。
输出：JSON（机器可读）+ Markdown 报告（指标表 + 判据）。

判据契约：每指标条目 = {"value", "criterion": {"level", "passed",
"reason"}}——见 thermanexus/analysis/evaluation.py 模块 docstring。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# ``scripts/`` is not a package — make the project root importable
# （与 scripts/zone_count_sweep.py 同款 bootstrap）。
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from orchestration.core.evaluation import run_evaluation_pipeline  # noqa: E402

_LAYER_TITLES = {
    "l1_technical": "L1 技术可行性",
    "l2_economic": "L2 经济性",
    "l3_environmental": "L3 环境性",
    "l4_engineering": "L4 工程合理性",
    "l5_dynamic": "L5 动态运行质量",
    "l6_aggregation": "L6 口径/聚合",
}

_LEVEL_LABELS = {"pass": "✅ 达标", "warn": "⚠️ 警告", "record": "📝 记录"}


def _fmt(value: Any) -> str:
    """值格式化——float 对齐有效数字，dict/list 压缩为 JSON。"""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, (int, str)):
        return str(value)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _flatten(node: Any, prefix: str = "") -> list[tuple[str, Any, Any]]:
    """展平指标树 → [(指标路径, value, criterion)]。"""
    rows: list[tuple[str, Any, Any]] = []
    if isinstance(node, dict):
        if set(node.keys()) == {"level", "passed", "reason"}:
            return rows  # criterion dict 本身不产出条目
        for key, value in node.items():
            child = f"{prefix}.{key}" if prefix else key
            if (
                isinstance(value, dict)
                and "criterion" in value
                and set(value["criterion"].keys()) == {"level", "passed", "reason"}
            ):
                rows.append((child, value.get("value"), value["criterion"]))
            else:
                rows.extend(_flatten(value, child))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            rows.extend(_flatten(value, f"{prefix}[{i}]"))
    return rows


def _render_markdown(result: dict[str, Any]) -> str:
    """评价结果 → Markdown 报告（指标表 + 判据 + 总览）。"""
    lines: list[str] = [
        f"# 方案评价报告 — {result['scenario_id']}",
        "",
        f"> 生成时间：{result['generated_at']}  ·  状态：`{result['status']}`",
        "",
        "## 配置",
        "",
        "| 项 | 值 |",
        "|----|----|",
    ]
    for key, value in result["configuration"].items():
        lines.append(f"| {key} | `{value}` |")
    summary = result["summary"]
    lines += [
        "",
        "## 总览",
        "",
        "| 达标 | 警告 | 记录 | 合计 |",
        "|------|------|------|------|",
        f"| {summary['pass']} | {summary['warn']} | {summary['record']} "
        f"| {summary['pass'] + summary['warn'] + summary['record']} |",
        "",
    ]
    for layer_key, title in _LAYER_TITLES.items():
        rows = _flatten(result["layers"][layer_key])
        lines += [
            f"## {title}",
            "",
            "| 指标 | 值 | 判据 | 说明 |",
            "|------|----|------|------|",
        ]
        if not rows:
            lines.append("| — | — | — | — |")
        for path, value, criterion in rows:
            lines.append(
                f"| `{path}` | {_fmt(value)} | "
                f"{_LEVEL_LABELS.get(criterion['level'], criterion['level'])} | "
                f"{criterion['reason']} |"
            )
        lines.append("")
    return "\n".join(lines)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="方案评价（L1-L6）——输出 Markdown + JSON",
    )
    parser.add_argument("scenario_id", help="场景 id（data/derived/{id}/scenario.json）")
    parser.add_argument("--k", type=int, default=12, help="投资 LP 典型日数（默认 12）")
    parser.add_argument(
        "--with-closed-loop", action="store_true",
        help="L5 闭环实测（时间预算保护，默认关闭）",
    )
    parser.add_argument(
        "--closed-loop-steps", type=int, default=168,
        help="闭环仿真步数（小时，默认 168）",
    )
    parser.add_argument(
        "--closed-loop-timeout", type=float, default=900.0,
        help="闭环时间预算 [s]（默认 900 = 15min，超时标记 not_measured）",
    )
    parser.add_argument(
        "--with-k-sweep", action="store_true",
        help="L6 多 K 扫描（参照 = 最大 K，默认关闭）",
    )
    parser.add_argument(
        "--k-sweep", type=str, default="3,6,9",
        help="扫描 K 档（逗号分隔，默认 3,6,9）",
    )
    parser.add_argument(
        "--json-out", type=str, default=None,
        help="JSON 输出路径（默认 data/derived/{id}/evaluation_{id}.json）",
    )
    parser.add_argument(
        "--md-out", type=str, default=None,
        help="Markdown 输出路径（默认 docs/demo/evaluation_{id}.md）",
    )
    parser.add_argument("--no-md", action="store_true", help="不写 Markdown")
    parser.add_argument("--no-json", action="store_true", help="不写 JSON")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    scenario_id = args.scenario_id
    k_sweep = tuple(int(v) for v in args.k_sweep.split(",") if v.strip())

    result = run_evaluation_pipeline(
        scenario_id,
        k=args.k,
        with_closed_loop=args.with_closed_loop,
        closed_loop_n_steps=args.closed_loop_steps,
        closed_loop_timeout_s=args.closed_loop_timeout,
        with_k_sweep=args.with_k_sweep,
        k_sweep_values=k_sweep,
    )

    json_path = args.json_out or f"data/derived/{scenario_id}/evaluation_{scenario_id}.json"
    md_path = args.md_out or f"docs/demo/evaluation_{scenario_id}.md"

    if not args.no_json:
        Path(json_path).parent.mkdir(parents=True, exist_ok=True)
        Path(json_path).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"JSON 已写入: {json_path}")

    if not args.no_md:
        Path(md_path).parent.mkdir(parents=True, exist_ok=True)
        Path(md_path).write_text(
            _render_markdown(result), encoding="utf-8"
        )
        print(f"Markdown 已写入: {md_path}")

    s = result["summary"]
    print(
        f"评价完成 [{scenario_id}] status={result['status']} "
        f"达标 {s['pass']} / 警告 {s['warn']} / 记录 {s['record']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
