# Physics Derivations — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan batch-by-batch. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce 20 first-principles physics derivation documents and 5 shared-context files under `docs/derivations/physics/`, organized in 7 batches (A→B→C→D→E→F/G/H→audit).

**Architecture:** Each derivation follows a uniform 7-section structure (physical background → first-principles derivation → parameters → simplifying assumptions → LP interface → claims → references). Shared context files (`_shared/*.md`) provide cross-document notation, constants, and citation keys. Documents are written by Explore subagents reading source code, architecture docs, and shared context, then reviewed by the orchestrator between batches.

**Tech Stack:** Explore subagents with WebSearch + WebFetch for literature lookup; file writes to `docs/derivations/physics/`.

---

## File Map

```
docs/derivations/physics/
├── README.md                          ← Task 0.3: physics derivation index
├── _shared/                           ← Phase 0: shared context (5 files)
│   ├── demand-side.md                 ← Task 0.1
│   ├── supply-side.md                 ← Task 0.1
│   ├── network-transport.md           ← Task 0.1
│   ├── storage.md                     ← Task 0.1
│   └── cross-cutting.md              ← Task 0.1
├── A1-1r1c-building-model.md          ← Task 1.1
├── A2-archetype-parameters.md         ← Task 1.2
├── B1-heat-pump-cop.md                ← Task 2.1
├── B2-chp-feasible-region.md          ← Task 2.2
├── B3-solar-thermal-collector.md      ← Task 2.3
├── B4-combustion-sources.md           ← Task 2.4
├── B5-waste-heat-electric-boiler.md   ← Task 2.5
├── C1-pipe-heat-loss.md               ← Task 3.1
├── C2-pipe-pressure-loss.md           ← Task 3.2
├── C3-network-hydraulics.md           ← Task 3.3
├── C4-distribution-tree.md            ← Task 3.4
├── D1-storage-energy-balance.md       ← Task 4.1
├── D2-thermochemical-storage.md       ← Task 4.2
├── E1-heating-curve.md                ← Task 5.1
├── E2-exergy-fundamentals.md          ← Task 5.2
├── F1-weather-data-model.md           ← Task 6.1
├── G1-carbon-capture.md               ← Task 6.2
└── H1-pipe-cost-economics.md          ← Task 6.3
```

Also modified:
- `docs/derivations/README.md` — add physics/ section pointer (Task 7.3)

---

## Phase 0: Shared Context Files

### Task 0.1: Create all 5 shared context files

**Files:**
- Create: `docs/derivations/physics/_shared/demand-side.md`
- Create: `docs/derivations/physics/_shared/supply-side.md`
- Create: `docs/derivations/physics/_shared/network-transport.md`
- Create: `docs/derivations/physics/_shared/storage.md`
- Create: `docs/derivations/physics/_shared/cross-cutting.md`

**Context sources to read:**
- `thermanexus/physics/building.py:23-25` — physical constants (RHO_AIR, CP_AIR, RHO_CP)
- `thermanexus/physics/building.py:32-95` — BuildingParams with defaults
- `thermanexus/physics/building.py:357-384` — ARCHETYPES dict
- `CLAUDE.md:246-258` — Piecewise linearization table
- `CLAUDE.md:355-372` — Technology catalog (8 sources + 4 storage)
- `CLAUDE.md:373-379` — Time resolution justification
- `CLAUDE.md:381-388` — Weather data & TOU pricing
- `config/default.json` — Default scenario parameters
- `tests/fixtures/cabr_platform_defaults.py` — CABR platform defaults

**Subagent prompt skeleton (one agent writes all 5 files):**

```
Write 5 short shared-context reference files for physics derivations of the ThermaNexus district heating optimization platform. These files provide the common notation, physical constants, standard/document references, and citation keys that all 20 physics derivation documents will share.

Each file is ~200-400 words total, structured as: Symbol Table → Constants Table → Standards/Literature Index → Notation Conventions.

The files and their contents:

### 1. docs/derivations/physics/_shared/demand-side.md
**Domain:** Building thermal physics + weather data (serves batches A and F)

Symbol table:
- T_out = outdoor air temperature [°C]
- T_in = indoor air temperature [°C], setpoint T_in_sp = 20°C
- U_wall = area-weighted average envelope U-value [W/(m²·K)]
- A_env = envelope surface area [m²]
- V = heated building volume [m³]
- ACH = total air change rate [1/h]
- τ = building time constant C/(UA + ρcp·ACH·V) [h]
- SHGC = Solar Heat Gain Coefficient [-]
- WWR = window-to-wall ratio [-]
- I_solar = global horizontal irradiance [W/m²]
- q_int = internal gain density [W/m² floor area]
- Q_trans, Q_vent, Q_solar, Q_int, Q_supply = five flux components [kW]

Constants:
- ρ_air = 1.20 kg/m³, cp_air = 1.005 kJ/(kg·K), ρcp_air = 1.206 kJ/(m³·K)
- Solar constant = 1367 W/m²
- T_ground (annual mean) ≈ 10°C (northern China), 18°C (southern)

Standards index:
- ISO 13790:2008 — Energy performance of buildings, simplified hourly method
- GB 55015-2021 — 建筑节能与可再生能源利用通用规范
- GB 50189-2015 — 公共建筑节能设计标准
- GB 50736-2012 — 民用建筑供暖通风与空气调节设计规范
- JGJ 134-2010 — 夏热冬冷地区居住建筑节能设计标准

Six building archetypes (parameter quick-reference table):
| Archetype | U_wall | ACH | SHGC | WWR | q_int | τ_approx |
|-----------|--------|-----|------|-----|-------|----------|
| residential_heavy | 1.0 | 0.5 | 0.6 | 0.20 | 5 | ~150 h |
| residential_light | 1.5 | 0.8 | 0.6 | 0.25 | 5 | ~40 h |
| commercial | 1.2 | 1.5 | 0.5 | 0.35 | 15 | ~60 h |
| industrial | 2.0 | 0.3 | 0.4 | 0.10 | 30 | ~80 h |
| southern_residential | 0.6 | 0.5 | 0.5 | 0.30 | 5 | ~100 h |
| southern_commercial | 0.8 | 1.0 | 0.45 | 0.40 | 12 | ~70 h |

### 2. docs/derivations/physics/_shared/supply-side.md
**Domain:** Heat source thermodynamics (serves batch B)

Symbol table:
- COP = Coefficient of Performance [-]
- COP_Carnot = T_hot/(T_hot - T_cold) [K/K]
- COP_Lorenz = T_supply/(T_supply - T_source,out) [K/K]
- η_II = second-law efficiency ≈ 0.40-0.55
- T_supply, T_return = DH supply/return temperature [°C]
- T_ambient = outdoor air temperature [°C]
- P_e, P_h = electrical and thermal power output [MW]
- η_boiler = boiler thermal efficiency [-]
- LHV = lower heating value [MJ/kg or MJ/Nm³]
- EF = emission factor [tCO₂/MWh_fuel]

Constants:
- Water properties at DH temperatures: see separate thermophysical data
- Natural gas LHV ≈ 35.9 MJ/Nm³ (50.0 MJ/kg), EF ≈ 0.202 tCO₂/MWh
- Coal LHV ≈ 20.9 MJ/kg (standard coal equivalent 29.27 MJ/kgce), EF ≈ 0.341 tCO₂/MWh
- Biomass (wood chips, 30% moisture) LHV ≈ 15 MJ/kg, EF_biogenic = 0 (IPCC), EF_supply_chain ≈ 0.02 tCO₂/MWh

Heat source temperature grade thresholds:
| Grade | T_max range | Sources |
|-------|------------|---------|
| High (>100°C) | CHP 150-250°C extraction, biomass boiler 110-130°C, gas boiler 110-130°C |
| Medium (45-100°C) | Air-source HP ≤65°C, water-source HP ≤85°C |
| Low (<45°C) | Solar thermal 35-80°C, industrial waste heat 30-90°C, electric boiler can match any |

Key references:
- Staffell et al. (2012) — COP regression coefficients for air-source HP
- Verhelst et al. (2012) — COP simplification quantification
- Beiron et al. (2023) — carbon capture heat recovery

### 3. docs/derivations/physics/_shared/network-transport.md
**Domain:** Pipe heat transfer and hydraulics (serves batch C)

Symbol table:
- ṁ = mass flow rate [kg/s]
- D = pipe inner diameter [m]
- L = pipe length [m]
- U = overall heat transfer coefficient [W/(m²·K)]
- k = U·π·D/(ṁ·cp) = heat loss coefficient per unit length [1/m]
- ΔP = pressure drop [Pa or m H₂O]
- f = Darcy friction factor [-]
- ε = pipe roughness [m]
- Re = Reynolds number [-]
- v = flow velocity [m/s]

Constants:
- ε_steel = 0.045 mm (commercial steel), ε_cast_iron = 0.26 mm
- T_supply_design = 110°C, T_return_design = 50°C
- T_ground = 10°C (northern China, 1.5m burial depth)
- cp_water = 4.18 kJ/(kg·K)
- ρ_water = 958 kg/m³ (at 100°C mean)

Standards:
- CJJ/T 34-2022 — 城镇供热管网设计标准
- CJJ 28-2014 — 城镇供热管网工程施工及验收规范

Topology terminology:
- Primary network: meshed graph between substation nodes
- Secondary network: radial tree from substation to building clusters
- Node: substation or building cluster connection point
- Edge: pipe segment with defined length, diameter, roughness

### 4. docs/derivations/physics/_shared/storage.md
**Domain:** Thermal energy storage (serves batch D)

Symbol table:
- SOC = state of charge [MWh], [0, SOC_max]
- V_hot, V_cold = hot/cold layer volume [m³]
- T_hot, T_cold = hot/cold layer temperature [°C]
- σ = self-discharge rate [1/h]
- η_RTE = round-trip efficiency [-], decomposed as η_charge × η_store × η_discharge
- C_rate = max charge/discharge power / capacity [1/h]

Four storage types parameter table:
| Type | RTE | σ [%/h] | C-rate [1/h] | T_hot_max [°C] | Chinese deployment |
|------|-----|---------|--------------|-----------------|-------------------|
| TTES (water tank) | 0.88 | 0.20 | 0.30 | 98 | SPIC ~100,000 m³ |
| PTES (pit) | 0.62-0.75 | 0.03-0.05 | 0.15 | 90 | Jinan Tangye 81,000 m³ (2024) |
| BTES (borehole) | ~0.70 | 0.02-0.03 | 0.08 | 80 | Chifeng 468 boreholes (2016) |
| ATES (aquifer) | 0.60-0.80 | 0.03-0.05 | 0.20 | 80 | Shanghai Flower Port (2015) |
| Thermochemical | 0.75 | ~0.01 | 0.10 | 150 (charge threshold) | ZJU/Tsinghua pilot |

Water thermophysical properties (temperature-dependent, 50-110°C range):
| T [°C] | ρ [kg/m³] | cp [kJ/(kg·K)] | ρcp [MJ/(m³·K)] |
|--------|-----------|----------------|-----------------|
| 50 | 988 | 4.18 | 4.13 |
| 70 | 978 | 4.19 | 4.10 |
| 90 | 965 | 4.21 | 4.06 |
| 110 | 951 | 4.23 | 4.02 |

### 5. docs/derivations/physics/_shared/cross-cutting.md
**Domain:** Exergy, carbon capture, and economics (serves batches E, G, H)

Symbol table:
- Ex = exergy [MWh] = Q × (1 - T₀/T) where T in Kelvin
- T₀ = dead-state temperature = 273.15 K (0°C)
- η_ex = exergy efficiency = Ex_useful / Ex_input
- ΔEx_mix = exergy destruction from mixing [MWh]
- Q_regen = regeneration heat [GJ/tCO₂ or MWh/tCO₂]
- η_recovery = heat recovery fraction [-]
- C_pipe = pipe construction cost [CNY]

Constants:
- Carnot factor at key DH temperatures:
  - T = 150°C (423 K): Carnot factor = 1 - 273/423 = 0.355
  - T = 110°C (383 K): Carnot factor = 1 - 273/383 = 0.287
  - T = 65°C (338 K): Carnot factor = 1 - 273/338 = 0.193
  - T = 35°C (308 K): Carnot factor = 1 - 273/308 = 0.114
  - T = 20°C (293 K): Carnot factor = 1 - 273/293 = 0.068
- MEA regeneration heat: ~3.8 GJ/tCO₂ (1.06 MWh/tCO₂)
- MEA reaction enthalpy: ~80 kJ/mol CO₂
- Heat recovery fraction (Beiron 2023): 0.64-0.67
- Pipe cost segment boundaries: 0-20 MW (small), 20-80 MW (medium), 80+ MW (large)
- Discount rate: 5% (default)

Key references:
- Beiron et al. (2023) — carbon capture heat recovery to DH
- N'Tsoukpoe et al. (2016) — thermochemical storage charging constraints
- Wu Zhonghua (吴仲华) — total energy system, "温度对口，梯级利用"
- Linnhoff & Flower (1978) — pinch analysis

Notation conventions (all derivations):
- Subscript _i indexes heat sources, _s indexes storage types, _z indexes zones
- Subscript _t indexes time step (hourly), _k indexes typical days
- Temperatures in °C in prose, Kelvin in thermodynamic formulas (T[K] = T[°C] + 273.15)
- Power/energy in MW/MWh; costs in 10⁴ CNY or CNY/kWh as specified
- All equations use ISO 80000-1 notation conventions
```

- [ ] **Step 1: Read source files** for physical constants, archetype parameters, technology catalog data

Read `thermanexus/physics/building.py:23-25` for RHO_AIR, CP_AIR constants.
Read `thermanexus/physics/building.py:32-95` for BuildingParams defaults.
Read `thermanexus/physics/building.py:357-384` for ARCHETYPES dict.
Read `CLAUDE.md:355-372` for technology catalog.
Read `tests/fixtures/cabr_platform_defaults.py` for CABR defaults.

- [ ] **Step 2: Write all 5 shared context files** using the content specified above

```bash
mkdir -p docs/derivations/physics/_shared
```

Write each file with the exact content structure specified. Each file must include: symbol table, constants table, standards/literature index, and notation conventions relevant to its domain.

- [ ] **Step 3: Verify all files written**

```bash
wc -l docs/derivations/physics/_shared/*.md
```

Expected: 5 files, each 30-60 lines.

---

## Phase 1: Batch A — Building Thermal Physics (A1, A2)

### Task 1.1: Write A1 — 1R1C Building Model Derivation

**Files:**
- Create: `docs/derivations/physics/A1-1r1c-building-model.md`
- Read: `docs/derivations/physics/_shared/demand-side.md`
- Reference: `thermanexus/physics/building.py:100-226`
- Reference: `docs/derivations/08-building-aggregation-linearity.md` (complementary — P1 derives the model, 08 proves aggregation linearity)

**Subagent prompt:**

```
Write a first-principles physics derivation document for the 1R1C building thermal model used in the ThermaNexus district heating optimization platform.

Save to: docs/derivations/physics/A1-1r1c-building-model.md

Before writing, read these files for context:
- docs/derivations/physics/_shared/demand-side.md (shared notation and constants)
- thermanexus/physics/building.py:100-226 (the Building1R1C class implementation)
- docs/derivations/08-building-aggregation-linearity.md (complementary derivation — 08 proves linearity for aggregation; A1 derives the model itself)

Use this 7-section structure:

## 1. 物理背景与建模目标 (200-400 words)
The 1R1C model is the foundational load model in district heating system simulation. It transforms weather (T_out, solar) and building properties (U_wall, ACH, SHGC, thermal mass) into hourly heat demand Q_demand[t]. Every demand[t,z] value entering the LP originates from this model or a data-calibrated variant. The modeling goal: derive a lumped-parameter model that is physically rigorous yet computationally trivial (one algebraic equation per timestep) for 8760h simulation.

## 2. 第一性原理方程推导 (800-2000 words)
Derive the five-flux steady-state heat balance from first principles:
1. Transmission loss: Q_trans = U_wall × A_env × (T_in - T_out) — from Fourier's law for planar conduction through the building envelope
2. Ventilation loss: Q_vent = ρcp × ACH × V × (T_in - T_out) / 3600 — from air enthalpy exchange
3. Solar gain: Q_solar = SHGC × WWR × A_env × I_solar — solar radiation transmitted through glazing
4. Internal gains: Q_int = q_density × A_floor × schedule_factor — occupants, lighting, equipment
5. Net demand: Q_net = max(Q_trans + Q_vent - Q_solar - Q_int, 0)

Derive the building time constant: τ = C_total / (U_wall × A_env + ρcp × ACH × V), where C_total = thermal_mass × A_floor. Show τ ~ 40-200h for typical Chinese buildings.

Derive the steady-state assumption validity criterion: when τ >> Δt (1h), the indoor temperature change within one timestep is <<1°C, so steady-state demand is a valid approximation for hourly simulation. Show that for τ = 40h (lightest archetype), ΔT_in ≈ (1/40) × ΔT_out ≈ 0.5°C for a 20°C outdoor temperature swing — acceptable.

Also derive the transient form (for MPC use): C × dT_in/dt = Q_supply + Q_solar + Q_int - Q_trans - Q_vent. This is used in the comfort constraint (constraint #7) and MPC recursive feasibility (derivation 09).

Include the ISO 13790:2008 provenance — the 1R1C model is the simplified hourly method from ISO 13790, reduced from the full 5R1C network.

Discuss the relationship with TRNSYS: TRNSYS uses detailed multi-zone models with multiple thermal capacitances. The 1R1C model trades spatial resolution (single-zone lumped) for computational speed while maintaining annual energy balance accuracy within 5-10% per Michalak (2014).

## 3. 参数取值与依据 (200-500 words)
For each BuildingParams field:
- U_wall: 0.6-2.0 W/(m²·K). Source: GB 55015-2021 limits by climate zone. Northern China existing buildings (pre-2010): 1.0-1.5; new buildings (post-2020): 0.35-0.60
- ACH: 0.3-2.0 1/h. Source: GB 50736-2012 ventilation requirements. Residential: 0.5, commercial: 1.0-2.0
- SHGC: 0.4-0.7. Source: manufacturer data for double-glazed units (0.6 typical), low-e (0.4)
- WWR: 0.15-0.40. Source: GB 50189-2015 limits: max 0.7 per orientation; typical residential 0.15-0.25
- q_int: 3-30 W/m². Source: GB 50189 equipment power density tables
- thermal_mass: 80-300 kJ/(m²·K). Source: ISO 13790 Annex H for construction types

## 4. 简化假设与有效范围 (200-400 words)
Assumptions and their validity boundaries:
1. Lumped single-node: building interior is a single isothermal volume. Valid when internal temperature differences <2-3°C. Breaks for very large open-plan spaces with stratification.
2. Steady-state: dT_in/dt ≈ 0 for hourly timesteps. Valid when τ > 10Δt ≈ 10h. Verified for all archetypes (lightest τ ≈ 40h). Would break for very lightweight structures (τ <10h, e.g., greenhouses, temporary shelters).
3. Linear envelope conduction: U_wall is constant. Ignores moisture-dependent conductivity and thermal bridging. Thermal bridging can add 5-15% to effective U-value; addressed by using effective U_wall including bridging allowance per GB 50176.
4. Uniform internal gains: q_int is spatially uniform. Adequate for zone-level (>10 buildings). Breaks for single-building simulation with highly non-uniform occupancy.
5. No thermal radiation exchange between buildings. Valid for typical urban spacing. Breaks for very dense urban canyons.
6. The max(·,0) clamp: buildings cannot export surplus heat. Architectural note: removing this clamp enables thermal prosumer mode (4GDH). The derivation remains valid; only the sign convention changes.

## 5. LP 接口 (200-400 words)
How the 1R1C model maps to the optimization layer:
- Input layers: weather.py provides T_out[t], I_solar[t]; demand.py calls Building1R1C.demand_profile() to generate demand[t,z]
- Output: demand[t,z] ∈ [0, ∞) [MW] — the RHS of the thermal balance constraint
- Constraint #6 (add_supply_temperature_feasibility): uses T_supply(t) from the heating curve (derived in E1)
- Constraint #7 (add_comfort_constraint): uses transient 1R1C for indoor temperature evolution: T_in[t+1] = T_in[t] + (Δt/C) × (Q_supply[t] + Q_solar[t] + Q_int[t] - Q_trans[t] - Q_vent[t])
- The steady-state model generates demand[t,z]; the transient form (same parameters) enforces comfort. Both share the same BuildingParams.

## 6. 支撑的声称 (3-6 claims)
Each claim maps to competition scoring criteria:
1. "建筑热负荷模型基于 ISO 13790:2008 简化逐时方法，五分量热平衡从傅里叶定律和空气焓交换第一性原理导出" — supports 模型架构构建 (20 pts)
2. "建筑时间常数 τ ≈ 40–200h，稳态假设对逐时仿真有效（Δt/τ < 0.025），室内温度逐时变化 <0.5°C" — supports 动态仿真能力 (15 pts) and hourly resolution justification
3. "同一套 BuildingParams 驱动稳态需求计算和瞬态舒适约束——避免负荷模型与约束模型参数不一致" — supports 多尺度耦合 (10 pts)
4. "1R1C 模型对建筑参数线性可加——多栋建筑的区内聚合是精确的，无需 Jensen 修正" — cross-references derivation 08 (建筑聚合线性性)
5. "与 TRNSYS 详细模型的年能耗偏差在 5–10% 以内（Michalak 2014），满足城市级规划精度要求" — supports 场景验证完整度 (15 pts)

## 7. 参考文献
- ISO 13790:2008. Energy performance of buildings — Calculation of energy use for space heating and cooling.
- GB 55015-2021. 建筑节能与可再生能源利用通用规范.
- GB 50736-2012. 民用建筑供暖通风与空气调节设计规范.
- GB 50189-2015. 公共建筑节能设计标准.
- Michalak, P. (2014). The simple hourly method of EN ISO 13790 standard in Matlab/Simulink. Energy and Buildings, 75, 386-396. (1R1C validation against detailed simulation)
- CLIMA 2000 / REHVA Guidebooks on building energy calculation methods.
- Nielsen, T. R. (2005). Simple tool to evaluate energy demand and indoor environment in the early stages of building design. PhD thesis, DTU. (1R1C model development)

Write in Chinese (simplified). Use LaTeX math notation ($...$ for inline, $$...$$ for display equations). Write concisely and academically — no hyperbole, no decoration. Focus on the derivation chain: each equation follows logically from the one before.
```

- [ ] **Step 1: Launch A1 subagent**

- [ ] **Step 2: Review A1 output** against quality checklist (7-section structure, derivation chain closure, parameter sources, ≥2 assumptions with quantifiers, LP interface concreteness, claims mapped to rubric)

---

### Task 1.2: Write A2 — Building Archetype Parameter Derivation

**Files:**
- Create: `docs/derivations/physics/A2-archetype-parameters.md`
- Read: `docs/derivations/physics/_shared/demand-side.md`
- Reference: `thermanexus/physics/building.py:228-384` (ARCHETYPES dict)

**Subagent prompt:**

```
Write a physics derivation document for building archetype parameters used in the ThermaNexus district heating optimization platform.

Save to: docs/derivations/physics/A2-archetype-parameters.md

Before writing, read:
- docs/derivations/physics/_shared/demand-side.md
- thermanexus/physics/building.py:228-384 (ARCHETYPES dict)
- thermanexus/physics/building.py:32-95 (BuildingParams field definitions)

Use the 7-section structure from the design spec. Key content:

## 2. 第一性原理方程推导
Derive each archetype parameter from building physics and Chinese codes:
- U_wall: from layer composition — U = 1/(R_si + Σ(d_i/λ_i) + R_se). Show calculation for typical northern residential (240mm brick λ=0.81 + 50mm EPS λ=0.04 → U≈0.72, rounded to 1.0 for pre-2010 stock) and southern (200mm aerated concrete + 30mm EPS → U≈0.58, rounds to 0.6)
- ACH: from envelope airtightness class per GB/T 7106 + mechanical ventilation rate per GB 50736
- SHGC: from glazing type — single clear (0.8), double clear (0.6), double low-e (0.4)
- WWR: from GB 50189 per-orientation limits aggregated to equivalent envelope-average WWR
- τ: from material density × specific heat × effective thickness → thermal_mass per GB 50176 Annex
- q_int: from occupant density (per GB 50189) × metabolic rate + lighting power density + equipment power density

## 5. LP 接口
Archetypes are the default parameter source. The LP does not see archetypes — it sees demand[t,z]. The archetype→demand path: zone config names building_type → BuildingArchetype.get(type) returns BuildingParams → Building1R1C(params) → demand_profile(weather). Any parameter can be overridden per-zone in scenario JSON; the overrides propagate transparently.

Write in Chinese. Use LaTeX math. Academic, concise style.
```

- [ ] **Step 1: Launch A2 subagent**

- [ ] **Step 2: Review A2 output**

---

### Task 1.3: Batch A review — verify shared context consistency

- [ ] **Step: Read both A1 and A2**, check that symbols and constants match `_shared/demand-side.md`

- [ ] **Step: Update `_shared/demand-side.md`** if either derivation introduced symbols not in the shared context

- [ ] **Step: Show A1+A2 summaries to user for go/no-go on Batch B**

---

## Phase 2: Batch B — Heat Source Thermodynamics (B1–B5)

### Task 2.1: Write B1 — Heat Pump COP Thermodynamics

**Files:**
- Create: `docs/derivations/physics/B1-heat-pump-cop.md`
- Read: `docs/derivations/physics/_shared/supply-side.md`
- Reference: `thermanexus/physics/piecewise.py:74-150` (PiecewiseLinear2D)
- Reference: `docs/derivations/01-piecewise-error-propagation.md` §2.4 (COP error analysis — uses COP formula, doesn't derive it)

**Subagent prompt:**

```
Write a first-principles physics derivation for the heat pump COP thermodynamic model.

Save to: docs/derivations/physics/B1-heat-pump-cop.md

Read: _shared/supply-side.md, piecewise.py:74-150, derivations/01 §2.4.

7-section structure. Key derivation content:

## 2. 第一性原理方程推导
1. Carnot COP: COP_C = T_h/(T_h - T_c) in Kelvin. This is the thermodynamic maximum for a reversible heat engine operating between two thermal reservoirs.
2. Lorenz COP (finite-capacity heat exchangers): COP_L = T_supply/(T_supply - T_source,out), accounting for temperature glide in the source-side heat exchanger. For air-source HP, T_source,out = T_ambient - ΔT_evap where ΔT_evap ≈ 5-10 K.
3. Real COP: COP = η_II × COP_Lorenz ≈ η_II × T_supply/(T_supply - T_ambient + ΔT_evap). η_II accounts for: compressor isentropic efficiency (0.7-0.85), motor efficiency (0.92-0.95), pressure drops in heat exchangers, and heat losses to ambient.
4. Functional form: COP = f(T_ambient, T_supply). For air-source HP with T_supply = 55°C: at T_ambient = 7°C → COP ≈ 3.5; at T_ambient = -20°C → COP ≈ 1.8. The ratio COP(-20°C)/COP(7°C) ≈ 0.5 explains the winter capacity degradation.
5. Water-source HP advantage: T_source ≈ 5-15°C (vs -20 to +7°C for air) → ΔT_hp ≈ 40-50 K (vs 48-75 K for air-source) → COP 20-40% higher at winter design conditions.
6. Staffell et al. (2012) regression: COP = 6.81 - 0.121·ΔT + 0.000630·ΔT² for ΔT = T_supply - T_ambient [K]. Derive how this quadratic regression emerges from the thermodynamic formula with η_II as a weak function of ΔT.
7. 2D grid construction for PiecewiseLinear2D: compute COP at each (T_ambient_i, T_supply_j) grid point from the thermodynamic model. Show grid values for 3×3 and 5×5 grids.

## 4. 简化假设与有效范围
- Carnot/Lorenz idealization ignores refrigerant-specific effects. Valid: COP prediction within ±10% of manufacturer data. Breaks near the critical point.
- η_II ≈ constant is valid over typical DH operating range (ΔT = 30-80K). At very small ΔT (<20 K, shoulder season), η_II decreases due to part-load operation.
- Constant T_supply per source per timestep: the LP uses aggregated COP, not instantaneous refrigerant cycle dynamics. Valid for hourly resolution.

## 5. LP 接口
COP[source, t] is computed by PiecewiseLinear2D with T_ambient[t] and T_supply(t). The LP uses P_heat × (1/COP) = P_electricity. In the thermal balance: P_out[source, t] = P_heat[source, t]; P_in[source, t] = P_electricity[source, t]. The electricity cost enters the objective via TOU electricity price.

Write in Chinese. LaTeX math. Academic concise style.
```

- [ ] **Step 1: Launch B1 subagent**

---

### Task 2.2: Write B2 — CHP Feasible Region

**Files:**
- Create: `docs/derivations/physics/B2-chp-feasible-region.md`
- Read: `docs/derivations/physics/_shared/supply-side.md`
- Reference: `thermanexus/physics/piecewise.py:153-183` (ConvexHull)

**Subagent prompt:**

```
Write a first-principles derivation of the CHP electric-thermal feasible region.

Save to: docs/derivations/physics/B2-chp-feasible-region.md

Read: _shared/supply-side.md, piecewise.py:153-183.

Key derivation:

## 2. 第一性原理方程推导
1. Rankine cycle with steam extraction: the steam turbine is divided into HP (before extraction) and LP (after extraction) stages.
2. Back-pressure mode: all steam exits at extraction pressure → P_e = η_mech × η_gen × ṁ_steam × (h_in - h_extraction). The back-pressure line: P_e = α × P_h, where α = (h_in - h_extraction)/(h_extraction - h_condensate) × η_mech × η_gen.
3. Extraction-condensing mode: part of the steam is extracted (for DH), the rest continues to the condenser → lost electricity. P_e = P_e_max - β × P_h, where β = (h_extraction - h_condenser)/(h_in - h_condenser) is the power loss coefficient. β > 1 because extracted steam loses the enthalpy drop from extraction pressure to condenser pressure.
4. Feasible region: the convex polygon bounded by: (i) P_e ≥ αP_h (back-pressure minimum), (ii) P_e ≤ P_e_max - βP_h (extraction-condensing maximum), (iii) P_h ≥ 0, (iv) P_h ≤ P_h_max, (v) P_e ≥ P_e_min.
5. ConvexHull LP encoding: the polygon is constraint Ax ≤ b. Each vertex is a feasible (P_e, P_h) operating point. Because the feasible region of a steam turbine with extraction IS convex (the set of all convex combinations of feasible operating points), the convex hull representation is exact — zero linearization error. This is unique among ThermaNexus's piecewise linearizations.

## 5. LP 接口
ConvexHull.build_constraints(model, P_e_var, P_h_var, vertices) → adds A × [P_e; P_h] ≤ b. The LP chooses any point inside the convex hull without binary variables. The convexity property means no relaxation gap.

Write in Chinese. LaTeX math. Academic concise style.
```

- [ ] **Step 1: Launch B2 subagent**

---

### Task 2.3–2.5: Write B3, B4, B5

**Files:** B3-solar-thermal-collector.md, B4-combustion-sources.md, B5-waste-heat-electric-boiler.md

Similar subagent prompts, each reading `_shared/supply-side.md` and relevant source code. Key content per task:

**B3 (Solar Thermal):**
- §2: Hottel-Whillier-Bliss equation: η = F_R[τα - U_L(T_m-T_amb)/G]. Derive from energy balance on a flat-plate collector. Incidence angle modifier. Winter CF estimation: Beijing January mean daily GHI ≈ 2.5 kWh/m² → at η≈0.4 → 1 kWh/m²/day → a 10,000 m² collector field ≈ 10 MWh/day ≈ 0.4 MW average. Compare to 100 MW peak demand → CF ≈ 0.4% — confirms "winter-low CF" claim.
- §5: Solar output enters LP as P_out[solar, t] ≤ A_coll × η(t) × GHI(t). Siting constraint solar_max_mw limits A_coll.

**B4 (Combustion Sources):**
- §2: Unified combustion stoichiometry C_xH_y + (x+y/4)O₂ → xCO₂ + (y/2)H₂O. Derive CO₂ emission factor from carbon content: EF [tCO₂/MWh] = (C_content [kgC/kg_fuel] / LHV [MWh/kg_fuel]) × (44/12). Show values: coal 0.341, gas 0.202, biomass 0 (biogenic). Part-load efficiency: η(PLR) = η_full × (PLR/(a+b×PLR+c×PLR²)), with typical a=0.1, b=0.8, c=0.1.
- §5: Combustion sources in LP: P_out ≤ Cap; fuel[t] = P_out[t]/η(PLR); emission[t] = fuel[t] × EF. Ramp constraints differentiated: gas boiler ±50%/h, coal CHP ±3%/h.

**B5 (Waste Heat + Electric Boiler):**
- §2: Waste heat: T_usable = T_source - ΔT_approach (5-10K liquid, 20-30K gas). Temperature classification table. Electric boiler: P_heat = η_el × P_electricity, η_el = 0.99 (all losses are transformer + distribution within plant). Fast ramp physics: no combustion, no thermal inertia → ramp limited only by power electronics and pressure vessel thermal stress → capable of 0-100% in <1h.
- §5: Waste heat: P_out[wh, t] ≤ Cap_wh × α(t) where α(t)∈[0,1] is industrial schedule availability. Electric boiler: P_out[eb, t] ≤ Cap_eb; P_electricity[eb, t] = P_out[eb, t]/0.99; TOU price sensitivity is maximal because conversion has no efficiency variation.

- [ ] **Step 1: Launch B3, B4, B5 subagents in parallel**

- [ ] **Step 2: Review all B1–B5 outputs**

- [ ] **Step 3: Batch B review — check `_shared/supply-side.md` consistency, update if needed**

- [ ] **Step 4: Show Batch B summary to user for go/no-go**

---

## Phase 3: Batch C — Pipe Physics & Hydraulics (C1–C4)

### Tasks 3.1–3.4: Write C1, C2, C3, C4

**Files:** C1-pipe-heat-loss.md, C2-pipe-pressure-loss.md, C3-network-hydraulics.md, C4-distribution-tree.md

All read `_shared/network-transport.md` + relevant piecewise.py code.

Key derivation content:

**C1 (Pipe Heat Loss):**
- §2: Energy balance on a differential pipe element of length dx: ṁ·cp·dT = -U·π·D·(T(x) - T_ground)·dx. Solve ODE → T(x) = T_ground + (T_in - T_ground)·exp(-k·x) where k = U·π·D/(ṁ·cp). Total heat loss over length L: Q_loss = ṁ·cp·(T_in - T_ground)·(1 - exp(-k·L)). SegmentedPipe linearizes this into N_seg segments where the inlet temperature of segment j+1 equals the outlet of segment j. Each segment: Q_loss_j ≈ k·L_j/N_seg × ṁ·cp × (T_in,j - T_ground).
- §4: U-value derivation from radial thermal resistances: 1/U = 1/h_inner + D·ln(D_o/D_i)/(2·λ_pipe) + D·ln(D_ins/D_o)/(2·λ_ins) + D/(D_ins·h_outer). For buried pipes, h_outer accounts for soil conduction.
- §5: SegmentedPipe.build_constraints(model, m_dot, T_in, T_out, N) → per-segment linear constraints.

**C2 (Pipe Pressure Loss):**
- §2: Darcy-Weisbach: ΔP = f·(L/D)·(ρ·v²/2). Substitute v = 4ṁ/(ρπD²) → ΔP = 8fLṁ²/(ρπ²D⁵). Churchill correlation for f covering all Re: f = 8[(8/Re)^12 + 1/(A+B)^1.5]^1/12. For DH pipes (Re~10⁵-10⁶, ε/D~10⁻³), f ≈ 0.015-0.025.
- §3: Pump power: P_pump = ṁ·ΔP/(ρ·η_pump) with η_pump ≈ 0.72 (motor+VFD+impeller combined). SOS2 3-segment linearization: breakpoints at 25%/50%/75%/100% design flow.
- §5: SOS2 lambda variables for ΔP-vs-ṁ² curve. Pump power in objective function.

**C3 (Network Hydraulics):**
- §2: Node mass balance: Σṁ_in - Σṁ_out = 0 (Kirchhoff current law analog). Loop pressure balance: ΣΔP = 0 around each independent loop (Kirchhoff voltage law analog). Pump affinity: Q₂/Q₁ = N₂/N₁, H₂/H₁ = (N₂/N₁)², P₂/P₁ = (N₂/N₁)³. System curve H_sys = H_static + K·Q², pump operating point at intersection.
- §4: Tree vs. meshed: in a radial network, mass balance alone uniquely determines all flows (no loop equations needed). In a meshed network, both mass AND loop equations are required, making hydraulic feasibility a post-LP check rather than an LP constraint.
- §5: Constraint #4 (add_network_constraints): pipe transfer limits, heat loss, node balance, pump power. Hydraulic feasibility gated on diameter data availability.

**C4 (Distribution Tree):**
- §2: Radial topology → parent→child flow direction is fixed by construction. Proof: a tree has exactly one simple path from root to any leaf. Since heat flows from source (root) to consumers (leaves), direction is deterministic — no binary variables needed. Temperature cascade: T_child = T_parent - ΔT_segment. Series accumulation: total heat loss = Σ loss over all branches from root to leaf. Subtree aggregation: at any node, total demand = Σ leaf demands downstream + Σ branch losses downstream.
- §5: Tree.constraint_factory(model, zone) → adds per-branch thermal balance, leaf capacity constraints, and root flow = zone allocation from primary LP. Subtree LPs are independent — parallelizable.

- [ ] **Step 1: Launch C1–C4 subagents in parallel**

- [ ] **Step 2: Review all C1–C4 outputs**

- [ ] **Step 3: Batch C review — check `_shared/network-transport.md` consistency**

- [ ] **Step 4: Show Batch C summary to user**

---

## Phase 4: Batch D — Storage Thermodynamics (D1, D2)

### Tasks 4.1–4.2: Write D1, D2

**Files:** D1-storage-energy-balance.md, D2-thermochemical-storage.md

Read `_shared/storage.md` + piecewise.py TwoNodeStorage code.

Key content:

**D1 (Storage Energy Balance):**
- §2: Sensible energy content: E = ∫ ρ·cp·(T(r) - T_ref)·dV. For a perfectly mixed tank: E = ρcp·V·(T - T_ref). Two-node model: E = ρcp·(V_hot·T_hot + V_cold·T_cold), V = V_hot + V_cold. SOC recursion: SOC[t+1] = SOC[t]·(1-σ) + (η_chg·P_chg[t] - P_dis[t]/η_dis)·Δt. RTE decomposition: η_RTE = η_chg × η_store × η_dis where η_store = Π(1-σ) over storage duration. Self-discharge from tank wall heat loss: σ = U_wall·A_wall·(T_tank - T_ambient)/(ρcp·V·ΔT). For each storage type, derive σ order-of-magnitude from geometry and insulation. Show: TTES (vertical cylinder, H/D~3, 100mm mineral wool) → σ~0.2%/h; PTES (excavated pit, lid+sloped walls, 300mm XPS) → σ~0.04%/h; BTES (borehole array, ground volume) → σ~0.025%/h.
- §5: Constraint #3 (add_storage_dynamics): SOC bounds, charge/discharge limits, energy balance. TwoNodeStorage.build_constraints(model, V_hot, V_cold, T_hot, T_cold).

**D2 (Thermochemical Storage):**
- §2: Reaction Mg(OH)₂(s) ↔ MgO(s) + H₂O(g), ΔH = 81 kJ/mol. Charge (dehydration): T ≥ 150°C at P_H2O = 1 atm → requires high-grade heat. Discharge (hydration): T_discharge = f(P_H2O) from van't Hoff equation ln(P/P₀) = -ΔH/(RT) + ΔS/R → at 80°C, P_H2O ≈ 0.5 atm. Energy density: 81 kJ/mol / (58.3 g/mol) = 1.39 MJ/kg ≈ 386 kWh/t. With 50% practical packing factor → ~500 kWh/m³ (cf. water ~60 kWh/m³ at ΔT=50K).
- §4: Charge constraint: only high-grade sources (T_source > 150°C) can charge — CHP extraction at 2-3 bar, 130-150°C may be marginal; gas boiler flue gas at 180°C is feasible.
- §5: Constraint: P_chg_tces[t] ≤ Σ_{i∈high-grade} P_out[i,t].

- [ ] **Step 1: Launch D1, D2 subagents**

- [ ] **Step 2: Review outputs, check `_shared/storage.md` consistency**

- [ ] **Step 3: Show Batch D summary to user**

---

## Phase 5: Batch E — Exergy & Heating Curve (E1, E2)

### Tasks 5.1–5.2: Write E1, E2

**Files:** E1-heating-curve.md, E2-exergy-fundamentals.md

Read `_shared/cross-cutting.md`.

Key content:

**E1 (Heating Curve):**
- §2: Radiator heat transfer: Q = K·A·ΔT_m, where the heat transfer coefficient K depends on temperature difference: K ∝ ΔT_m^(n-1), giving Q = K'·A·ΔT_m^n. ΔT_m = ((T_supply - T_room)+(T_return - T_room))/2. Under quality regulation (constant mass flow): T_supply(t) = T_room + (T_supply,design - T_room)×((T_room - T_out(t))/(T_room - T_out,design))^n. n ≈ 0.3 for cast-iron radiators (conservative — makes T_supply drop faster with rising T_out), n ≈ 0.77 for modern panel radiators (GB standard parameter). Derive T_return curve: T_return(t) = T_supply(t) - (T_supply,design - T_return,design)×(Q(t)/Q_design).
- §5: feasible[i,t] matrix: 1 if T_i^max ≥ T_supply(t), 0 otherwise. Constraint: P_out[i,t] ≤ Cap_i × feasible[i,t]. This produces automatic exergy cascade — proven in derivation 07.

**E2 (Exergy Fundamentals):**
- §2: Exergy = maximum useful work extractable from a system as it equilibrates with the environment. For a heat quantity Q at temperature T: Ex = Q×(1 - T₀/T) where T₀ = 273.15 K. Carnot factor cf(T) = 1 - T₀/T. Derivation from Carnot cycle efficiency. Energy vs exergy paradox for DH: coal burned at ~1800 K → Carnot factor ~0.85, but delivered heat at 65°C (338 K) → Carnot factor ~0.19. Exergy efficiency ≈ 0.19/0.85 ≈ 22%. Energy efficiency (boiler η=0.9, pipe η=0.92) ≈ 83%. Using energy efficiency alone overstates thermodynamic quality by ~4×. Wu Zhonghua's "温度对口，梯级利用" principle: match heat source temperature to demand temperature to minimize exergy destruction.
- §5: Exergy analysis is post-optimization (analysis/ layer), not an LP constraint. The LP achieves exergy cascade via supply temperature feasibility + cost minimization (derivation 07).

- [ ] **Step 1: Launch E1, E2 subagents**

- [ ] **Step 2: Review outputs**

- [ ] **Step 3: Show Batch E summary to user**

---

## Phase 6: Batch F/G/H — Weather, Carbon Capture, Pipe Cost (F1, G1, H1)

### Tasks 6.1–6.3: Write F1, G1, H1

**Files:** F1-weather-data-model.md, G1-carbon-capture.md, H1-pipe-cost-economics.md

**F1** reads `_shared/demand-side.md`. **G1, H1** read `_shared/cross-cutting.md`.

Key content:

**F1 (Weather Data):**
- §2: Solar declination δ = 23.45° × sin(360°×(284+N)/365). Hour angle ω = 15°×(t_solar - 12). Solar altitude α_s = arcsin(sinφ·sinδ + cosφ·cosδ·cosω). GHI decomposition: beam normal irradiance from clear-sky model, diffuse from Perez 1990 anisotropic model. Plane-of-array irradiance for tilted surface: I_POA = I_beam·R_beam + I_diffuse·R_diffuse + I_GHI·ρ_g·R_reflected. Ground temperature: T_ground(z,t) = T_mean + A·exp(-z/d)·sin(ωt - z/d), d = √(2α/ω) where α is soil thermal diffusivity (~1.0×10⁻⁶ m²/s). At z = 1.5m (typical pipe burial depth), annual amplitude attenuation ≈ 90%. TMY: Finkelstein-Schafer method — select from N years (typically 10-30) the most representative months by comparing CDFs of daily mean T_out and GHI.
- §5: weather.py outputs T_out[t], I_solar[t], T_ground[t] arrays consumed by demand.py and piecewise.py.

**G1 (Carbon Capture):**
- §2: MEA chemistry: CO₂ + 2RNH₂ ⇌ RNH₃⁺ + RNHCOO⁻. Regeneration heat breakdown: Q_regen = Q_sens (heating solvent from 40→120°C) + Q_vap (water vaporization, ~40% of total) + Q_des (carbamate decomposition, ~80 kJ/mol). Q_regen ≈ 3.5-4.0 GJ/tCO₂. Heat recovery: lean/rich cross-flow heat exchanger recovers ~65% of the sensible heat. T_regen ≈ 120°C, T_lean_out ≈ 50°C → Q_recoverable = ṁ_solvent×cp×(120-50). The recovered heat at 50-65°C is directly usable for DH return water preheating (T_return ≈ 50°C). Net parasitic heat: Q_parasitic = Q_regen × (1-0.65). Electric parasitic load: solvent pump + flue gas fan + CO₂ compressor ≈ 0.1-0.15 MWh/tCO₂.
- §5: Constraint #9 (add_carbon_capture_constraints): Q_parasitic[t] ≤ Q_available_DH[t]; P_electricity_CC[t] = P_parasitic × capture_rate[t]; emission reduction = capture_rate[t] × EF_source. Interaction with thermal balance: Q_parasitic is a demand on the DH network, reducing net heat available for buildings.

**H1 (Pipe Cost Economics):**
- §2: Pipe CAPEX = (C_trench + C_material(D) + C_welding + C_insulation) × L. C_trench: excavation, backfill, surface restoration — largely independent of pipe diameter, ~2000-4000 CNY/m. C_material: steel pipe cost ∝ D × wall_thickness ∝ D^1.3 (wall thickness grows sub-linearly with D per pressure vessel code). C_insulation: proportional to D × insulation_thickness. Unit cost [CNY/(MW·km)] = CAPEX/(capacity × length) is a decreasing function of capacity because: (1) fixed trenching cost amortizes over more MW at larger D, (2) pipe cost grows as D^1.3 while capacity grows as D^2 (at fixed ΔT and v). Three-segment SOS2 concave: segment boundaries at 20 MW (DN300) and 80 MW (DN600) approximate.
- §5: PiecewiseLinear1D for pipe_cost_vs_capacity in investment LP. Concave function is maximization-unfriendly but the LP handles it via SOS2 (cost is minimized, not maximized).

- [ ] **Step 1: Launch F1, G1, H1 subagents in parallel**

- [ ] **Step 2: Review outputs**

- [ ] **Step 3: Batch F/G/H review**

- [ ] **Step 4: Show Batch F/G/H summary to user**

---

## Phase 7: Audit Pass + Index

### Task 7.1: Global Consistency Audit

- [ ] **Step 1: Terminology consistency** — scan all 20 derivations for shared terms (e.g., "质调节", "㶲效率", "供温可行性", "双节点模型"). Check that each term is used identically across files.

Read 3-4 derivations from different batches and grep for key terms:
```bash
grep -n "供温可行性\|供暖曲线\|质调节" docs/derivations/physics/E*.md docs/derivations/physics/C*.md
grep -n "η_II\|COP_Carnot\|COP_Lorenz" docs/derivations/physics/B1*.md docs/derivations/physics/_shared/supply-side.md
```

- [ ] **Step 2: Cross-reference accuracy** — verify that when derivation X references derivation Y, the equation/section numbers are correct. Check: A1↔08, B1↔01, E1↔07.

- [ ] **Step 3: Citation key consistency** — grep all `@` citation keys across all 20 files, verify they match `ref/literature/analysis/05-report-citations.md` entries.

- [ ] **Step 4: Notation consistency** — verify symbol usage across files matches the shared context files. Example: T_supply must be T_supply everywhere (not T_sup, not T_s). ΔT must be consistently defined.

- [ ] **Step 5: Report any inconsistencies found** and fix them.

---

### Task 7.2: Write physics/README.md

**File:** Create `docs/derivations/physics/README.md`

- [ ] **Step: Write index file** with the same structure as `docs/derivations/README.md`:
```markdown
# 物理模型推导

在算法推导（01-09）的基础上，对 ThermaNexus 的全部物理子系统做第一性原理推导。
每份推导提供方程来源、参数依据、有效范围和 LP 接口——可直接在竞赛报告附录中引用。

## 文件索引

| # | 文件 | 领域 | 核心内容 |
|---|------|------|---------|
| A1 | [A1-1r1c-building-model.md] | 建筑 | 1R1C 五分量热平衡、时间常数 τ、稳态假设判据 |
| A2 | [A2-archetype-parameters.md] | 建筑 | 6 种原型参数从 GB 标准派生 |
| B1 | [B1-heat-pump-cop.md] | 热源 | Carnot→Lorenz→实际 COP、2D 网格、水源/空气源差异 |
| B2 | [B2-chp-feasible-region.md] | 热源 | 背压/抽凝热力学、凸多边形顶点推导 |
| B3 | [B3-solar-thermal-collector.md] | 热源 | HWB 方程、冬季低 CF 量级、入射角修正 |
| B4 | [B4-combustion-sources.md] | 热源 | 煤/气/生物质燃烧化学计量、碳排放因子 |
| B5 | [B5-waste-heat-electric-boiler.md] | 热源 | 余热温度分级、电锅炉快速爬坡物理 |
| C1 | [C1-pipe-heat-loss.md] | 管网 | 指数衰减 ODE、分段线性化、段数准则 |
| C2 | [C2-pipe-pressure-loss.md] | 管网 | Darcy-Weisbach、摩擦因子、SOS2 三段 |
| C3 | [C3-network-hydraulics.md] | 管网 | Kirchhoff 定律、泵相似律、树/环区别 |
| C4 | [C4-distribution-tree.md] | 管网 | 树拓扑方向消去、温度衰减、独立可解性 |
| D1 | [D1-storage-energy-balance.md] | 储热 | 双节点分层、RTE 分解、四类自放热率 |
| D2 | [D2-thermochemical-storage.md] | 储热 | Clausius-Clapeyron、充放能阈值、品位约束 |
| E1 | [E1-heating-curve.md] | 㶲分析 | 散热器传热、质调节曲线、n 参数论证 |
| E2 | [E2-exergy-fundamentals.md] | 㶲分析 | 㶲定义、Carnot 因子、能量 vs 㶲效率 |
| F1 | [F1-weather-data-model.md] | 气象 | 太阳几何、GHI→倾斜面、地温、TMY |
| G1 | [G1-carbon-capture.md] | 碳捕集 | MEA 再生热、65% 热回收、与 DH 热集成 |
| H1 | [H1-pipe-cost-economics.md] | 经济 | 管材规模经济、凹成本函数、三段分界点 |

## 与算法推导的关系

物理推导（A1–H1）派生模型方程；算法推导（01–09）分析模型在优化中的性质。
两者互补，不是替代。

以下交叉引用表说明相互关系：
| 物理推导 | 相关算法推导 | 关系 |
|----------|-------------|------|
| A1 (1R1C) | 08 (建筑聚合线性性) | A1 派生 1R1C 方程，08 证明其聚合线性性 |
| B1 (热泵 COP) | 01 (分段线性化误差) | B1 派生 COP 函数，01 量化其网格近似误差 |
| C1 (管段热损) | 01 (分段线性化误差) | C1 派生指数衰减公式，01 量化分段逼近误差 |
| C2 (管段压损) | 06 (水力解耦误差) | C2 派生 ΔP 方程，06 量化解耦引入的成本误差 |
| D1 (储热能量平衡) | 04 (层级分解误差) | D1 派生 SOC 递推，04 量化聚合 SOC 误差 |
| E1 (供暖曲线) | 07 (㶲级联涌现) | E1 派生 T_supply(t) 曲线，07 证明梯级自动涌现 |

## 共享上下文

- `_shared/demand-side.md` — 建筑+气象公用符号与常数
- `_shared/supply-side.md` — 热源公用符号与常数
- `_shared/network-transport.md` — 管网公用符号与常数
- `_shared/storage.md` — 储热公用符号与常数
- `_shared/cross-cutting.md` — 㶲分析、碳捕集、管价跨领域常数

## 状态

2026-06-15：设计规格确认，20 份推导按 A→H 7 批执行。已完成：待执行。
```

---

### Task 7.3: Update main derivations README

**File:** Modify `docs/derivations/README.md`

- [ ] **Step: Add physics/ section pointer** at the end of the file:

```markdown
## 物理模型推导

参见 [physics/README.md](../../derivations/physics/README.md)——20 份第一性原理物理推导，覆盖建筑、热源、管网、储热、㶲分析、气象、碳捕集、管价经济 8 个领域。
```

- [ ] **Step: Commit all Phase 7 changes**

---

## Completion Criteria

All 20 derivation documents pass:
- [ ] 7-section structure complete, no TBD/TODO
- [ ] §2 derivation chain logically closed
- [ ] §3 every parameter has cited source
- [ ] §4 ≥2 simplifying assumptions with quantification
- [ ] §5 LP interface expressed as concrete Pyomo form
- [ ] §6 claims mapped to rubric criteria
- [ ] Citation keys consistent with 05-report-citations.md
- [ ] Symbols consistent within domain shared context
- [ ] Cross-references to existing 01-09 derivations accurate
