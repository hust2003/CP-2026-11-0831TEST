#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=02:00:00
#SBATCH --output=logs/xian54_fullseason_%j.out
#SBATCH --error=logs/xian54_fullseason_%j.err

set -euo pipefail

# SLURM spool 陷阱：sbatch 脚本被复制到 /var/spool/slurm/ 执行，须 cd 回提交目录
cd "${SLURM_SUBMIT_DIR}"

# 54-zone 全季运行 LP 验证（I-1 温度分级兜底后）——确认 R2/R3 阻塞解除。
# 输出覆盖 data/derived/profiling/xian-54-001-full-season.json（旧 8/11 infeasible 记录）。
# 用法：sbatch scripts/sbatch_xian54_fullseason_verify.sbatch

mkdir -p logs

PYTHONPATH=. uv run python scripts/run_xian54_full_season.py

echo "[$(date)] DONE xian54 full-season verify"
