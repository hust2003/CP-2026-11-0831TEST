#!/bin/bash
#SBATCH --job-name=b3_virtual_rerun
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-1
#SBATCH --time=01:00:00
#SBATCH --output=logs/b3_virtual_rerun_%A_%a.out
#SBATCH --error=logs/b3_virtual_rerun_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# A3 收尾：smallcity/south 档 mpc_compare 由修复前代码产出（speedup_x 落盘裸
# Infinity——非严格 JSON，TS 消费者会炸）——修复后代码重跑，--out 直落
# （nn_fallback=true → speedup_x 落盘 null）。
TIERS=(virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.mpc_mode_compare --city "${tier}" \
  --out "data/derived/mpc_compare_${tier}.json"
echo "[$(date)] DONE b3_virtual_rerun ${tier}"
