#!/bin/bash
#SBATCH --job-name=wuhan_op_fullseason
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=08:00:00
#SBATCH --output=logs/wuhan_op_fullseason_%A.out
#SBATCH --error=logs/wuhan_op_fullseason_%A.err

# wuhan op 全季重跑——C7 季节感知修复后（旧数字 4.96 亿含夏季错误舒适带）
# runner: scripts/run_wuhan_full_year_validation.py（供暖年装配 + cooling_demand
# + 舒适违规统计；solver_timeout 放宽 27000s，threads=8；输出
# data/derived/profiling/wuhan-001-layer2-full-year.json）
set -euo pipefail
# 注意：SLURM 将脚本复制到 /var/spool/slurm/ 执行，BASH_SOURCE 解析不可靠——
# 用官方 SLURM_SUBMIT_DIR（提交时目录）定位仓库根。
cd "${SLURM_SUBMIT_DIR}"
echo "[$(date)] START wuhan op full-season on $(hostname) submit_dir=${SLURM_SUBMIT_DIR}"
mkdir -p logs
PYTHONPATH=. uv run python scripts/run_wuhan_full_year_validation.py
echo "[$(date)] DONE"
