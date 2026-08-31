# ThermaNexus Design Specification

- **Date**: 2026-06-11
- **Last amended**: 2026-06-15 — cross-seasonal storage technology catalog restructured (PTES default, BTES/ATES GIS-gated, thermochemical future; based on Chinese deployment evidence); ADMM single-iteration claim downgraded to "typical conditions sufficient, extreme ≤2 rounds" with Sprint 5 self-verification; warm-start learning novelty claim refined with adjacent literature; hydraulic-thermal decoupling pump-cost self-verification added to Sprint 2; constraint factory count unified to 10; TFT/ResMLP epistemological boundary noted; LP-MILP tightness renamed to empirical gap verification; Dev Commands migrated to uv
- **Status**: Approved — implementation phase
- **Target**: Challenge Cup 2026 特等奖 (special prize, ¥100,000)
- **Deadline**: Sep 15, 2026 (96 days)
- **Team**: 10 persons (7 energy engineering + 3 mathematics/statistics), all full-time summer

---

## 1. Competition Target

Issued by CABR/环能科技 (中国建筑科学研究院有限公司). Scoring:

| Criterion | Points | Strategy |
|---|---|---|
| Model completeness: source-grid-load-storage | 50 | 8 sources + 4 storage + graph+tree hierarchy + piecewise linearization throughout |
| Algorithm: multi-objective + multi-scale | 25 | ε-constraint Pareto + warm-start + city→district→building coupling |
| Visualization + analysis depth | 15 | 9 Recharts interactive charts + multi-scenario comparison + sensitivity |
| Code quality + portability | 10 | Modular plugin architecture, ≥80% test coverage, clean separation |
| Digital planning tool | mandatory | Next.js + FastAPI + Docker Compose (single command deployment) |

**Three scenarios mandatory** (all three to be simulated):

1. Northern large-city low-carbon retrofit (保留骨干管网, coal→multi-source + storage)
2. Northern small-city clean replacement (分散→集约, weak infrastructure)
3. Southern new-build (zero legacy, intermittent demand, high comfort)

**Five deliverables**: PPT + PDF report (≤10K words) + simulation data tables + runnable source package + input/output datasets with documentation.

---

## 2. Architecture (3-Layer)

```
app/ (Next.js + TypeScript) → HTTP → api/ (FastAPI + Python) → import → thermanexus/ (core lib) → read → config/ (scenario JSON)
```

**Dependency rules**:
- `thermanexus/` never imports from `api/` or `app/`
- `api/` loads ONNX models at startup, runs all inference server-side
- `app/` never imports `thermanexus/` directly — only via HTTP
- TypeScript types in `app/src/types/scenario.ts` are the cross-stack contract — manually kept in sync with Pydantic models

### Recursive Aggregation Interface (Multi-Scale Coupling)

The hierarchical network is not two fixed layers but a **recursive aggregation-disaggregation pattern**. At any connectivity level, a substructure presents as a single equivalent node to its parent; the parent dispatches boundary conditions, the substructure solves internally, and returns an aggregated response. Parent does not know or care about internal topology.

```
Node (protocol)
├── Leaf: BuildingNode       — 1R1C model, input boundary → output heat demand curve
├── Aggregate: TreeAggregate — contains N child Nodes, internal LP solve → aggregated response
└── Aggregate: GraphAggregate — contains N child Nodes + edges, internal LP solve → aggregated response
```

Physical instantiation for district heating: building (leaf) → distribution tree (tree aggregate) → primary network (graph aggregate). The pattern generalizes to deeper nesting without code change.

**Aggregate response contract** (what every node exposes upward):

```python
@dataclass
class NodeResponse:
    # Required — every node must provide
    heat_demand_mw: np.ndarray           # Q(t), length |T|, given boundary supply temp & mass flow
    cost_curve: CostCurve                # aggregated cost as function of throughput
    emission_factor: float               # tCO2/MWh at boundary

    # Optional — node declares capability by setting to non-None; parent checks before using
    flexibility_envelope: FlexibilityEnvelope | None = None  # P_min(t), P_max(t) load shift bounds
    ramp_limit: RampLimit | None = None                      # max ΔP per timestep
    return_temperature: np.ndarray | None = None             # return temp profile, for heat pump COP
    grade_demand_breakdown: GradeBreakdown | None = None     # high/medium/low fraction per timestep
    hydraulic_resistance: float | None = None                # pressure drop characteristic
    reliability_class: str | None = None                     # "hospital" / "residential" / "industrial"
    virtual_storage: StoragePotential | None = None          # usable thermal mass + local storage

    # Economic coordination — populated by subtree LP dual variables (Wirtz 2023; LMP decomposition per Schweppe 1988, Troitzsch 2020)
    marginal_price: float | None = None            # sum of three components below; retained for single-value access
    marginal_energy: float | None = None           # system-wide marginal generator cost — "what does 1 MWh cost to produce?"
    marginal_congestion: float | None = None       # pipe capacity constraint dual × thermal PTDF — "cost of insufficient transfer capacity"
    marginal_loss: float | None = None             # pipe heat loss constraint dual — "value of reducing transport distance"
    marginal_value: float | None = None            # dual of objective — "what value does this node generate per extra MW"
```

**Parent consumption pattern** — constraint factories check capability before injecting:

```python
def add_subtree_flexibility(parent_model, subtree_response):
    if subtree_response.flexibility_envelope is None:
        return {}  # child doesn't have this capability — skip
    # add P_min(t) ≤ p_subtree(t) ≤ P_max(t) to parent model
```

**Extensibility**: Adding a new exposed dimension requires (a) one Optional field in NodeResponse, (b) child classes populate it if capable, (c) one constraint factory in parent that checks and injects. No existing code is modified. The child's internal solver (analytical, LP, or future surrogate model) is irrelevant to the parent — only the structured response matters.

**Aggregation protocol assumption**: `CostCurve` aggregation assumes the subtree is either stateless or its storage is operated at the aggregation level where it is solved — not passed upward. When a subtree contains storage (water tank, building thermal mass), its cost at hour *t* depends on storage state, which depends on charge/discharge decisions in prior hours. The aggregation captures this correctly only when the subtree's own LP solves a full typical-day cycle with cyclic SOC constraint (initial SOC = final SOC). This is satisfied by the current design because storage is solved at the aggregation level where it is placed — building-level storage is solved in the tree LP, zone-level storage in the graph LP. The assumption would need revisiting only if storage were recursively nested across multiple aggregation levels.

**One-pass aggregation as single ADMM iteration**: The bottom-up NodeResponse → top-down dispatch pattern can be interpreted as one iteration of an ADMM (Alternating Direction Method of Multipliers) scheme where the primal update solves each subtree LP given boundary prices and the dual update recomputes `marginal_price` from the parent LP. Terminating after one iteration is justified under typical operating conditions by converging evidence from independent methods: (a) Marquant et al. (2018) and Cai et al. (2020) independently report <1% accuracy loss for DH systems with diurnal storage cycling — though their experimental conditions (system scale, storage types) differ from our three-storage multi-scenario configuration; (b) Mork et al. (2022) establish that thermal coupling is separable (one-pass sufficient) while only hydraulic coupling requires cooperative ADMM — and ThermaNexus gates hydraulic feasibility as a post-processing check, not a hard LP constraint; (c) Jakovetic et al. (2020) prove LP ADMM converges linearly (geometric rate), so even under extreme conditions (cold snap, storage SOC boundary active) at most 2 rounds are needed for convergence. NodeResponse already supports multi-round exchange. Sprint 5 plans a 2-round vs. full-system LP comparison to quantify the actual accuracy gap across all three scenarios.

**Zone definition**: Zones are defined manually in scenario JSON (default). An optional OPTICS density-based clustering mode (`auto_cluster: bool` in scenario config) automatically aggregates buildings into zones from coordinate and archetype data (Marquant et al., 2018). OPTICS does not require pre-specifying cluster count, handles non-spherical clusters, and identifies outliers — advantages over k-means for building stock with irregular spatial distribution. The Marquant et al. validation (100× speedup, <1% accuracy loss vs. manual zone definition on DH systems) is the primary empirical evidence for Concern 1 resolution. Sprint 5: `data/clustering.py` ~200 lines, optional config flag, falls back to manual zone definitions.

### thermanexus/ Package-Level Dependency Graph

```
config/          ← zero internal dependencies (Pydantic models only)
  ↓
physics/         ← depends on config/ (reads SourceParams, StorageParams, etc.)
  │                includes pinch.py — pre-optimization thermodynamic diagnostic (problem table algorithm)
  ↓
data/            ← depends on physics/ + config/
optimization/    ← depends on config/ + physics/ (NOT on data/)
  ↓
control/         ← depends on optimization/ + physics/
analysis/        ← depends on config/ + physics/ (pure functions, no Pyomo references; usable both pre- and post-optimization)
visualization/   ← depends on analysis/ (matplotlib only, NOT used by app/)
```

**Hard rules**:
1. `physics/` must not import from `optimization/` — physical models do not depend on LP formulations. `physics/pinch.py` is pure thermodynamics (problem table algorithm, O(N log N)), callable before any LP is built.
2. `analysis/` must be pure functions: take data in, return numbers out. No Pyomo model references. Callable both pre-optimization (e.g., GSM storage sizing lower bound as warm-start hint) and post-optimization (e.g., LMP decomposition of LP dual variables, cost breakdown).
3. Each `__init__.py` exports exactly the public API; internals `_`-prefixed
4. All constraint factories are self-contained: accept model + config → add variables and constraints → return dict of added variables

### Frontend Component Architecture

Components are pure: `(props) => JSX`. They never fetch data directly — data is loaded via hooks in the page and passed as props. `lib/api.ts` is the single entry point for all backend communication.

**Coordinated multiple views (CMV)**: The 9 dashboard charts are not independent panels — they share a centralized selection state that enables cross-filtering:

```typescript
// React Context in Dashboard page — consumed by all 9 chart components
interface DashboardSelection {
  selectedZone: string | null;        // brushing: one zone highlighted → all charts follow
  selectedParetoPoint: number | null; // click Pareto scatter → DispatchChart shows that solution
  hoveredHour: number | null;         // hover DispatchChart time axis → StorageChart syncs
  timeRange: [number, number];        // zoom in StorageChart → DispatchChart + HeatmapChart follow
  comparisonScenario: string | null;  // EmissionChart comparison mode: overlay second scenario
}
```

Each chart component receives `selection: DashboardSelection` and `onSelectionChange: (s: DashboardSelection) => void` as props. The page owns the Context + reducer; charts are stateless consumers. When a user brushes a zone in CapacityChart, all 9 charts re-render with that zone highlighted — no component-to-component communication, only Context dispatch.

**Design rationale**: Domain-expert judges (CABR engineers) assess physical plausibility before economic optimality. The dashboard must support: (a) select a zone → see its technology mix, dispatch profile, storage SOC, and cost breakdown simultaneously across 4+ charts; (b) click a Pareto point → see the corresponding capacity allocation and dispatch; (c) brush a time range → all time-series charts zoom in sync. The CMV pattern (Roberts, 2007; Heer & Shneiderman, 2012) is the established visual analytics architecture for this workflow. The shared Context is defined in Sprint 3 before any chart component is implemented — retrofitting CMV after charts are built requires restructuring all 9 components' props.

**Component isolation rule**: No component imports from another component's internal state or hooks. Shared state (selection, scenario data) flows through the page-level Context; shared utilities live in `lib/`. Chart components share a common data interface (`types/scenario.ts`) but no common base class — each is an independent file modifiable without touching others.

### Analysis Module Design Notes

Analysis modules (`thermanexus/analysis/`) are pure functions — take data in, return numbers out, no Pyomo references. Callable both pre- and post-optimization.

**LMP decomposition** (`economics.py`, ~50 lines): `decompose_marginal_price(model, node_i) → (λ_energy, λ_congestion, λ_loss)`. Extracts three dual components already present in the LP solution — the sum equals `NodeResponse.marginal_price`. Enables diagnostic interpretation: if congestion dominates, invest in pipe capacity; if energy dominates, invest in local generation; if loss dominates, reduce transport distance. Pure post-processing from LP dual variables (Schweppe et al., 1988; Troitzsch et al., 2020).

**GSM storage sizing lower bound** (`storage_bound.py`, ~150 lines): Analytical formula for minimum storage capacity at each network level from the guaranteed-service model (Graves & Willems, 2000): `SOC_min = k × σ_demand × √(τ_pipe + τ_charge)`, where *k* is the safety factor and σ_demand is demand standard deviation. Provides warm-start values for the investment LP and a sanity check — if LP-chosen storage is far below the GSM bound, flag for review. Runs in milliseconds, zero solver cost.

**Parametric sensitivity with causal assumptions** (`sensitivity.py`):

```python
def parametric_sweep(
    model: PyomoModel,
    param_name: str,
    values: list[float],
    held_constant: dict[str, float] | None = None,
    causal_assumptions: CausalGraph | None = None,  # optional, Sprint 5+
) -> SensitivityResult: ...
```

`CausalGraph` is a lightweight placeholder (DAG adjacency list) — optional, defaults to `None` (no causal structure assumed). When provided, it identifies which parameter combinations are causally valid (share no unobserved confounders per the DAG) and which are physically impossible despite being mathematically solvable by the LP. Zecevic et al. (2024) proved LP parameterizations inherit confounding from the underlying structural causal model — sensitivity results for confounded parameter pairs should be reported as "conditional on [held-constant assumptions]" rather than as unconditional causal effects. The causal graph is conceptual documentation (one diagram in the report) during the competition; the `CausalGraph` parameter in the API ensures the interface is ready for real-world data post-competition without breaking changes.

---

## 3. Three Distinctive Features (Plugin Architecture)

Each feature is an **optional module** activated via config flags. Constraint factories check for existence before injecting.

### 3.1 Flexibility Retrofit (电厂灵活性改造)

**Config** (`SourceParams` additions):
```python
retrofit_ramp_max: float | None = None       # max ramp rate after retrofit (%/h)
retrofit_ramp_cost: float | None = None       # CNY per 1%/h improvement per MW
retrofit_min_load_min: float | None = None    # min achievable load ratio after retrofit
retrofit_min_load_cost: float | None = None   # CNY per 1% reduction per MW
```

**Optimization** (`thermanexus/optimization/retrofit.py`):
- New variables: `x_retrofit_ramp[i]`, `x_retrofit_min_load[i]` (continuous, within bounds)
- `add_retrofit_variables(model, sources)` — adds variables for sources with retrofit config
- `add_retrofit_costs(model, sources)` — returns cost expression for objective
- `add_ramp_constraints` reads `model.x_retrofit_ramp` if present, else uses fixed param
- `add_capacity_constraints` reads `model.x_retrofit_min_load` if present, else uses fixed param

### 3.2 Thermochemical Storage (高温热化学储能)

**Physics** (`thermanexus/physics/storage.py` addition):
```python
class ThermochemicalStorage:
    self_discharge_per_h: float = 0.0001      # ~0.01%/h, near-zero
    roundtrip_efficiency: float = 0.75         # thermochemical conversion loss
    T_charge_threshold: float = 150.0          # requires high-grade heat source
    T_discharge_threshold: float = 80.0        # delivers medium-grade heat
    energy_density_kWh_per_m3: float = 500.0   # vs pit: ~60
    capex_per_kWh: float = 1200.0              # high CAPEX, near-zero volume cost
```

**Optimization**:
- Extends `add_storage_dynamics` — same charge/discharge/SOC pattern, different params
- Extends `add_exergy_constraints` — only high-grade sources (coal_chp, biomass_boiler) can charge thermochemical storage; discharge available for medium-grade demand
- Cost component injected into `build_cost_objective`

### 3.3 Carbon Capture (碳捕集)

**Physics** (`thermanexus/physics/capture_unit.py`):
```python
class CarbonCaptureUnit:
    capture_rate_max: float = 0.90
    regeneration_heat_MWh_per_tCO2: float     # 0.5–1.5, parasitic heat load
    heat_recovery_fraction: float = 0.65      # fraction of regeneration heat recoverable to DH (Beiron 2023: 64–67%)
    electricity_MWh_per_tCO2: float
    capex_per_tCO2_per_h: float
    opex_per_tCO2: float
```

Net parasitic heat: `regeneration_heat × (1 − heat_recovery_fraction)`. The 65% default is from Beiron et al. (2023) measured MEA post-combustion capture on biomass CHP in Västerås — 1.0 MWh/tCO₂ regeneration heat, ~0.65 MWh recoverable to DH via heat exchangers.

**Optimization** (`thermanexus/optimization/capture.py`):
- `add_capture_variables(model, sources_with_capture)` — `x_capture_rate[i,t]`
- `add_capture_constraints(model, sources)` — regeneration heat reduces effective output, electricity consumption
- `add_capture_costs(model, sources)` — returns CAPEX + OPEX + parasitic cost expression
- `build_emission_objective` — net emissions after capture
- Capture is NOT a separate Pareto dimension; it is an internal decision variable within each cost-emission point

### Feature Activation Pattern

In `build_investment_model()`:
```python
# Core (always)
add_capacity_constraints(model, config)
add_thermal_balance(model, config)
add_storage_dynamics(model, config)
# ...

# Optional features — each checks config internally
if any(s.retrofit for s in config.sources):
    add_retrofit_variables(model, config.sources)
    cost_components.append(add_retrofit_costs(model, config.sources))

if any(s.capture for s in config.sources):
    add_capture_variables(model, config.sources)
    add_capture_constraints(model, config.sources)
    cost_components.append(add_capture_costs(model, config.sources))

# Objective assembled from components
objective = base_cost + sum(c for c in cost_components)
```

### 3.4 LLM-Assisted Scenario Editor (AI 辅助场景编辑)

Natural-language scenario editing via LLM function calling. The browser sends user messages to a backend proxy (`POST /llm/chat`), FastAPI forwards them to the LLM API using credentials from Docker Compose environment variables, and tool calls return to the browser for execution against React state. API keys are never exposed to the browser.

**Architecture**:

```
User input "增加一个光热发电站给高新区供热"
  → LLMChat → POST /llm/chat (FastAPI proxy)
    → FastAPI forwards to LLM API (baseUrl + apiKey from env vars, tools from scenario-tools.ts)
      → LLM returns function call: add_heat_source({zone: "高新区", type: "solar_thermal", capacity: 50})
    ← FastAPI relays tool call back to browser
  → scenario-tools.ts: Zod validates args → pure function mutates Scenario state
    → React re-renders: network graph + dashboard charts update
  → tool result sent back to LLM via proxy → LLM may chain another tool or return text reply
  → LLMChat shows: user message + tool execution card + LLM confirmation
```

**New files**:

```
api/routes/llm.py              # POST /llm/chat proxy — reads LLM_BASE_URL, LLM_API_KEY from env, forwards request
app/src/lib/llm.ts             # Browser-side: calls POST /llm/chat (not LLM API directly), returns {messages, scenario}
app/src/lib/scenario-tools.ts  # 12 tool definitions (JSON Schema sent to LLM) + pure Zod-validated executors
app/src/components/llm/LLMChat.tsx     # Chat interface: message list, input, tool call collapsed cards
app/src/components/llm/LLMSettings.tsx # Model selector only (no credentials — those live in docker-compose.yml)
app/src/components/llm/LLMDiff.tsx     # Optional: before/after scenario diff on each tool call
```

**Docker Compose environment variables**:

```yaml
environment:
  LLM_BASE_URL: "https://api.openai.com/v1"   # or any OpenAI-compatible endpoint
  LLM_API_KEY: "${LLM_API_KEY}"                # from host env or .env file
  LLM_MODEL: "gpt-4o"                          # default model (user can override in settings)
```

**Twelve tools** — each tool = one JSON Schema definition + one pure executor `(Scenario, args) → Scenario`:

| Tool | Purpose |
|---|---|
| `list_current_config` | Read current scenario state (LLM needs this to know what exists before changing it) |
| `add_zone` | Add zone: name, building archetypes, floor area |
| `remove_zone` | Remove zone by id or name |
| `add_heat_source` | Enable/configure heat source: type, capacity, zone assignment, retrofit/capture overrides |
| `modify_heat_source` | Modify source params: capacity, ramp rate, cost |
| `remove_heat_source` | Disable heat source |
| `add_pipe` | Add pipe: from_zone, to_zone, diameter, length, roughness |
| `remove_pipe` | Remove pipe by endpoints |
| `add_storage` | Enable/configure storage: type, capacity, power, thermochem params |
| `modify_parameter` | Modify global params: electricity price, emission factor, discount rate, comfort range |
| `set_temporal` | Modify temporal params: heating season dates, typical day count |
| `set_optimization` | Modify optimization params: Pareto points, solver timeout |

Executor pattern (pure function, Zod-validated):
```typescript
// scenario-tools.ts
import { z } from "zod";

const AddZoneArgs = z.object({
  name: z.string().min(1).max(50),
  building_type: z.enum(["residential_heavy", "residential_light", "commercial", "industrial", "southern_residential", "southern_commercial"]),
  floor_area_m2: z.number().min(10000).max(1e7),
});

function executeAddZone(scenario: Scenario, args: z.infer<typeof AddZoneArgs>): Scenario {
  // Immutable update: spread to trigger React re-render
  return {
    ...scenario,
    spatial: {
      ...scenario.spatial,
      zones: [...scenario.spatial.zones, { id: crypto.randomUUID(), name: args.name, ... }],
    },
  };
}
```

**Browser-side function calling loop** (`llm.ts`, ~50 lines):
```typescript
async function sendMessage(
  scenario: Scenario, userMessage: string, model: string
): Promise<{ messages: ChatMessage[]; scenario: Scenario }> {
  let currentScenario = scenario;
  const messages: ChatMessage[] = [{ role: "user", content: userMessage }];

  while (true) {
    const response = await fetch(`/api/llm/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model, messages, tools: TOOL_DEFINITIONS }),
    });
    const data = await response.json();
    const choice = data.choices[0];

    if (choice.finish_reason === "stop") {
      messages.push(choice.message);
      return { messages, scenario: currentScenario };
    }

    for (const tc of choice.message.tool_calls) {
      const tool = TOOLS[tc.function.name];
      const args = JSON.parse(tc.function.arguments);
      const validated = tool.schema.parse(args);
      currentScenario = tool.execute(currentScenario, validated);
      messages.push({ role: "tool", tool_call_id: tc.id, content: "success" });
    }
  }
}
```

**Backend proxy** (`api/routes/llm.py`, ~40 lines):
```python
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
import os, httpx

router = APIRouter()
LLM_BASE_URL = os.environ["LLM_BASE_URL"]
LLM_API_KEY = os.environ["LLM_API_KEY"]

@router.post("/llm/chat")
async def llm_chat(request: Request):
    body = await request.json()
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"{LLM_BASE_URL}/chat/completions",
            headers={"Authorization": f"Bearer {LLM_API_KEY}"},
            json=body,
        )
    return JSONResponse(content=resp.json())
```

**Design decisions**:

- **Zod validation**: LLM-generated arguments are untrusted. Every tool call passes through Zod before execution. Failed validation returns error to LLM for retry.
- **Credentials in Docker Compose**: `LLM_BASE_URL` and `LLM_API_KEY` are set via environment variables in `docker-compose.yml`. API key is never exposed to the browser.
- **Tool execution in browser**: Tools mutate React Scenario state directly — no backend involvement in state management. Only the LLM API call is proxied.
- **LLMSettings simplified**: User only selects model name (default from `LLM_MODEL` env var). No credential input fields.
- **Immutable state updates**: All tool executors return new Scenario objects (spread pattern). React re-renders all dependent components on reference change.
- **Rewind (per-tool-call revert)**: Each tool execution pushes a `{scenario, description, messageIndex}` snapshot onto a stack. The user can click "↩ Rewind" to revert.
- **Provider compatibility**: Works with any OpenAI-compatible `/chat/completions` endpoint. Tested targets: OpenAI, DeepSeek, Qwen, GLM.

**Implementation timing**: Sprint 5 (Aug 3–16) as an enhancement feature. Not on the critical path — the core editor (ScenarioForm) already provides form-based scenario editing. LLM chat is an alternative interaction mode that strengthens the digital tool narrative for judging.

---

## 4. Constraint Suite (10 Factories)

All factories are pure functions: `(model: ConcreteModel, config/instances) → dict[str, Var]`.

| # | Factory | Module | Active In | Description |
|---|---|---|---|---|
| 1 | `add_capacity_constraints` | constraints.py | All | Source capacity bounds, existing + new, retrofit min_load if present |
| 2 | `add_thermal_balance` | constraints.py | All | Supply = demand + network loss + storage charge − discharge + capture parasitic heat |
| 3 | `add_storage_dynamics` | constraints.py | All | SOC[t+1] = SOC[t]·(1−σ) + η_ch·P_ch − P_dis/η_dis, all 3 storage types |
| 4 | `add_network_constraints` | constraints.py | All | Bidirectional pipe transfer, pipe heat loss, node pressure balance, pump power, hydraulic feasibility (gated: skipped if pipe diameter data absent) |
| 5 | `add_ramp_constraints` | constraints.py | All | |P[t] − P[t−1]| ≤ ramp_rate·P_capacity, retrofit ramp if variable present |
| 6 | `add_exergy_constraints` | constraints.py | All | 3-grade matching (high/medium/low), thermochemical charge restricted to high-grade sources |
| 7 | `add_comfort_constraint` | constraints.py | Operation + MPC | 1R1C building dynamics, indoor T ∈ [T_min, T_max] |
| 8 | `add_tree_constraints` | distribution.py | All | Secondary radial tree: parent→child flow direction fixed, per-zone mini LP |
| 9 | `add_carbon_capture_constraints` | capture.py | All (when capture enabled) | Capture rate bounds, regeneration heat parasitic load, net emission accounting |
| 10 | `add_siting_constraints` | constraints.py | All | Reads per-zone `siting` caps (solar/water-source/waste-heat/ATES/BTES); unavailable tech → zero cap |

---

## 5. Technology Catalog (8 Sources + 4 Storage Types)

### Heat Sources

| Source | Grade | Type | Retrofit Eligible | Capture Eligible | Key Behavior |
|---|---|---|---|---|---|
| coal_chp | high | existing | ✓ (ramp + min load) | ✓ | Must-run, ramp 3%/h, min load 40% |
| gas_boiler | high | existing, peaking | — | ✓ | Ramp 50%/h, min load 10% |
| air_source_hp | medium | new | — | — | COP = f(T_ambient), 2D SOS2 |
| water_source_hp | medium | new | — | — | Stable COP, needs water source |
| solar_thermal | low | new | — | — | Day only, winter-low CF |
| industrial_waste_heat | low | new | — | — | Stable, industrial schedule |
| biomass_boiler | medium | new | — | ✓ | Carbon-neutral fuel, high OPEX |
| electric_boiler | low | new | — | — | η≈0.99, full range, fast ramp |

### Storage (ordered by Chinese deployment maturity)

| Storage | Type | RTE | Self-Discharge | C-Rate | Energy Density | GIS Gate | Can Charge From | Chinese Deployment |
|---|---|---|---|---|---|---|---|---|
| water_tank (TTES) | diurnal | 88% | 0.2%/h | 0.3 | ~60 kWh/m³ | None | Any source | SPIC ~100,000 m³ cumulative |
| pit_storage (PTES) | seasonal, default | 62–75% | 0.03–0.05%/h | 0.02 | ~60 kWh/m³ | None | Any source | Jinan Tangye 81,000 m³ (2024), Huangdicheng 23,000 m³ (2018) |
| borehole (BTES) | seasonal, GIS-gated | ~70% | 0.02–0.03%/h | — | ~60 kWh/m³ | `borehole_available` | Any source | Chifeng 468 boreholes (2016, world's largest HT-BTES) |
| aquifer (ATES) | seasonal, GIS-gated | 60–80% | 0.03–0.05%/h | 0.2 | ~60 kWh/m³ | `aquifer_available` | Any source | Shanghai Flower Port (2015) |
| thermochemical | seasonal, future | 75% | ~0.01%/h | 0.05 | ~500 kWh/m³ | None | High-grade only | ZJU/Tsinghua pilot scale, no DH deployment |

---

## 6. Piecewise Linearization Strategy

All nonlinearities handled via continuous LP formulations — no binary variables.

| Nonlinearity | Method | Module | Grid |
|---|---|---|---|
| Heat pump COP = f(T_ambient, T_supply) | 2D SOS2 bilinear | piecewise.PiecewiseLinear2D | 3×3 or 5×5 |
| CHP electric-thermal feasible region | Convex polygon | piecewise.ConvexHull | 4–8 vertices |
| Pipe heat loss (exponential decay) | 3–5 linear segments | piecewise.SegmentedPipe | 3–5 segments |
| Storage temperature stratification | Two-node hot/cold | piecewise.TwoNodeStorage | 2 nodes |
| Pipe pressure loss (quadratic) | 1D SOS2 (3 segments) | piecewise.PiecewiseLinear1D | 3 segments |
| General 1D nonlinearity | SOS2 | piecewise.PiecewiseLinear1D | variable |

Piecewise classes are standalone dataclasses validated in `__post_init__`. Integration: constraint factories accept optional `piecewise_params: PiecewiseLinear1D | PiecewiseLinear2D | ...` — when provided, use piecewise constraints; when None, fall back to simpler linear approximation. This preserves backward compatibility with old code.

Each piecewise class exposes two forward-looking methods for iterative refinement (Sprint 5):

```python
class PiecewiseLinear1D:
    # ... existing: evaluate(x), to_pyomo_constraints(model, x_var, y_var) ...

    def approximation_error(self, x_val: float, y_val: float) -> float:
        """Return |y_val − piecewise(x_val)| / max(|y_val|, 1e−6)."""
        ...

    def refine_at(self, x_new: float):
        """Insert a new breakpoint at x_new, recompute segment data."""
        ...
```

These methods are trivial to implement (~5 lines each) but enable an adaptive breakpoint refinement wrapper (Shao et al., 2024): start with 2 breakpoints, solve LP, check approximation error at the optimal point, add breakpoints only where error exceeds threshold, re-solve. Typically converges in 2–3 iterations with far fewer total breakpoints than a uniform grid, reducing auxiliary variables by an estimated 15–30% in the investment LP.

### 6.1 Hydraulic Feasibility Model

Pump electricity is 2–5% of heat delivered in large DH networks. Ignoring it inflates system efficiency and misses a hard physical constraint: whether flow can physically reach the farthest node. The model adds pressure loss and pump work without leaving the LP framework.

**Physical model**:

```
ΔP = f · (L/D) · (ρ·v²/2)     # Darcy-Weisbach
v ∝ ṁ / D²                     # flow velocity
→  ΔP ∝ ṁ² / D⁵               # pressure drop quadratic in mass flow, quintic in diameter
```

`PipeSegment` extended with:
```python
roughness_mm: float = 0.1
diameter_mm: float            # inner diameter
length_m: float
fluid_density_kg_per_m3: float = 975.0  # hot water at supply temp
pump_efficiency: float = 0.72
```

**Piecewise linearization**: ΔP(ṁ) is convex and monotonically increasing. Three linear segments capture the operating range with <3% error. The same `PiecewiseLinear1D` class handles the SOS2 formulation — no new infrastructure needed.

**Pump power**: P_pump = ṁ × ΔP / (ρ × η_pump). Since ΔP is already piecewise-linear in ṁ, pump power becomes a sum of segment-weighted linear terms. This enters `build_cost_objective` as electricity consumption and `build_emission_objective` via grid emission factor.

**Hydraulic feasibility constraints** (in `add_network_constraints`):

1. **Node pressure balance** (Kirchhoff for each zone node):
   ```
   P_node[j] = P_node[i] − Σ ΔP_pipe(ṁ_ij)     # pressure drops along each path
   ```

2. **Pressure bounds**:
   ```
   P_min ≤ P_node[j] ≤ P_max_pump     # sufficient pressure at farthest node, pump head limit
   ```

3. **Flow direction consistency**: If ṁ_ij > 0, then P_node[i] > P_node[j]. The bidirectional flow variable already encodes direction; pressure gradient aligns with flow sign:
   ```
   ΔP_ij ≥ 0 if ṁ_ij ≥ 0     # pressure drops in flow direction
   ```
   Implemented as: `ΔP_ij ≥ (ṁ_ij / M) × ΔP_min` with M a large constant (big-M without integers — continuous relaxation is tight enough for this monotone relationship).

4. **Aggregated subtree hydraulic impedance**: The `NodeResponse.hydraulic_resistance` field propagates equivalent impedance upward. A subtree with known pipe topology computes one scalar `R_eq` such that ΔP_subtree = R_eq × ṁ_subtree² at the boundary. Parent graph treats the subtree as a single pipe segment with that impedance.

**Integration**: Hydraulic constraints are added inside `add_network_constraints` (factory #4). They are gated: if `PipeSegment` instances lack diameter data, hydraulic constraints are skipped — the model degrades gracefully to thermal-only mode.

**Known limitation — meshed networks**: The pressure balance formulation `P_node[j] = P_node[i] − Σ ΔP_pipe` assumes tree (radial) topology where each node has one parent. For meshed primary networks, loop equations `Σ ΔP around each independent cycle = 0` are required. Current implementation applies full hydraulic feasibility only to radial subnetworks (distribution trees); primary meshed network hydraulics are verified post-hoc from the LP flow solution rather than constrained within the LP. This is standard practice in DH optimization literature (sequential thermal-hydraulic solve) and documented in the report methodology section.

**Decoupled thermal-hydraulic architecture**: The LP solves thermal dispatch (mass flows, heat injection) and treats pump power as a continuous proxy function of flow. Pressure drops and pump electricity are computed post-solve from the LP mass flow solution — not co-optimized inside the LP. This decoupling introduces ≤5% pump power estimation error relative to fully coupled pressure-temperature iteration (Liu et al., 2023). The error is acceptable at the investment-planning scale: pump energy is <15% of system cost, so total cost error is <0.75%. For MPC operation, the continuous pump proxy (no binary ON/OFF variables) is consistent with the pure-LP design — discrete pump scheduling would require MILP, which WDS literature universally uses but which would break the LP-only architecture. All hydraulic analysis methods (pressure drop, pump power, feasibility check) are in `physics/network.py` as public methods with clearly documented thermal vs. hydraulic interface separation.

### 6.2 MPC Test Scenarios

MPC must be verified across the full behavioral diversity of buildings and CHP across time scales. Exhaustive enumeration (N archetypes × M time scales × K CHP modes) is unnecessary — four canonical test weeks cover the extreme conditions that stress the controller.

**Building thermal behavior diversity** — same 1R1C model, different excitation sources across time scales:

| Time Scale | Excitation | MPC Challenge |
|---|---|---|
| Intra-day | Solar gain + night cooling + occupancy schedule | Pre-charge before evening peak; avoid overshoot at dawn |
| Intra-week | Weekday vs. weekend occupancy | Monday recovery after weekend setback — controller must heat early |
| Intra-season | Outdoor temperature trend | Maintain SOC at mid-range; avoid draining seasonal storage too early |
| Cross-season | Heating startup/shutdown vs. deep winter | Seasonal storage charge timing — start filling in shoulder season |
| Holiday | 7-day Spring Festival low occupancy + possible cold snap | Long low-load period then rapid recovery; different from ordinary weekend |

**Building archetype sensitivity** — heavy (τ ~150h) barely responds to intra-day fluctuations but dominates cross-season behavior; light (τ ~40h) shows strong diurnal response. Tests must include both.

**CHP heat-power coupling diversity** — feasible region is constant (convex hull), but electricity price and power demand vary by time, changing the opportunity cost of heat output:

| CHP Condition | Power Demand | Consequence |
|---|---|---|
| Winter morning/evening peak | High | Must-run at full output → heat may exceed demand → storage must absorb |
| Winter night | Low | Min load constraint → heat output floor → heat pump must fill gap |
| Shoulder season | Medium-low | Low heat + low power → CHP may shut down or run at minimum |
| Extreme cold + holiday | Low (industry off) | Power demand collapses → heat-power decoupling stress is maximal |

**Four canonical test weeks** (each 168h MPC rolling simulation, 48h lookahead, 1h step):

| Test Week | Archetype | Scenario | CHP Condition |
|---|---|---|---|
| **Winter Peak** | Heavy + Light | Sustained −15°C, normal occupancy | Full output, heat & power both peak |
| **Shoulder** | Heavy | Outdoor warming, heat demand lower than forecast | Medium power, heat output forced > demand |
| **Holiday Cold Snap** | Light | Low occupancy × −10°C | Low power demand, high heat demand — maximum decoupling stress |
| **Startup** | Heavy | Season start, building cold-soaked, SOC=0 | Rapid heating needed; no stored energy available |

**Verification criteria** (LP-mode and NN-mode share criteria 1–4; criterion 5 is NN-mode only):

1. Indoor temperature T ∈ [18, 22]°C for all zones, all hours
2. CHP (P_e, P_h) within convex hull feasible region at every hour
3. Storage SOC never at 0% or 100% boundary for more than 6 consecutive hours
4. Pump work + pipe heat loss within 5% of design value
5. **(NN mode only)** Under ±3°C forecast error injection, projected NN dispatch still satisfies criteria 1–4

LP-mode MPC is guaranteed to satisfy constraints (perfect-information LP at each step) — the test verifies no implementation bug. NN-mode verification focuses on equivalence: does the NN output, after projection LP correction, match the LP solution within 2% in total cost and within 0.5°C in indoor temperature trajectory?

Total test runtime: 4 test weeks × 2 modes × 168 steps/week (1h control cycle) — LP mode ~84s per week, NN mode ~2.5s per week. Entire MPC test suite completes in <10 minutes — suitable for CI.

These four weeks are drawn from the three competition scenarios (Winter Peak + Startup from northern large city; Shoulder from southern new build; Holiday from northern small city), ensuring scenario coverage and test parsimony.

### 6.3 Neural Network Architecture

Two networks form the MPC acceleration chain. LP generates perfect training data; NNs learn the mapping from state to dispatch; ONNX models are loaded by FastAPI at startup. LP-mode MPC (0.5s per step) is the always-correct fallback.

#### Load Forecaster: Temporal Fusion Transformer

Replaces the earlier LSTM design. TFT's variable selection networks and multi-head attention explicitly model heterogeneous inputs across multiple time scales — intra-day patterns (solar, occupancy), intra-week patterns (weekday/weekend), seasonal trends, and holiday effects — without manual feature engineering.

| Parameter | Value |
|---|---|
| Architecture | TFT: 4 attention heads, 4 layers, hidden_dim=256 |
| LSTM encoder | 2 layers, hidden=256 (processes known inputs + observed target) |
| Variable selection | Gated Residual Network per input group (static, known-future, observed-past) |
| Output | 48h hourly demand forecast, quantile outputs (P10/P50/P90) for stochastic MPC |
| Parameters | ~5M |
| ONNX size | ~12.5MB (fp16 quantized) |
| Training data | Operation LP 3624h dispatch + meter noise injection (±2% σ) + weather perturbations |
| Training | 200 epochs, AdamW, ReduceLROnPlateau, pinball loss (quantile regression) |

Rationale for TFT over LSTM: (a) variable selection gates prevent the model from over-indexing on a single noisy input; (b) multi-head attention captures distinct time scales in different heads — one head learns diurnal, another seasonal; (c) quantile outputs give MPC a forecast distribution, not just a point estimate, enabling robust constraint satisfaction under uncertainty. The implementation uses `pytorch-forecasting` with ONNX export via `torch.onnx.export` — a well-tested path.

#### Dispatch Policy: Residual MLP

Flat vector input → flat vector output. No recurrence — the TFT has already encoded temporal context into the 48h forecast. Feedforward architecture with residual connections prevents vanishing gradients in deeper layers.

| Parameter | Value |
|---|---|
| Architecture | ResMLP: 5 residual blocks, hidden_dim=512, LayerNorm, GELU |
| Input dim | ~80 (48h forecast × quantiles + current SOC × |S| + indoor T × |Z| + time features) |
| Output dim | ~30 (8 sources × Z zones dispatch + storage charge/discharge) |
| Residual block | Linear(512→512) → LayerNorm → GELU → Linear(512→512) → LayerNorm → + skip |
| Output layer | Linear(512→30) → Sigmoid → scale to [0, P_max] |
| Parameters | ~1.3M |
| ONNX size | ~2.6MB (fp16 quantized) |
| Training data | MPC LP run ~10,000 times with varied initial SOC, weather, and demand profiles |
| Training | 500 epochs, MSE loss + constraint violation penalty (augmented Lagrangian), AdamW |

Rationale for ResMLP over Transformer policy: dispatch is a one-shot mapping from state to action — no sequential dependency between the 1h control steps (they are decided simultaneously from the same forecast). A deep MLP with residual connections provides sufficient capacity for this mapping (~10K training samples × 30 output dims = 300K data points, well-matched to 1.3M params). The projection LP (≤100 vars, <5ms in HiGHS or cvxpy) corrects any residual constraint violation after NN output — this is the DC3 pattern (Donti et al., 2021).

**Epistemological boundary**: Both TFT and ResMLP are trained on LP-generated data — they learn "what LP considers optimal," not what a physical system would truly optimize. LP is our best available physical model, but its fidelity limits NN prediction quality. This is not a defect (we have no more accurate benchmark) but should be noted in the report: NN-accelerated MPC inherits LP model assumptions, and accuracy claims are relative to LP, not to physical truth.

#### MPC Inference Chain (server-side, every 1h control step)

FastAPI loads both ONNX models at startup via Python ONNX Runtime. Each MPC step:

```
weather + meter data (72h history)
  → LoadForecasterTFT (ONNX Runtime Python, fp16)
    → 48h demand forecast (P10/P50/P90 quantiles)
      → Robust MPC: P90 as thermal balance RHS (conservative — guarantees comfort under +2σ demand)
      → Cost reporting: P50 as expected cost baseline
      → MPCPolicy ResMLP (ONNX Runtime Python, fp16, trained on P50)
        → 1h dispatch (continuous values)
          → Projection LP (~100 vars, HiGHS)
            → feasible 1h control signals (P90 demand already incorporated as constraint bound)
```

Quantile-aware MPC rationale (Ni et al. 2024): P90 demand as constraint bound ensures indoor T ∈ [18,22]°C even under forecast error. P50 for cost accounting avoids inflating the reported objective with conservative dispatch. The projection LP receives P90 demand on the thermal balance RHS and P50 for the cost term — one LP solves both.

NN mode <15ms per step. LP-mode MPC (48h window, ~5K vars, <0.5s) is the always-correct fallback. A one-week simulation (168 steps) takes ~84s in LP mode, ~2.5s in NN mode. Both modes run server-side; the browser requests MPC steps via HTTP and renders results.

#### Theoretical Foundation: NN+LP as Predictive Safety Filter

The NN+LP architecture ThermaNexus uses is not an ad-hoc engineering solution — it is a recognized architecture in control theory with formal guarantees, independently developed in robotics and process control:

**Existence proof (Bemporad et al., 2002)**: For constrained linear systems, the optimal MPC policy is exactly piecewise affine (PWA) on polytopes — the PWA function can be pre-computed offline as a lookup table ("explicit MPC"). ReLU networks are universal approximators of PWA functions (Chen et al., 2018). Therefore ResMLP is the correct function class for approximating the optimal dispatch policy — not an arbitrary architectural choice.

**Predictive safety filter (Wabersich et al., 2021; Hewing et al., 2020)**: The learned policy proposes actions; an MPC-based safety filter certifies or modifies them to guarantee constraint satisfaction. This is structurally identical to ThermaNexus's ResMLP → Projection LP chain. The safety filter provides recursive feasibility: if the projection LP is feasible at step *t*, it remains feasible at *t*+1 under the proposed policy. Hewing et al. classify this as category (c) in the learning-based MPC taxonomy — learned policy + optimization-based safeguard — the most conservative and safest category.

**Architectural implication**: The NN+LP architecture has feasibility guarantees (projection LP ensures no constraint violation) and architectural correctness (Bemporad proves ResMLP is the right approximator class). It does not have an optimality guarantee — the trained ResMLP may produce feasible-but-suboptimal dispatch without detection. The LP fallback is the ultimate correctness backstop but is triggered only on constraint violation, not suboptimality. Closing this gap requires a dual network for optimality monitoring (Zhang et al., 2021; ~50K params) — deferred to Sprint 5 if capacity permits.

#### Uncertainty Handling Strategy

Uncertainty handling is abstracted behind a replaceable strategy to allow future upgrade from the current P90 simplification to principled tube MPC:

```python
class UncertaintyHandler(ABC):
    """Transforms forecast distribution into constraint bounds for MPC."""
    @abstractmethod
    def tighten_constraints(self, forecast: ForecastDistribution,
                            base_model: PyomoModel) -> PyomoModel: ...

class P90DemandSubstitution(UncertaintyHandler):
    """Current default: P90 demand on thermal balance RHS; P50 for cost reporting (Ni et al., 2024)."""
    ...

class TubeMPC(UncertaintyHandler):
    """Future (post-competition): constraint tightening from TFT forecast error distribution.
    Nominal trajectory from P50; tube radius ∝ forecast uncertainty; all constraints
    tightened by tube radius (Mayne et al., 2011; Gao et al., 2023)."""
    ...
```

P90 substitution is equivalent to a simplified tube MPC where the tube is applied only to the demand constraint and the tube radius is P90 − P50. The full tube MPC framework (Mayne et al., 2011) provides formal recursive feasibility and robust stability guarantees that P90 substitution lacks, at the cost of ~300 additional lines of constraint-tightening logic and uncertainty-set construction from TFT forecast error distribution. The `UncertaintyHandler` interface is present in the architecture from Sprint 4; `TubeMPC` implementation is post-competition scope. The report cites Mayne (2011) and Gao (2023) as the theoretical framework, positions P90 as a deliberate simplification, and notes the interface is implemented and ready for tube MPC upgrade.

---

## 7. Sprint Timeline

### Sprint 1: Migration + Contracts (Jun 11–21, 11 days)

**Gate**: 70 old tests pass in new structure; Next.js compiles (placeholder pages OK); TS type definitions locked

| Stream | Tasks |
|---|---|
| Python | Copy 21 files from `../CP-202611-orig/src/` to `thermanexus/`; global replace `src.` → `thermanexus.` imports; run 70 tests → all pass |
| Config | Copy 4 YAML configs; create `scenario.py` with `ScenarioModel` Pydantic + `scenario_to_config()` + `config_to_scenario()`; convert YAML → JSON |
| API | Define `api/schemas.py` (all request/response Pydantic models); define all 4 route function signatures with return types; lock API contract |
| Frontend | Finalize `app/src/types/scenario.ts` (mirror Pydantic models); install npm deps; verify `next build` succeeds; create missing component stub files |
| Infra | `requirements.txt` with all deps (Pyomo + HiGHS + PyTorch + FastAPI + uvicorn + onnx); `pyproject.toml`; `.venv` setup; git init with initial commit |

### Sprint 2: Core Extension (Jun 22 – Jul 5, 14 days)

**Gate**: `scripts/run_all.py --config config/default.json` produces correct optimization output

| Stream | Tasks |
|---|---|
| Python: physics | Wire `piecewise.py` into `constraints.py` (piecewise params → Pyomo SOS2/linear constraints); implement `distribution.py` (DistributionTree + build_tree_flow_lp + add_tree_constraints) |
| Python: optimization | Verify investment LP solves with new piecewise constraints; verify operation LP with full chronology; fix `compare_scenarios.py` BuildingArchetype param name bug |
| Python: data | Port weather, demand, clustering, loader with new import paths |
| Config | Validate JSON round-trip (scenario.json → ScenarioModel → Config → ScenarioModel → scenario.json); create `default.json` from `default.yaml` |
| API | Implement POST /scenario CRUD; implement POST /optimize (calls investment + operation LP) |
| Frontend | ScenarioForm component (JSON editor + preset selector); ScenarioList component; basic page layouts |
| Tests | Port all 70 old tests; add tests for piecewise.py integration; add tests for distribution.py |

### Sprint 3: End-to-End Closed Loop (Jul 6–19, 14 days)

**Gate**: Browser → API → LP solver → dashboard charts — complete loop demonstrable

| Stream | Tasks |
|---|---|
| Python | Any remaining constraint/optimization fixes found during integration; `scripts/run_all.py` consolidated from old `run_all.py` + `main.py` |
| API | POST /pareto (triggers ε-constraint); POST /mpc/run (LP mode, no NN yet); error handling, timeout handling |
| Frontend: charts | 9 Recharts components implemented: CapacityChart, DispatchChart, CostChart, EmissionChart, StorageChart, ParetoChart, SankeyChart, LoadDurationChart, HeatmapChart |
| Frontend: pages | Scenario page (upload + preset + form); Optimize page (trigger + progress + status); Dashboard page (all 9 charts with real data) |
| Frontend: lib | `api.ts` wired to all 4 endpoints; error handling; loading states |
| Integration | End-to-end test: upload scenario JSON → trigger optimize → poll status → view dashboard |

### Sprint 4: Intelligence Layer (Jul 20 – Aug 2, 14 days)

**Gate**: MPC server-side inference <15ms/step (NN mode); 48h rolling simulation maintains indoor T ∈ [18,22]°C for all zones under ±3°C forecast error

| Stream | Tasks |
|---|---|
| Python: forecast | `generate_training_data()` — Operation LP produces 3624h dispatch + inject meter noise → training pairs; `train_and_export()` — train Temporal Fusion Transformer (TFT, ~5M params), export `models/load_forecast.onnx` |
| Python: train | `generate_training_data_from_lp()` — Run MPC LP thousands of times with varied initial states; `train_and_export()` — train ResMLP policy network (~1.3M params), export `models/mpc_policy.onnx` |
| Python: mpc | `MPCController` — rolling horizon (48h lookahead, 1h control step), LP mode (baseline, always correct), NN mode (fast, + projection LP for feasibility). Both modes run server-side via ONNX Runtime Python |
| API: mpc | POST /mpc/run — FastAPI loads ONNX models at startup, runs inference, streams results to browser |
| Frontend: MPC | MPCDashboard (3-panel: dispatch window + indoor temp + storage SOC); MPCSlider (playback: ▶⏸ speed slider). Polls /mpc/run via api.ts |
| Three features | Retrofit module (retrofit.py); capture module (capture.py + capture_unit.py); ThermochemicalStorage in storage.py |

### Sprint 5: Multi-Scenario + Polish (Aug 3–16, 14 days)

**Gate**: All 3 scenarios produce correct results; `scripts/compare.py` outputs valid comparison table; test coverage ≥80%

| Stream | Tasks |
|---|---|
| Python | Run all 3 scenarios end-to-end; fix any scenario-specific issues; sensitivity analysis (parametric sweep); `scripts/compare.py` with fixed BuildingArchetype args |
| Python: features | Verify retrofit solves in all 3 scenarios; verify capture Pareto shifts correctly; verify thermochemical storage dispatch |
| Frontend: network | NetworkEditor (Cytoscape.js drag-drop pipe editor); FlowAnimation (WebGPU particle flow along pipes) — basic functional version |
| Frontend: LLM editor | `lib/llm.ts` (function calling loop); `lib/scenario-tools.ts` (12 tools: add/remove zone, heat source, pipe, storage; modify params); LLMSettings (baseUrl/api-key localStorage); LLMChat (messages + tool execution cards) |
| Frontend: polish | Multi-scenario comparison view; error states; loading states; responsive layout |
| Tests | Coverage push to ≥80%; integration tests for API endpoints; frontend component tests (incl. LLM tool executors) |

### Sprint 6: Documentation + Hardening (Aug 17 – Sep 14, 29 days)

**Gate**: All 5 deliverables submitted by Sep 15

| Stream | Tasks |
|---|---|
| Report (≤10K words) | Sections: Introduction + Literature + Model Formulation + Three Features + Optimization Results (3 scenarios) + Economic Analysis + Carbon Assessment + MPC Closed-Loop + Discussion + Conclusion |
| PPT | Team intro + Scenario overview + Technology roadmap + Key charts + Innovation highlights |
| Data deliverables | Input datasets (3 scenario JSONs + weather + building archetypes); output datasets (optimization results CSV + dispatch time series + Pareto points); field definitions document |
| Hardening | Error handling for all API endpoints; solver timeout recovery; input validation; edge cases (empty zones, extreme weather, infeasibility) |
| Testing | Final coverage report; fix all failing tests; performance benchmarks (investment LP <10s, operation LP <120s, MPC <0.2s) |
| Rehearsal | Dry-run demo; prepare for Nov oral defense questions |

---

## 8. Team Allocation

Three parallel workstreams. Each person belongs to one stream. Cross-stream coordination via locked API/TS contracts from Sprint 1.

### Python Core (5 persons: 4 energy + 1 math)

| Role | Owner | Modules |
|---|---|---|
| Physics lead | Energy | building.py, heat_source.py, storage.py, network.py, distribution.py, piecewise.py, capture_unit.py |
| Optimization lead | Math | constraints.py, investment.py, operation.py, pareto.py, solver.py, objectives.py, retrofit.py, capture.py |
| Data + Analysis lead | Energy | weather.py, demand.py, clustering.py, loader.py, economics.py, emissions.py, metrics.py, sensitivity.py |
| Control lead | Energy | mpc.py, forecast.py, train.py |
| Visualization + Scripts lead | Energy | plots.py, pareto_plot.py, sankey.py, run_all.py, demo.py, compare.py |

### API + Infra (2 persons: 1 energy + 1 math)

| Role | Owner | Responsibilities |
|---|---|---|
| API lead | Energy | schemas.py, 4 route files, main.py, CORS, error handling |
| Testing + Data lead | Math | pytest coverage ≥80%, CI configuration, scenario JSON construction, requirements.txt |

### Frontend (3 persons: 2 energy + 1 math)

| Role | Owner | Responsibilities |
|---|---|---|
| Charts lead | Energy | 9 Recharts components, shared data interface, multi-scenario comparison |
| MPC + Network lead | Math | ONNX Runtime Web integration, MPCDashboard, MPCSlider, NetworkEditor, FlowAnimation |
| Pages + Lib lead | Energy | 4 page routes, api.ts, onnx.ts, state management, layout |

**Sprint 1 exception**: All 10 persons converge on migration + contract locking. After Sprint 1, streams operate independently.

---

## 9. Key Design Decisions (Immutable)

1. **Pure LP with piecewise linearization** — no MILP, no binary variables. All nonlinearities via SOS2, convex hull, segmented pipe, two-node storage. **LP-MILP empirical gap verification**: A reduced-scenario comparison (`scripts/empirical_gap.py`, Sprint 5, ~200 lines) solves the same problem in LP (piecewise) and MILP (HiGHS MIP with binary unit commitment and integer pipe selection) on a 2-zone × 4-source × 24h reduction. The LP objective is expected within 1–2% of the MILP lower bound — direct quantitative evidence for the design choice. Note: the 2-zone reduced-scenario gap <2% cannot strictly prove the 6-zone gap is identically small, but provides empirical support. This complements the cross-disciplinary verdict: five independent fields (chemical process systems, power systems, supply chain, water networks, distributed optimization) converge on LP for structurally identical problems (see `ref/literature/analysis/04-cross-disciplinary.md` verdict table).

2. **Two-stage decomposition** — investment LP uses typical days (|T| = 6–24 days × 24h); operation LP validates full 3624h chronology. Never merge.

3. **Hierarchical network** — primary meshed graph (DistrictHeatingNetwork) + secondary radial tree (DistributionTree). Trees eliminate flow-direction variables; sub-tree LPs are independent and parallelizable.

4. **ε-constraint Pareto** — not weighted sum. Each point answers "cheapest way under emission cap ε_k". Warm-start from previous solve.

5. **Dual NN + LP loop** — Temporal Fusion Transformer (TFT, ~5M params) for 72h→48h load forecasting; Residual MLP (~1.3M params) for dispatch policy. Both trained on LP-generated data. Both exported to ONNX (fp16, ~12.5MB + ~2.6MB). FastAPI loads models at startup; server-side inference via ONNX Runtime Python, <15ms per MPC step. Projection LP (~100 vars) enforces physical feasibility. LP mode MPC (0.5s) is the always-correct fallback.

6. **Hourly resolution** — building envelope τ ~50–200h dominates; sub-hourly is physically meaningless.

7. **Three optional features as plugins** — flexibility retrofit, thermochemical storage, carbon capture. Activated by config flags. Constraint factories check existence before injecting. No feature code in core constraint files.

8. **No Streamlit** — full Next.js + TypeScript frontend.

---

## 10. Configuration System

**Primary format**: JSON (self-contained, single-file, all parameters to reproduce a run).

**Scenario JSON structure** (mirrors `thermanexus/config/scenario.py` `ScenarioModel`):

```json
{
  "meta": { "id": "...", "name": "...", "description": "...", "tags": [...] },
  "spatial": {
    "zones": [{ "id": "...", "name": "...", "building_archetypes": [...] }],
    "network": {
      "pipes": [
        {
          "from_zone": "...", "to_zone": "...",
          "length_m": 5000, "diameter_mm": 400, "roughness_mm": 0.1,
          "heat_loss_coefficient_W_per_mK": 0.8
        }
      ],
      "pump_max_head_m": 50, "pump_efficiency": 0.72
    }
  },
  "temporal": { "heating_season": { "start": "MM-DD", "end": "MM-DD" }, "time_resolution_h": 1, "n_typical_days": 12 },
  "comfort": { "T_min": 18, "T_max": 22 },
  "economic": { "discount_rate": 0.05, "fuel_prices": {...}, "electricity_price_CNY_per_MWh": 600, "grid_emission_factor_tCO2_per_MWh": 0.58 },
  "network_params": { "supply_temp_C": 110, "return_temp_C": 50, "ground_temp_C": 10 },
  "technologies": {
    "sources": {
      "coal_chp": {
        "enabled": true, "is_existing": true,
        "retrofit": { "ramp_max_pct_per_h": 6.0, "ramp_cost_CNY_per_MW_per_pct": 50000, "min_load_min": 0.20, "min_load_cost_CNY_per_MW_per_pct": 30000 },
        "carbon_capture": { "capture_rate_max": 0.90, "regeneration_heat_MWh_per_tCO2": 0.8, "electricity_MWh_per_tCO2": 0.05, "capex_CNY_per_tCO2_per_h": 200000, "opex_CNY_per_tCO2": 50 }
      },
      "gas_boiler": { "enabled": true, "is_existing": true, "carbon_capture": { "capture_rate_max": 0.90, "regeneration_heat_MWh_per_tCO2": 1.2, "electricity_MWh_per_tCO2": 0.08, "capex_CNY_per_tCO2_per_h": 180000, "opex_CNY_per_tCO2": 60 } },
      "air_source_hp": { "enabled": true, "is_existing": false },
      "...": {}
    },
    "storage": {
      "water_tank": { "enabled": true, "capacity_MWh": 500, "power_MW": 150 },
      "pit_storage": { "enabled": true, "capacity_MWh": 5000, "power_MW": 100 },
      "thermochemical": { "enabled": false, "capacity_MWh": 10000, "power_MW": 50, "T_charge_threshold_C": 150, "T_discharge_threshold_C": 80, "energy_density_kWh_per_m3": 500 }
    }
  },
  "optimization": { "pareto": true, "pareto_points": 20, "solver_timeout_s": 600 }
}
```

Three presets shipped as JSON: `config/default.json`, `config/small_city_clean.json`, `config/southern_new_build.json`. YAML retained as authoring format (converted to JSON at build time).

---

## 11. Solver Scale

Default config: |I| = 8–14 sources, |S| = 2–5 storage, |Z| = 4–6 zones.

| Stage | |T| | Variables | Constraints | Type | Target Solve |
|---|---|---|---|---|---|---|
| Investment | 144–288 (6–12 typical days × 24h) | ~40K | ~30K | LP | <10 s |
| Operation | 2544–3624 (full season) | ~250K | ~200K | LP | 30–120 s |
| MPC (48h LP fallback) | 48 | ~5K | ~4K | LP | <0.5 s |
| MPC (NN mode) | 48 | — | — | ONNX Runtime Python + projection LP | <15 ms |
| Load forecast (NN) | 72→48 | — | — | ONNX Runtime Python | <10 ms |

Investment LP is the bound on piecewise expansion — 2D SOS2 adds ~4K variables per heat pump technology with 3×3 grid. Operation LP scales proportionally. MPC windows remain sub-second.

**Feature impact on variable count** (per feature, additive):

| Feature | Additional Vars | Notes |
|---|---|---|
| Flexibility retrofit | ~2|I| | One ramp + one min_load per retrofittable source |
| Carbon capture | ~|I_capture| × |T| | Capture rate per source per timestep |
| Thermochemical storage | ~3 × |T| per unit | Charge/discharge/SOC, same pattern as other storage |
| Hydraulic feasibility | ~|E| × 3 segments | ΔP piecewise per pipe edge |

All features together add <5% to total variable count. Investment LP remains well within HiGHS capacity.

---

## 12. Risk Log

| Risk | Probability | Impact | Mitigation |
|---|---|---|---|
| Piecewise integration breaks existing LP convergence | Medium | High | Sprint 2: incremental wiring with per-module tests; fall back to old linear models if needed |
| Next.js app complexity underestimated | Medium | High | Sprint 1: lock component interfaces; Sprint 3: end-to-end demonstrable before polishing |
| NN training fails to generalize (extreme weather) | Medium | Medium | LP mode MPC is always available as fallback; NN is acceleration, not correctness dependency |
| Sponsor data (CABR) not received by Sprint 2 | Medium | Medium | Old synthetic data pipeline is self-contained; can run all scenarios without sponsor data; integrate real data when available |
| Report exceeds 10K words | High | Low | Defer detailed derivations to model-formulation.md appendix; trim methods section |
| Team coordination overhead with 3 parallel streams | Medium | Medium | Sprint 1 contracts locked in TypeScript + Pydantic; weekly cross-stream sync; git PR-based integration |
| Three features overcomplicate LP model | Low | Medium | Feature flag architecture: any feature can be disabled at config level without affecting core solve |
| compare_scenarios.py bug propagates | Low | Low | Fix identified in Sprint 2; write regression test |

---

## 13. Git Workflow

- **Branching**: `main` (stable, always deployable) + feature branches (`feat/retrofit`, `feat/thermochem-storage`, `feat/carbon-capture`, etc.)
- **Commits**: Conventional Commits (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`) — small, single-purpose commits
- **Integration**: PR-based; all PRs require at least one review from a different stream lead; tests must pass before merge
- **No secrets**: API keys, credentials — all via env vars
- **Version bump**: on every functional change in `pyproject.toml` (Python) and `app/package.json` (TypeScript). `pyproject.toml` is created in Sprint 1 alongside `requirements.txt`.

---

## 14. Dev Commands

```bash
# Python environment (uv)
uv sync                    # install all deps
uv sync --group dev        # include dev tools (ruff, mypy, pytest)
uv run pytest -v --cov=thermanexus --cov-report=term-missing

# Lint & type check
uv run ruff check thermanexus/ api/
uv run mypy --strict thermanexus/ api/

# TypeScript type check
cd app && npx tsc --noEmit

# Start backend
uv run uvicorn api.main:app --reload

# Start frontend
cd app && npm install && npm run dev

# Run full pipeline
uv run python scripts/run_all.py --config config/default.json

# Multi-scenario comparison
uv run python scripts/compare.py

# Train MPC policy network
uv run python -m thermanexus.control.train --scenario config/default.json --epochs 200 --export models/mpc_policy.onnx
```

---

## 15. Deliverable Checklist

- [ ] PDF research report (≤10K words) — model derivation, three features, optimization results, economics, emissions, MPC
- [ ] PPT — team intro, scenario overview, technology roadmap, key charts
- [ ] Simulation results data tables — 3 scenarios × (capacity mix, dispatch, Pareto, economics, emissions)
- [ ] Runnable source package — standardized directory, main entry points, config files
- [ ] Input/output datasets — 3 scenario JSONs + weather + building data; optimization output CSVs + field definitions
- [ ] Registration form (by Jun 30)
- [ ] Test coverage ≥80%
- [ ] All 45+ tests passing + new module tests

---

*Design locked 2026-06-11. Approved for implementation.*
