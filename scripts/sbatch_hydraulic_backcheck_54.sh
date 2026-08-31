#!/bin/bash
#SBATCH --job-name=hc_backcheck_54
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/hydraulic_backcheck_54_%j.out
#SBATCH --error=logs/hydraulic_backcheck_54_%j.err

# 54-zone 水力后验口径修复复验（2026-08-09，审查 2026-08-08 §2.2）：
# 投资定径 → 包络/快照两次后验——期望 velocity_high=0（I-1 根治保持）、
# 负压消除（快照态）、残差可复现（归一化 + 环路确定性）。

echo "[$(date)] START hydraulic backcheck 54-zone"
echo "Node: $(hostname), CPUs: $SLURM_CPUS_PER_TASK, cwd: $(pwd)"
mkdir -p logs

export PYTHONPATH=.

uv run python -c "
import json, time
from collections import Counter

import pyomo.environ as pyo

from contracts import load_techno_economic, scenario_to_config
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization import build_investment_model
from thermanexus.optimization.solver import solve
from thermanexus.physics.network import HydraulicInput, check_hydraulic_feasibility
from orchestration.api.routes.hydraulic import (
    _extract_pipe_flows,
    _extract_peak_hour_snapshot,
    _envelope_node_imbalance,
    _merge_hydraulic_reports,
)

# --- 投资 LP（K5 典型日，threads=16）---
t0 = time.perf_counter()
result = run_scenario_pipeline('xian-54-001', n_typical_days=5)
mi = result.model_input
config = result.config
print(f'[Pipeline] zones={mi.n_zones} sources={mi.n_sources} timesteps={mi.n_timesteps}')

model_inv = build_investment_model(config, mi)
sol_inv = solve(model_inv, objective='cost', solver_timeout_s=3600, threads=16)
print(f'[Investment LP] {time.perf_counter()-t0:.1f}s, status={sol_inv.status}')
assert sol_inv.status in ('ok', 'optimal'), '投资 LP 非 optimal'

# --- 双口径流量提取 ---
pipes = list(getattr(model_inv, '_pipe_defs', None) or [])
flows_mw = _extract_pipe_flows(model_inv)
snapshot_mw = _extract_peak_hour_snapshot(model_inv)
max_imb, total_mw = _envelope_node_imbalance(model_inv)
print(f'[Flows] pipes={len(pipes)} envelope_total={sum(flows_mw.values()):.0f} MW '
      f'snapshot_total={sum(abs(v) for v in snapshot_mw.values()):.0f} MW '
      f'node_net_shift={max_imb:.1f}/{total_mw:.0f} MW ({max_imb/max(total_mw,1e-9)*100:.1f}%)')

def _check(flows):
    inp = HydraulicInput(
        pipes=pipes, flows_mw=flows,
        supply_temp_c=config.network_params.supply_temp_C,
        return_temp_c=config.network_params.return_temp_C,
        pump_max_head_m=config.spatial.network.pump_max_head_m,
        pump_efficiency=config.spatial.network.pump_efficiency,
        heat_loss_coeff_w_per_mk=config.network_params.heat_loss_coefficient_W_per_mK_default,
    )
    return check_hydraulic_feasibility(inp)

# 可复现性：同模型同输入连跑两次（环路确定性修复后应完全一致）
env_r = _check(flows_mw)
env_r2 = _check(flows_mw)
assert (env_r.iterations, env_r.residual_kg_s) == (env_r2.iterations, env_r2.residual_kg_s), '包络平差不可复现!'
snap_r = _check(snapshot_mw)
report = _merge_hydraulic_reports(env_r, snap_r, max_imbalance_mw=max_imb, total_flow_mw=total_mw)

for tag, r in [('envelope', env_r), ('snapshot', snap_r), ('merged', report)]:
    types = Counter(v.violation_type for v in r.violating_pipes)
    print(f'[{tag}] feasible={r.is_feasible} vel_max={r.max_velocity_m_s:.3f} m/s '
          f'min_p={r.min_node_pressure_bar:.3f} bar head={r.required_pump_head_bar:.3f} bar '
          f'iter={r.iterations} residual={r.residual:.3e} residual_kg_s={r.residual_kg_s:.3e} '
          f'scale={r.flow_scale_kg_s:.1f} kg/s violations={dict(types)}')

vh = [v for v in report.violating_pipes if v.violation_type == 'velocity_high']
vl = [v for v in report.violating_pipes if v.violation_type == 'velocity_low']
print(f'[Result] velocity_high={len(vh)} velocity_low={len(vl)} (info)')
print(f'[Result] min_p_snapshot={snap_r.min_node_pressure_bar:.3f} bar '
      f'(envelope 口径 {env_r.min_node_pressure_bar:.3f} bar)')
for n in report.notes:
    print(f'[Note] {n}')

print('=== VERIFICATION DONE ===')
"
echo "[$(date)] END (exit $?)"
