#!/bin/bash
#SBATCH --job-name=sens_xian54
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-20
#SBATCH --time=02:30:00
#SBATCH --output=logs/sensitivity_xian54_%A_%a.out
#SBATCH --error=logs/sensitivity_xian54_%A_%a.err
set -e
cd "${SLURM_SUBMIT_DIR}"
# C6 敏感性 sweep xian-54-001 全量——21 job 并行（0 = 基线，1-20 = 扰动点），
# 每 job 一个扰动点：单次投资 LP ≥4174s，串行 21× ≈ 24.5h 不实用。
# 注意：set -e / cd 必须位于 #SBATCH 块之后（#SBATCH 指令需连续置于文件顶，
# 否则数组/分区等选项失效）。uv sync --all-groups 幂等守卫（worktree 默认
# sync 缺组会 ModuleNotFoundError）。数组完成后汇总：
#   uv run python -m orchestration.experiments.sensitivity_sweep --scenario xian-54-001 --merge-points
mkdir -p logs
uv sync --all-groups
uv run python -m orchestration.experiments.sensitivity_sweep \
    --scenario xian-54-001 --single-point-index "${SLURM_ARRAY_TASK_ID}"
