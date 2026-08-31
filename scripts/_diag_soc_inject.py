#!/usr/bin/env python3
"""快速验证：ensemble 蓄冷初始 SOC 注入（zone 总 MWh → 按栋容量比例）。"""

from contracts.sim_spec import BuildingSpec
from thermasim.simulation.building_ensemble import BuildingEnsemble

b = BuildingSpec(
    building_id="b1", zone_id="0", building_type="commercial",
    floor_area_m2=500.0, footprint_area_m2=300.0, height_m=10.0,
    U_wall_W_per_m2K=0.5, U_roof_W_per_m2K=0.4, SHGC=0.35, ACH=0.8,
    cold_storage_capacity_MWh=100.0, cold_storage_power_MW=10.0,
)
ens = BuildingEnsemble([b], initial_cold_storage_mwh=80.0)
print("soc:", ens.cold_storage_soc, "capacity:", ens._cs_capacity.tolist())
assert abs(ens.cold_storage_soc[0] - 80.0) < 1e-9, ens.cold_storage_soc
ens0 = BuildingEnsemble([b])
assert ens0.cold_storage_soc == [0.0]
print("OK: initial SOC injection works")
