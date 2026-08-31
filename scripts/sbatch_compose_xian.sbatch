#!/bin/bash
#SBATCH --job-name=compose_xian_gba
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
# 无时间限制：partition cpu MaxTime=UNLIMITED（OPTICS 分区是瓶颈，~86min）
#SBATCH --output=logs/compose_xian_%A.out
#SBATCH --error=logs/compose_xian_%A.err

# 2026-08-11 逐栋建筑热工参数（0.1.42）合入后的西安全量重 compose：
# 走 GBA 543k 栋路径（此前 worktree 验证仅 OSM 142k），--seed 42 确定性重建。
# --force 覆盖旧产出；预计 ~1.5h（OPTICS 86min 瓶颈）。

echo "[$(date)] START compose 西安 (GBA full)"
echo "Node: $(hostname), CPUs: $SLURM_CPUS_PER_TASK"

uv run python -m composer compose 西安 --force --seed 42

echo "[$(date)] END 西安 (exit $?)"
