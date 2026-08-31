#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/b6_100zone_%A.out
#SBATCH --error=logs/b6_100zone_%A.err

# B6 100-zone 投资 LP 提速实验——4 组合（K×threads）。
# 等待 3460 网格完成后运行（避免 CPU 竞争污染计时）。
# 用法：sbatch scripts/sbatch_b6_100zone_speed.sbatch

echo "[$(date)] START B6 on $(hostname)"
mkdir -p logs

PYTHONPATH=. uv run python scripts/b6_100zone_speed.py

echo "[$(date)] DONE B6"
