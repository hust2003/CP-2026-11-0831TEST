#!/bin/bash
#SBATCH --job-name=hc_debug_54
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/hydraulic_debug_54_%j.out
#SBATCH --error=logs/hydraulic_debug_54_%j.err

# 54-zone 水力后验负压根因诊断（2026-08-09）：投资 LP → 双口径流量 →
# 平差后逐边流量/压降落盘 JSON，本地分析压力爆炸来源。

echo "[$(date)] START hydraulic debug 54-zone"
mkdir -p logs
export PYTHONPATH=.

uv run python -c "
import json, time
import pyomo.environ as pyo

from contracts import load_techno_economic, scenario_to_config
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization import build_investment_model
from thermanexus.optimization.solver import solve
from thermanexus.physics.network import HydraulicInput, check_hydraulic_feasibility, _hc_solve_network
from orchestration.api.routes.hydraulic import (
    _extract_pipe_flows, _extract_peak_hour_snapshot,
)

t0 = time.perf_counter()
result = run_scenario_pipeline('xian-54-001', n_typical_days=5)
config = result.config
print(f'[Pipeline] {time.perf_counter()-t0:.1f}s')
model_inv = build_investment_model(config, result.model_input)
sol_inv = solve(model_inv, objective='cost', solver_timeout_s=3600, threads=16)
print(f'[Investment LP] {time.perf_counter()-t0:.1f}s, status={sol_inv.status}')
assert sol_inv.status in ('ok', 'optimal')

pipes = list(getattr(model_inv, '_pipe_defs', None) or [])
flows_mw = _extract_pipe_flows(model_inv)
snap_mw = _extract_peak_hour_snapshot(model_inv)
cp_dt = 4184.0 * (config.network_params.supply_temp_C - config.network_params.return_temp_C)

def _solve(flows_mw, tag):
    inp = HydraulicInput(
        pipes=pipes, flows_mw=flows_mw,
        supply_temp_c=config.network_params.supply_temp_C,
        return_temp_c=config.network_params.return_temp_C,
        pump_max_head_m=config.spatial.network.pump_max_head_m,
        pump_efficiency=config.spatial.network.pump_efficiency,
    )
    r = check_hydraulic_feasibility(inp)
    # 重新组织边层数据
    segs, flows, nodes, adj = {}, {}, set(), {}
    for p, pd in enumerate(pipes):
        from thermanexus.physics.network import PipeSegment
        segs[p] = PipeSegment(from_node=pd.from_zone, to_node=pd.to_zone,
                              length_m=pd.length_m, diameter_mm=pd.diameter_mm)
        flows[p] = flows_mw.get(p, 0.0) * 1e6 / cp_dt
        nodes.update([pd.from_zone, pd.to_zone])
    edges = {}
    for p, pd in enumerate(pipes):
        key = (pd.from_zone, pd.to_zone)
        if key in edges: edges[key].append(p)
        elif (pd.to_zone, pd.from_zone) in edges: edges[(pd.to_zone, pd.from_zone)].append(p)
        else: edges[key] = [p]
    def _signed(p, key):
        pd = pipes[p]
        return (1.0 if (pd.from_zone, pd.to_zone) == key else -1.0) * flows[p]
    edge_flows = {k: sum(_signed(p, k) for p in pl) for k, pl in edges.items()}
    edge_segs = {k: segs[pl[0]] for k, pl in edges.items()}
    solved, iters, res, res_kg, scale = _hc_solve_network(nodes, adj, edge_flows, edge_segs)
    rows = []
    for k, f in solved.items():
        seg = edge_segs[k]
        rows.append({
            'edge': [k[0], k[1]], 'n_par': len(edges[k]),
            'length_m': seg.length_m, 'diam_mm': seg.diameter_mm,
            'flow_kg_s_in': round(edge_flows[k], 2), 'flow_kg_s_solved': round(f, 2),
            'dp_bar': round(seg.pressure_loss_coeff() * f * abs(f) / 1e5, 4),
            'reversed': f < 0,
        })
    rows.sort(key=lambda x: -x['dp_bar'])
    return r, rows, iters, res

r_env, rows_env, iters_env, res_env = _solve(flows_mw, 'envelope')
r_snap, rows_snap, iters_snap, res_snap = _solve(snap_mw, 'snapshot')

out = {
    'supply_temp_C': config.network_params.supply_temp_C,
    'return_temp_C': config.network_params.return_temp_C,
    'pump_max_head_m': config.spatial.network.pump_max_head_m,
    'envelope': {
        'min_p_bar': r_env.min_node_pressure_bar,
        'head_bar': r_env.required_pump_head_bar,
        'iters': iters_env, 'res_norm': res_env,
        'top_dp': rows_env[:15],
        'n_reversed': sum(1 for x in rows_env if x['reversed']),
        'max_flow_solved': max(abs(x['flow_kg_s_solved']) for x in rows_env),
        'crit_path': r_env.critical_path,
    },
    'snapshot': {
        'min_p_bar': r_snap.min_node_pressure_bar,
        'head_bar': r_snap.required_pump_head_bar,
        'iters': iters_snap, 'res_norm': res_snap,
        'top_dp': rows_snap[:15],
        'n_reversed': sum(1 for x in rows_snap if x['reversed']),
        'max_flow_solved': max(abs(x['flow_kg_s_solved']) for x in rows_snap),
        'crit_path': r_snap.critical_path,
    },
}
json.dump(out, open('data/derived/xian-54-001/hc_debug.json', 'w'), ensure_ascii=False, indent=1)
print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != 'top_dp'} for k, v in out.items()}, indent=1))
print('=== DEBUG DUMP DONE ===')
"
echo "[$(date)] END (exit $?)"
