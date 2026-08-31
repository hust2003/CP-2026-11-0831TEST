#!/bin/bash
#SBATCH --job-name=xian13_peak_verify
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/xian13_peak_verify_%A.out
#SBATCH --error=logs/xian13_peak_verify_%A.err

# 13-zone K12 op 全季回归——峰值流量下限（I-1 治本）不破坏 13-zone 口径
# runner: scripts/run_xian13_full_season.py（solve_investment 统一入口 K12；
# 输出 data/derived/profiling/xian-13-001-full-season.json）
set -euo pipefail
# SLURM 将脚本复制到 /var/spool/slurm/ 执行，BASH_SOURCE 不可靠——用官方提交目录
cd "${SLURM_SUBMIT_DIR}"
echo "[$(date)] START xian13 peak-flow verify on $(hostname) submit_dir=${SLURM_SUBMIT_DIR}"
mkdir -p logs
PYTHONPATH=. uv run python scripts/run_xian13_full_season.py
echo "[$(date)] DONE"
