#!/bin/bash
#SBATCH --job-name=capgrade_54
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/capacity_grade_54_%j.out
#SBATCH --error=logs/capacity_grade_54_%j.err

# 54-zone capacity 族修复验证（2026-08-09）：
# xian-54-001 K5 投资 LP（含高温级容量分级约束）+ op 全季——
# 验证 op 不再因 capacity 族 infeasible。

echo "[$(date)] START capacity-grade 54-zone verification"
echo "Node: $(hostname), CPUs: $SLURM_CPUS_PER_TASK, cwd: $(pwd)"

export PYTHONPATH=.

uv run python -c "
import json, time
import numpy as np
import pyomo.environ as pyo

from contracts import ScenarioModel, load_techno_economic, scenario_to_config
from thermanexus.data.pipeline import run_scenario_pipeline, assemble_model_input
from thermanexus.data.weather import load_weather
from thermanexus.data.demand import generate_demand_profiles
from thermanexus.optimization import build_investment_model, build_operation_model
from thermanexus.optimization.solver import solve

scenario = ScenarioModel.model_validate(json.load(open('data/derived/xian-54-001/scenario.json')))
te = load_techno_economic()
config = scenario_to_config(scenario, techno_economic=te)

# --- Investment LP (K5 typical days) ---
t0 = time.perf_counter()
result = run_scenario_pipeline('xian-54-001', n_typical_days=5)
mi_inv = result.model_input
assert mi_inv.peak_demand_high_mw is not None, 'peak_demand_high_mw 未注入'
print(f'[Pipeline] zones={mi_inv.n_zones} sources={mi_inv.n_sources} '
      f'timesteps={mi_inv.n_timesteps}')
print(f'[Pipeline] peak_mw 总={mi_inv.peak_demand_mw.sum():.1f} '
      f'高温级={mi_inv.peak_demand_high_mw.sum():.1f} '
      f'max_high_zone={mi_inv.peak_demand_high_mw.max():.1f} MW')

model_inv = build_investment_model(config, mi_inv)
assert hasattr(model_inv, 'peak_demand_high_grade'), '投资模型缺高温级分级约束'
high_targets = {z: float(model_inv.peak_demand_high_target[z]) for z in model_inv.Z}
print(f'[Investment] peak_demand_high_grade 约束存在, '
      f'总 target={sum(high_targets.values()):.1f} MW')

sol_inv = solve(model_inv, objective='cost', solver_timeout_s=3600, threads=16)
t_inv = time.perf_counter() - t0
obj_inv = (
    f'{sol_inv.objective/1e8:.2f}亿' if sol_inv.objective is not None else 'None'
)
print(f'[Investment LP] {t_inv:.1f}s, status={sol_inv.status}, obj={obj_inv}')
assert sol_inv.status in ('ok', 'optimal'), '投资 LP 非 optimal'

capacities = {i: {z: pyo.value(model_inv.x_new[i, z]) for z in model_inv.Z}
              for i in model_inv.I}
invested = {i: round(sum(capacities[i].values()), 1)
            for i in capacities if sum(capacities[i].values()) > 0.01}
print(f'[Investment] invested: {invested}')
# 高品位源容量 vs 高温级 target 校验
high_sources = [i for i in model_inv.I
                if pyo.value(model_inv.source_t_max[i])
                >= float(getattr(config, 'cascade_high_temp_threshold', 90.0))]
print(f'[Investment] 高品位源={high_sources}')
for z in model_inv.Z:
    high_cap = sum(pyo.value(model_inv.x_new[i, z]) for i in high_sources)
    if high_cap < high_targets[z] - 1e-6:
        raise AssertionError(f'zone {z}: 高品位容量 {high_cap:.1f} < target {high_targets[z]:.1f}')

# --- Operation LP (full season) ---
t0 = time.perf_counter()
weather = load_weather(lat=34.4, lon=108.7, year=2023,
                       season_start=config.temporal.heating_season.start,
                       season_end=config.temporal.heating_season.end)
demand_dict = generate_demand_profiles(zones=config.spatial.zones,
                                       T_out=weather.T_out,
                                       I_solar=weather.GHI,
                                       T_indoor=config.comfort.T_max)
mi_op = assemble_model_input(config, weather, demand_dict, cluster_result=None)
print(f'[Operation LP] timesteps={mi_op.n_timesteps} zones={mi_op.n_zones}')

model_op = build_operation_model(config, mi_op, capacities)
sol_op = solve(model_op, objective='cost', solver_timeout_s=7200, threads=16)
t_op = time.perf_counter() - t0
obj_op = (
    f'{sol_op.objective/1e8:.2f}亿' if sol_op.objective is not None else 'None'
)
print(f'[Operation LP] {t_op:.1f}s, status={sol_op.status}, obj={obj_op}')

if sol_op.status in ('ok', 'optimal'):
    total_dispatch = {i: 0.0 for i in model_op.I}
    for t in model_op.T:
        for i in model_op.I:
            for z in model_op.Z:
                total_dispatch[i] += pyo.value(model_op.x_out[t, i, z])
    total = sum(total_dispatch.values())
    print('[Dispatch share]')
    for i, v in sorted(total_dispatch.items(), key=lambda x: -x[1]):
        if v > 1:
            print(f'  {i}: {v/1e3:.1f} GWh ({v/total*100:.1f}%)')
    print(f'Total demand: {mi_op.demand.sum()/1e3:.1f} GWh')
    print('=== VERIFICATION PASSED ===')
else:
    print('=== VERIFICATION FAILED: op LP infeasible ===')
    raise SystemExit(1)
"

echo "[$(date)] END (exit $?)"
