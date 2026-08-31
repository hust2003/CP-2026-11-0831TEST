#!/bin/bash
#SBATCH --job-name=s6_storage_xian
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=03:30:00
#SBATCH --output=logs/s6_storage_%j.out
#SBATCH --error=logs/s6_storage_%j.err

# S6 seasonal storage — xian with/without storage Pareto + SOC trajectory
# validation (investment LP IPM ~250s/solve, operation LP ~28min, Pareto
# 2 variants x ~5 points).  Full job ~1.5-2h wall.

echo "[$(date)] START S6 storage comparison — Xi'an"
echo "Node: $(hostname), CPUs: $SLURM_CPUS_PER_TASK"
echo "WorkDir: $(pwd)"

# WorkDir = submission directory (SLURM default).  Do NOT cd via $0 —
# batch scripts run from the spool dir and $0 is an absolute spool path.
mkdir -p logs

uv run python scripts/s6-seasonal-storage-comparison.py \
    --scenario xian-001 \
    --n-points 5 \
    --solver-timeout-s 900 \
    --op-timeout-s 2400 \
    --out data/composed/s6-storage-xian.json

# Capacity-bound sensitivity (P2-2): does the 2000 MWh/zone catalogue cap
# bind the seasonal narrative?  Re-run the investment LP with 10x cap
# (only the investment solve — no pareto/op LP).
uv run python scripts/s6-seasonal-storage-comparison.py \
    --scenario xian-001 \
    --solver-timeout-s 600 \
    --cap-scale 10 \
    --skip-pareto \
    --skip-operation \
    --out data/composed/s6-storage-xian-cap10.json

echo "[$(date)] END (exit $?)"
