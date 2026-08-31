#!/bin/bash
#SBATCH --job-name=b2_materialize
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_materialize_%j.out
#SBATCH --error=logs/b2_materialize_%j.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# MPC 依赖物化：run_r1_end_to_end 不写 results/investment_{id}.json——
# 缺文件时 MPC 闭环惰性自解投资 LP（口径漂移，spec §5 注）。stage_investment
# 落盘 results/investment_{id}.json（sbatch_verify_wuhan_calibration 同款）。
uv sync --all-groups
uv run python - <<'EOF'
from pathlib import Path
from orchestration.core.pipeline import stage_investment

for sid in ("virtual-north-001", "virtual-smallcity-001", "virtual-south-001"):
    stage = stage_investment(sid, Path(f"data/derived/{sid}/scenario.json"))
    print(sid, stage.status, stage.message or "")
    if stage.status != "ok":
        raise SystemExit(f"{sid} investment stage failed: {stage.message}")
EOF
echo "[$(date)] DONE b2_materialize"
