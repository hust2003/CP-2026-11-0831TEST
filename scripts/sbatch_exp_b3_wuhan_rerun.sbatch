#!/bin/bash
#SBATCH --job-name=b3_wuhan_rerun
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=02:00:00
#SBATCH --output=logs/b3_wuhan_rerun_%j.out
#SBATCH --error=logs/b3_wuhan_rerun_%j.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# A1（任务 9 质量审查交接）：wuhan-001 档用修复后代码重跑——既有
# mpc_compare_wuhan-001.json 由修复前代码产出（退化：cost 0、violations
# 1985）。--out 直落（A2 竞态消除，不再写根目录 mpc_compare.json）。
uv sync --all-groups
uv run python -m orchestration.experiments.mpc_mode_compare --city wuhan-001 \
  --out "data/derived/mpc_compare_wuhan-001.json"
echo "[$(date)] DONE b3_wuhan_rerun"
