#!/bin/bash
#SBATCH --job-name=b4_figures
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=00:30:00
#SBATCH --output=logs/b4_figures_%A.out
#SBATCH --error=logs/b4_figures_%A.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# 批次 4 统一出图：虚拟档自适应的 7 幅 S2 图；fig_capacity_compare 等
# 硬编码真实城市 tuple 的图不在 --only 列表内（本作业不生成，与 main() 的
# SKIP 分支无关——SKIP 仅在目标图自身数据缺失时触发）。
# 注意必须逐档串行（不用数组作业）：三档共享同一正本路径
# docs/deliverables/figures/fig_*.png，main() 先写正本再 copy 到 --out-dir；
# 数组成员并发写正本会互踩（savefig 截断+重写交错）撕裂 PNG，副本继承损坏
# ——2026-08-16 实证 fig_typical_days 4 处文件全部损坏、north/south 同 md5。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
uv sync --all-groups
for tier in "${TIERS[@]}"; do
  uv run python scripts/make_deliverable_figures.py --scenario "${tier}" \
    --out-dir "docs/deliverables/figures/${tier}" \
    --only fig_cold_snap fig_typical_days fig_load_duration fig_soc_comfort \
           fig_sankey fig_stress_heatmap fig_pareto_mac
done
