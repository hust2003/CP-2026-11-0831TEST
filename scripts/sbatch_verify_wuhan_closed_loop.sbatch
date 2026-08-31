#!/bin/bash
#SBATCH --job-name=verify_wuhan_cl
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/verify_wuhan_cl_%A.out
#SBATCH --error=logs/verify_wuhan_cl_%A.err

set -euo pipefail

# 2026-08-14 制冷闭环验收——仅 168h 闭环（投资解已由
# sbatch_verify_wuhan_calibration.sbatch 生成，C1b 制冷峰值约束后）：
# 判据 = 168/168 步 MPC LP optimal + T_indoor_cooling_mean 在舒适带内。
# 本次验证：初始 T 钉冷却设定点（2b24986）+ 蓄冷初始 SOC 注入（c51511c）。

cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

echo "[$(date)] 168h 制冷闭环验证（T 钉设定点 + 蓄冷预热）"
PYTHONPATH=. uv run --active python scripts/_diag_verify.py

echo "[$(date)] DONE"
