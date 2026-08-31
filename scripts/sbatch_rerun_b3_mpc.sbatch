#!/bin/bash
#SBATCH --job-name=b3_mpc_rerun
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-3
#SBATCH --time=02:00:00
#SBATCH --output=logs/b3_mpc_rerun_%A_%a.out
#SBATCH --error=logs/b3_mpc_rerun_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# NN 域内化重训后 4 城重跑（验证 TFT demand 目标 + encoder 修复效果）。
# --mode nn：仅跑 NN 模式（wuhan LP 已知 step-17 不可行，不需要重跑 LP）。
# sbatch_retrain_mpc_domain.sbatch 完成后手动提交此作业。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001 wuhan-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.mpc_mode_compare --city "${tier}" \
  --steps 48 --mode nn \
  --out "data/derived/mpc_compare_${tier}.json"
echo "[$(date)] DONE b3_mpc_rerun ${tier}"
