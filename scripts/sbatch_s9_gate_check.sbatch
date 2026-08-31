#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/s9_gate_%A.out
#SBATCH --error=logs/s9_gate_%A.err

# S9 排放门控复检——xian-54-001（legacy 既有源 + 既有管网 + ERA5）口径下
# 两个组合 × 7 点 ε 网格（K5，IPM threads=16，单 LP 超时 1200s）：
#   (a) base（原样场景，6 源全启用）→ 参考点
#   (b) biomass_boiler+electric_boiler（S9 旧口径零排放组合）→ 叙事存活检验
# 结果写入 data/composed/s9/xian-54-001-legacy-gate/（不覆盖 S9 §5 旧记录）。
# 用法：sbatch scripts/sbatch_s9_gate_check.sbatch

echo "[$(date)] START S9 gate-check on $(hostname)"
mkdir -p logs

PYTHONPATH=. uv run python scripts/s9_gate_check.py

echo "[$(date)] END S9 gate-check (exit $?)"
