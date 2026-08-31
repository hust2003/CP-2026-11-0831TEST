#!/bin/bash
#SBATCH --job-name=xian54_peak_verify
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/xian54_peak_verify_%A.out
#SBATCH --error=logs/xian54_peak_verify_%A.err

# 54-zone op 全季验收——峰值流量下限（I-1 治本）后重跑（修复前 job 3730 infeasible）
# runner: scripts/run_xian54_full_season.py（solve_investment 统一入口：典型日 +
# 峰值日辅助 LP + w_p 下限重解；INV_TIMEOUT_S=3600, OP_TIMEOUT_S=14000, threads=16；
# 输出 data/derived/profiling/xian-54-001-full-season.json）
set -euo pipefail
# 注意：SLURM 将脚本复制到 /var/spool/slurm/ 执行，BASH_SOURCE 解析不可靠——
# 用官方 SLURM_SUBMIT_DIR（提交时目录）定位仓库根。
cd "${SLURM_SUBMIT_DIR}"
echo "[$(date)] START xian54 peak-flow verify on $(hostname) submit_dir=${SLURM_SUBMIT_DIR}"
mkdir -p logs
PYTHONPATH=. uv run python scripts/run_xian54_full_season.py
echo "[$(date)] DONE"
