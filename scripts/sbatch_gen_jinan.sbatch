#!/bin/bash
#SBATCH --job-name=gen_jinan
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=02:00:00
#SBATCH --output=logs/gen_jinan_%j.out
#SBATCH --error=logs/gen_jinan_%j.err
set -e
cd "${SLURM_SUBMIT_DIR}"
# geopandas/pyogrio 在 composer/thermasim 组——worktree 默认 sync 缺组会
# ModuleNotFoundError（job 3810 实测）；--all-groups 幂等，已同步时零开销
uv sync --all-groups
# 济南 compose（7/31）早于 legacy 层特性（8/1）——缺既有资产，forge 场景
# 无 legacy 改造约束；先补 composer legacy 层（幂等，已存在即 SKIP），
# forge 构建器 _apply_legacy 自动注入 existing_sources（仿 xian-legacy 路径）
uv run python -m composer legacy 济南
uv run python scripts/gen_jinan_scenario.py
