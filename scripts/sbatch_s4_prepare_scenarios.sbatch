#!/bin/bash
#SBATCH --job-name=s4_prepare_caps
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
# 内存：SLURM RealMemory 配置异常（RealMemory=1）无法满足 --mem——物理
# 内存由单作业独占兜底；OPTICS 54 万点峰值内存 ~30G 实测量级（S3）。
#SBATCH --time=08:00:00
#SBATCH --output=logs/s4_prepare_caps_%j.out
#SBATCH --error=logs/s4_prepare_caps_%j.err

# S4 前置 — xian 54/100-zone 场景生成（compose 重分区 + forge 重生成 + LP 校验）。
# 54 万点 OPTICS 分区 + 100-zone 投资 LP 校验都是长任务——用户 CLAUDE.md
# 硬约束走 sbatch。compose 用主 checkout GBA（worktree 无 gba 数据）保证
# 与现状 13-zone 同一建筑集。

echo "[$(date)] START s4 prepare cap scenarios (node $(hostname))"
mkdir -p logs data/derived/s4_calibration

uv run python scripts/s4_prepare_cap_scenarios.py --caps 54 100

echo "[$(date)] END (exit $?)"
