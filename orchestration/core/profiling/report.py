"""report 子命令——profiling JSON → Markdown 分层报告。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _tree_rows(
    node: dict[str, Any], prefix: str = "",
) -> list[tuple[str, int, float]]:
    rows: list[tuple[str, int, float]] = []
    for name, data in sorted(
        node.items(),
        key=lambda kv: -kv[1].get("elapsed_s", 0.0) if isinstance(kv[1], dict) else 0.0,
    ):
        # 非计时节点（如 runner 写的 mpc.p50/p95 扁平 dict）跳过——不污染耗时表
        if not isinstance(data, dict) or "elapsed_s" not in data:
            continue
        full = f"{prefix}{name}" if prefix else name
        rows.append((full, data.get("count", 0), data.get("elapsed_s", 0.0)))
        children = data.get("children", {})
        if children:
            rows.extend(_tree_rows(children, prefix=f"{full}."))
    return rows


def render_report(payload: dict[str, Any]) -> str:
    tree = payload.get("tree", {})
    total = sum(v.get("elapsed_s", 0.0) for v in tree.values())
    rows = _tree_rows(tree)

    lines: list[str] = []
    lines.append(f"# Profiling 报告——{payload.get('scenario', 'unknown')}")
    lines.append("")
    lines.append(f"- **status**: {payload.get('status')}")
    lines.append(f"- **threads**: {payload.get('threads')}")
    lines.append(f"- **总耗时**: {total:.1f}s")
    lines.append(f"- **meta**: {json.dumps(payload.get('meta', {}), ensure_ascii=False)}")
    lines.append("")

    lines.append("## 分层耗时")
    lines.append("")
    lines.append("| 节点 | count | elapsed_s | 占比 |")
    lines.append("|---|---|---|---|")
    for name, count, elapsed in rows:
        pct = f"{elapsed / total * 100:.1f}%" if total > 0 else "-"
        lines.append(f"| `{name}` | {count} | {elapsed:.2f} | {pct} |")
    lines.append("")

    if rows:
        top5 = sorted(rows, key=lambda r: -r[2])[:5]
        lines.append("## 最慢节点 TOP5")
        lines.append("")
        for i, (name, count, elapsed) in enumerate(top5, 1):
            lines.append(f"{i}. `{name}` — {elapsed:.2f}s（count={count}）")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", required=True, help="profiling JSON 文件")
    parser.add_argument("--out", default=None, help="Markdown 输出路径")
    args = parser.parse_args(argv)

    payload = json.loads(Path(args.json).read_text(encoding="utf-8"))
    md = render_report(payload)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
        print(f"written: {args.out}")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
