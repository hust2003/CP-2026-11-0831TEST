#!/bin/bash
#SBATCH --job-name=zone_repartition_xian
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/zone_repartition_%j.out
#SBATCH --error=logs/zone_repartition_%j.err

# S3 T4 — 西安全量 54 万点重分区（用户 CLAUDE.md 硬约束：大规模计算走 sbatch；
# spec v2 §4.3 分区时间必填实测记录）。OPTICS 线程数由 _default_n_jobs()
# 从 SLURM_CPUS_PER_TASK=16 读取。

echo "[$(date)] START zone re-partition — Xi'an (full 543K)"
echo "Node: $(hostname), CPUs: $SLURM_CPUS_PER_TASK"

uv run python scripts/zone_repartition.py --city 西安 --full

echo "[$(date)] END (exit $?)"
