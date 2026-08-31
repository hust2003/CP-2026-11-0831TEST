#!/bin/bash
#SBATCH --job-name=l2-wuhan-op
#SBATCH --output=logs/l2_wuhan_full_year_%j.log
#SBATCH --error=logs/l2_wuhan_full_year_%j.log
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=08:00:00

# 层 2 时间扩展验收：wuhan-001（cooling_demand=true）供暖年全季运行 LP。
# 8h 墙钟（~6h 量级 + 高负载余量）；infeasible 快速失败；超时即停（partial）。
set -euo pipefail
cd /home/ZWZ/ZWZ/CP-202611/.claude/worktrees/feat-layer2-time

# worktree 裸 venv 无本地包——必须 PYTHONPATH=.（3549/3550 教训）
export PYTHONPATH=.
mkdir -p logs
uv run python scripts/run_wuhan_full_year_validation.py
