#!/bin/bash
#SBATCH --job-name=operation_lp_xian
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=02:00:00
#SBATCH --output=logs/operation_lp_%j.out
#SBATCH --error=logs/operation_lp_%j.err

# Full-season operation LP for Xi'an — validates investment-LP capacities
# against the complete ~3648h chronology (no typical-day clustering).

echo "[$(date)] START operation LP — Xi'an"
echo "Node: $(hostname), CPUs: $SLURM_CPUS_PER_TASK"

uv run python -c "
import json, time
from contracts import ScenarioModel, load_techno_economic, scenario_to_config
from thermanexus.data.pipeline import run_scenario_pipeline, assemble_model_input
from thermanexus.data.weather import load_weather
from thermanexus.data.demand import generate_demand_profiles
from thermanexus.optimization import build_investment_model, build_operation_model
from thermanexus.optimization.solver import solve
import numpy as np
import pyomo.environ as pyo

scenario = ScenarioModel.model_validate(json.load(open('data/derived/xian-001/scenario.json')))
te = load_techno_economic()
config = scenario_to_config(scenario, techno_economic=te)

# --- Investment LP (typical days) ---
t0 = time.perf_counter()
result = run_scenario_pipeline('xian-001')
mi_inv = result.model_input
model_inv = build_investment_model(config, mi_inv)
sol_inv = solve(model_inv, objective='cost', solver_timeout_s=120)
t_inv = time.perf_counter() - t0
print(f'[Investment LP] {t_inv:.1f}s, status={sol_inv.status}, obj={sol_inv.objective/1e8:.2f}亿')

capacities = {i: {z: pyo.value(model_inv.x_new[i, z]) for z in model_inv.Z} for i in model_inv.I}
invested = {i: sum(capacities[i].values()) for i in capacities if sum(capacities[i].values()) > 0.01}
print(f'Invested: {invested}')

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
print(f'[Operation LP] timesteps={mi_op.n_timesteps}, zones={mi_op.n_zones}, sources={mi_op.n_sources}')

model_op = build_operation_model(config, mi_op, capacities)
sol_op = solve(model_op, objective='cost', solver_timeout_s=600)
t_op = time.perf_counter() - t0
print(f'[Operation LP] {t_op:.1f}s, status={sol_op.status}, obj={sol_op.objective/1e8:.2f}亿')

if sol_op.status == 'optimal':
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
"

echo "[$(date)] END (exit $?)"
