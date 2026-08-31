"""orchestration.core.profiling CLI 入口。

用法::

    uv run python -m orchestration.core.profiling run --scenario xian-54-001 --threads 8
    uv run python -m orchestration.core.profiling sweep --lp xian_inv.lp --presolve on,off
    uv run python -m orchestration.core.profiling report --json profile.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import cast

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="场景全链路采集")
    p_run.add_argument("--scenario", required=True)
    p_run.add_argument("--threads", type=int, default=8)
    p_run.add_argument("--with-operation", action="store_true")
    p_run.add_argument("--with-mpc", action="store_true")
    p_run.add_argument("--repeat", type=int, default=10)
    p_run.add_argument("--timeout", type=int, default=900)
    p_run.add_argument("--out", default=None)
    p_run.set_defaults(func=_cmd_run)

    p_sweep = sub.add_parser("sweep", help="HiGHS 参数扫掠")
    p_sweep.add_argument("--lp", default=None)
    p_sweep.add_argument("--scenario", default="virtual-small-001")
    p_sweep.add_argument("--presolve", default=None)
    p_sweep.add_argument("--threads", default=None)
    p_sweep.add_argument("--simplex-strategy", default=None)
    p_sweep.add_argument("--solver", default=None)
    p_sweep.add_argument("--timeout", type=int, default=600)
    p_sweep.add_argument("--out", default=None)
    p_sweep.set_defaults(func=_cmd_sweep)

    p_report = sub.add_parser("report", help="JSON → Markdown")
    p_report.add_argument("--json", required=True)
    p_report.add_argument("--out", default=None)
    p_report.set_defaults(func=_cmd_report)

    args = parser.parse_args()
    return cast(int, args.func(args))


def _cmd_run(args: argparse.Namespace) -> int:
    import json
    from pathlib import Path

    from orchestration.core.profiling.runner import run_profile

    payload = run_profile(
        args.scenario,
        threads=args.threads,
        with_operation=args.with_operation,
        with_mpc=args.with_mpc,
        repeat=args.repeat,
        timeout=args.timeout,
        out=Path(args.out) if args.out else None,
    )
    print(json.dumps(payload, indent=2))
    return 0


def _cmd_sweep(args: argparse.Namespace) -> int:
    from orchestration.core.profiling.sweep import main as sweep_main

    return sweep_main([
        *(("--lp", args.lp) if args.lp else ()),
        "--scenario", args.scenario,
        *(("--presolve", args.presolve) if args.presolve else ()),
        *(("--threads", args.threads) if args.threads else ()),
        *(("--simplex-strategy", args.simplex_strategy) if args.simplex_strategy else ()),
        *(("--solver", args.solver) if args.solver else ()),
        "--timeout", str(args.timeout),
        *(("--out", args.out) if args.out else ()),
    ])


def _cmd_report(args: argparse.Namespace) -> int:
    from orchestration.core.profiling.report import main as report_main

    return report_main(
        [f"--json={args.json}", *(("--out", args.out) if args.out else ())]
    )


if __name__ == "__main__":
    raise SystemExit(main())
