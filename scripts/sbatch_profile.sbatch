#!/bin/bash
#SBATCH --job-name=profile
#SBATCH --output=logs/profile_%A_%a.log
#SBATCH --error=logs/profile_%A_%a.log
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=02:00:00
#SBATCH --array=0-5

# 批量并行 profiling（吞吐预算场景）——sweep 参数对照请串行跑（测量精度口径）。
# 用法: SCENARIOS="xian-54-001 xian-100-001" sbatch scripts/sbatch_profile.sbatch
set -euo pipefail
cd /home/ZWZ/ZWZ/CP-202611

IFS=' ' read -r -a SCENARIO_ARR <<< "${SCENARIOS:-virtual-small-001}"
SCENARIO="${SCENARIO_ARR[$SLURM_ARRAY_TASK_ID]}"

# worktree 裸 venv 无本地包——必须 PYTHONPATH=.（3549/3550 教训）
export PYTHONPATH=.
mkdir -p logs data/derived/profiling
uv run python -m orchestration.core.profiling run \
    --scenario "$SCENARIO" \
    --threads 8 \
    --timeout 900 \
    --out "data/derived/profiling/${SCENARIO}.json"
