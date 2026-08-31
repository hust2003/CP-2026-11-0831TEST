"""实验统一入口：python -m orchestration.experiments <name> [args...]。

MODULES 覆盖全部 16 个实验模块（P0-P2 + P1-5 + 工具）。
注意：`--help` 被外层 argparse 截获显示本入口帮助；查模块帮助用
`python -m orchestration.experiments <name> -- --help`。
"""
import argparse
import importlib
import sys

MODULES = [
    "baseline_compare", "pareto_sweep", "carbon_sweep", "exergy_compare",
    "financial_compare", "screening_compare", "reuse_greenfield",
    "collect_results", "clustering_compare", "scaling_law_invest",
    "sensitivity_sweep", "mpc_mode_compare", "peak_design",
    "run_r1_end_to_end", "technology_screening", "traditional_scheme",
    "pipe_cost_calibration",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=MODULES, help="实验模块名")
    args, rest = parser.parse_known_args()
    mod = importlib.import_module(f"orchestration.experiments.{args.name}")
    sys.argv = [f"orchestration.experiments.{args.name}", *rest]
    return int(mod.main())


if __name__ == "__main__":
    raise SystemExit(main())
