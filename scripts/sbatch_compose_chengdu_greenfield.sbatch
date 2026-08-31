#!/bin/bash
#SBATCH --job-name=compose_cd_greenfield
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/compose_cd_greenfield_%j.out
#SBATCH --error=logs/compose_cd_greenfield_%j.err
set -e
cd "${SLURM_SUBMIT_DIR}"
# geopandas/pyogrio/sklearn 在 composer 依赖组——worktree 默认 sync 缺组会
# ModuleNotFoundError（job 3810 实测）；--all-groups 幂等，已同步时零开销
uv sync --all-groups
# 成都 compose 重跑（--force）：812K 栋 OPTICS 是瓶颈 ~3-4h
# （scripts/sbatch_compose_v2.sh 注释实测；既有产出 8/4 的 npz 缺逐栋热工
# 数组 design_heat_load_kW/dhw_avg_load_kW/persons——8/10-11 新列，必须刷新）。
#
# greenfield 口径：compose 无 greenfield flag（spec §6 待决 4 回退路径）——
# 既有资产由独立 legacy 层（composer legacy 写 *_legacy_meta.json）注入，
# 本作业【不】跑 composer legacy，成都产出保持零既有资产；
# 场景层 greenfield（meta.city_type/配置层 city_type/口径标注）由
# scripts/gen_jinan_scenario.py --greenfield 在 forge 时处理。
uv run python -m composer compose 成都 --force
echo "[$(date)] END compose 成都 (exit $?)"
