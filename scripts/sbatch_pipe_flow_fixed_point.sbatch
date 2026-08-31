#!/bin/bash
#SBATCH --job-name=pipe_fixed_point
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=08:00:00
#SBATCH --output=logs/pipe_fixed_point_%A.out
#SBATCH --error=logs/pipe_fixed_point_%A.err

# 管径定径不动点迭代（spec 2026-08-11 §4 预案）——job 3739 实证峰值日
# 辅助 LP 漏流（op 全季 pipe_flow infeasible）：op 无 vel_cap 提流 →
# w_p 下限 → 重解投资 → 重跑 op，至多 3 迭代。
# runner: scripts/pipe_flow_fixed_point.py；输出 data/derived/pipe_flow_fixed_point.json
set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
echo "[$(date)] START pipe fixed-point on $(hostname) submit_dir=${SLURM_SUBMIT_DIR}"
mkdir -p logs
PYTHONPATH=. uv run python scripts/pipe_flow_fixed_point.py
echo "[$(date)] DONE"
