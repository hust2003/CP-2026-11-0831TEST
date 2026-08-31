#!/bin/bash
#SBATCH --job-name=gen_north_waste
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=02:00:00
#SBATCH --output=logs/gen_north_waste_%j.out
#SBATCH --error=logs/gen_north_waste_%j.err
set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# north-waste 档生成（2026-08-16）：赛题场景一点名技术（工业余热 + 跨季节储热）
# 同城同既有（medium 基座 5 zones / coal 300 + gas 200），差异 = 8 源
# (+industrial_waste_heat 100 MW/zone)、existing_first + allow_storage_investment、
# include_summer_periods（夏季充储）、pit_storage 容量覆盖 50 GWh/zone。
# --verify-lp：生成后投资 LP 冒烟（非 optimal 以非零退出失败）。
uv sync --all-groups
git rev-parse HEAD
git status --short | head -20
uv run python scripts/virtual_scenario_gen.py tier \
  --ids virtual-north-waste-001 --verify-lp --timeout 1800
echo "[$(date)] DONE gen_north_waste"
