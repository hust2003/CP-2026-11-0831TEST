#!/usr/bin/env python3
"""快速检查 wuhan-001 投资链 ModelInput：需求、C1b 注入、mask、权重。"""

import numpy as np

from thermanexus.data.pipeline import run_scenario_pipeline

r = run_scenario_pipeline("wuhan-001")
mi = r.model_input
print("T:", mi.n_timesteps, "Z:", mi.n_zones)
tot = mi.demand.sum(axis=1)
print("chain demand max:", round(tot.max(), 1), "at", int(tot.argmax()))
print("demand max per zone sum:", round(mi.demand[int(tot.argmax())].sum(), 1))
if mi.peak_demand_mw is None:
    print("peak_demand_mw: None")
else:
    print("peak_demand_mw len:", len(mi.peak_demand_mw), "max:", round(max(mi.peak_demand_mw), 1))
if mi.peak_demand_cooling_mw is None:
    print("peak_demand_cooling_mw: None")
else:
    print("peak_demand_cooling_mw len:", len(mi.peak_demand_cooling_mw), "max:", round(max(mi.peak_demand_cooling_mw), 1))
print("cooling_mask sum:", None if mi.cooling_mask is None else int(mi.cooling_mask.sum()))
if mi.cluster_weights is not None:
    print("cluster_weights[:8]:", [round(w, 3) for w in mi.cluster_weights[:8]])
    print("n weights:", len(mi.cluster_weights))
# 冬季段 vs 夏季段需求
n_w = 120 if mi.n_timesteps >= 168 else 0
print("winter seg max:", round(tot[:n_w].max(), 1), "summer seg max:", round(tot[n_w:].max(), 1))
