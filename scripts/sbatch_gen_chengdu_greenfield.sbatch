#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=03:00:00
#SBATCH --output=logs/gen_chengdu_gf_%j.out
#SBATCH --error=logs/gen_chengdu_gf_%j.err

set -euo pipefail

# SLURM spool 陷阱：sbatch 脚本被复制到 /var/spool/slurm/ 执行，须 cd 回提交目录
cd "${SLURM_SUBMIT_DIR}"

# 成都 greenfield 场景 forge 生成（compose 3816 已完成，npz 已更新）+ 投资 LP 冒烟。
# --city 成都 自动取 7200s timeout（city 分档）；--greenfield 置空 legacy + southern_new 口径。
# 用法：sbatch scripts/sbatch_gen_chengdu_greenfield.sbatch

mkdir -p logs

PYTHONPATH=. uv run python scripts/gen_jinan_scenario.py --city 成都 --greenfield

echo "[$(date)] DONE chengdu-new-build-001"
