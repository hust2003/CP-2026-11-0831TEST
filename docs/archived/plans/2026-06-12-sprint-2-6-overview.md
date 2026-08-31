# Sprint 2–6 Overview

> Detail plans (`docs/superpowers/plans/YYYY-MM-DD-sprint-N-*.md`) written before each sprint starts. This document provides the full-roadmap view for scheduling and cross-sprint dependency tracking.

---

## Sprint 2: Core Extension (Jun 22 – Jul 5, 14 days)

**Gate**: `scripts/run_all.py --config config/default.json` produces correct optimization output.

| Stream | Tasks | New Tests (~20) | Dependencies |
|---|---|---|---|
| Python: physics | Wire piecewise.py into constraints.py (SOS2, ConvexHull, SegmentedPipe → Pyomo); implement distribution.py (DistributionTree + build_tree_flow_lp); NodeResponse dataclass (incl. LMP 三分量 marginal_energy/congestion/loss + marginal_price 总和); `physics/pinch.py` — problem table algorithm (~100 lines, pre-optimization diagnostic, O(N log N), zero solver dependency); `physics/network.py` — explicit thermal vs. hydraulic interface separation + docstring citing Liu 2023 ≤5% decoupling error; `piecewise.py` — expose `approximation_error()` + `refine_at()` methods (~5 lines each); **add `heat_recovery_fraction: float = 0.65` to CarbonCaptureUnit** (Beiron 2023 — 1 param, 2-line change) | piecewise constraint correctness (per class); tree solve correctness; tree→graph aggregation; pinch target output validation; LMP decomposition unit test; carbon capture heat recovery test | Sprint 1 complete |
| Python: optimization | Verify investment LP solves with piecewise; verify operation LP with full chronology; fix compare_scenarios.py BuildingArchetype bug; retrofit.py stub | investment LP regression; operation LP regression; compare bug regression | physics stream |
| Python: data | Verify weather/demand/clustering/loader with new import paths | data pipeline smoke tests | physics stream |
| Config | JSON round-trip validation; create default.json from default.yaml; **pump cost fraction self-verification: operation LP post-processing outputs `pump_cost / total_cost` for all 3 scenarios (≤1 line)** | scenario_to_config round-trip; config_to_scenario stub test; pump cost fraction validation | Sprint 1 scenario.py |
| API | POST /scenario CRUD implemented (4 endpoints); POST /optimize (investment + operation LP) | scenario CRUD integration; optimize endpoint integration | Config stream + Python:optimization |
| Frontend | ScenarioForm (JSON editor + preset selector); ScenarioList; OptimizeButton (calls /optimize) | component render tests | API stream (schemas locked) |
| Tests | Port remaining old tests; add piecewise integration tests; add distribution tree tests | — | All streams |

**Cross-stream handoffs**:
- Physics → Optimization: piecewise constraint functions ready for investment.py/operation.py to call
- Config → API: scenario.py JSON load working for /scenario endpoints
- API → Frontend: /scenario and /optimize endpoints live for component integration

---

## Sprint 3: End-to-End Closed Loop (Jul 6–19, 14 days)

**Gate**: Browser → API → LP solver → dashboard charts — complete loop demonstrable.

| Stream | Tasks | New Tests (~17) | Dependencies |
|---|---|---|---|---|
| Python | Consolidate scripts/run_all.py (old run_all.py + main.py merged); any remaining constraint fixes from integration; **`scripts/cop_comparison.py` — run same scenario with constant COP vs. SOS2 COP, report cost/dispatch difference (~100 lines, Verhelst 2012: constant COP causes 7–16% extra operating cost)** | run_all end-to-end smoke; MPC LP-mode regression; COP comparison output validation | Sprint 2 complete |
| API | POST /pareto (ε-constraint); POST /mpc/run (LP mode, no NN yet); error handling; CORS verification; solver timeout handling | pareto endpoint integration; mpc LP-mode integration; timeout recovery | Python stream |
| Frontend: charts | 9 Recharts components: CapacityChart, DispatchChart, CostChart, EmissionChart, StorageChart, ParetoChart, SankeyChart, LoadDurationChart, HeatmapChart; **DashboardSelection Context + reducer (CMV coordinated multiple views — centralized brush/selection state shared across all charts)** | chart snapshot tests; empty data handling; CMV cross-filter test (select zone → all charts highlight) | API stream (schemas locked) |
| Frontend: pages | Scenario page (full workflow); Optimize page (trigger + polling + results); Dashboard page (9 charts with real data + CMV Context provider); MPC page (LP mode, playback) | page integration tests; CMV integration (select Pareto point → Dashboard updates) | Charts stream + API stream |
| Integration | End-to-end test: upload JSON → optimize → poll → dashboard render → MPC run | e2e test | All frontend + API |

**Cross-stream handoffs**:
- API → Frontend: all 4 endpoints live with real responses (not stubs)
- Python → API: solver wrapper returns structured dict consumed by /optimize and /pareto
- Frontend charts → Frontend pages: chart components accept typed props, pages wire them to API data

---

## Sprint 4: Intelligence Layer (Jul 20 – Aug 2, 14 days)

**Gate**: Browser-side MPC inference <10ms/step (TFT + ResMLP combined); 48h rolling simulation maintains T ∈ [18,22]°C under ±3°C forecast error.

| Stream | Tasks | New Tests (~30) | Dependencies |
|---|---|---|---|
| Python: forecast | TFT training data generation (operation LP 3624h + noise + weather perturbations); train TFT (~5M params, 200 epochs, pinball loss); export load_forecast.onnx (fp16, ~12.5MB) | TFT prediction accuracy vs LP baseline; quantile calibration; ONNX export integrity | Sprint 3 operation LP |
| Python: train | ResMLP training data generation (MPC LP ~10K runs with varied initial states); train ResMLP (~1.3M params, 500 epochs, MSE + constraint penalty); export mpc_policy.onnx (fp16, ~2.6MB) | ResMLP dispatch accuracy vs LP solution; constraint violation rate; ONNX export integrity | forecast stream (uses TFT forecast as input feature) |
| Python: mpc | MPCController class: rolling horizon (48h lookahead, 6h step), LP mode (baseline), NN mode (TFT → ResMLP → projection LP); state estimation from meter data; **quantile-aware dispatch: P90 demand on thermal balance RHS (robust comfort), P50 for cost reporting** (Ni et al. 2024) | 4 canonical test weeks (Winter Peak, Shoulder, Holiday, Startup) for LP mode + NN mode; comfort constraint satisfaction under ±3°C forecast error; quantile dispatch vs. single-point baseline comparison; projection LP effectiveness | forecast + train streams |
| Python: features | retrofit.py (add_retrofit_variables, add_retrofit_costs); capture.py (add_capture_variables, add_capture_constraints, add_capture_costs); capture_unit.py (CarbonCaptureUnit); ThermochemicalStorage in storage.py; wire into investment.py/operation.py | retrofit constraint factory; capture constraint factory; thermochem storage dynamics; feature disable → core solve unchanged regression | Sprint 2 optimization |
| Frontend: ONNX | onnx.ts: load TFT model + ResMLP model via ONNX Runtime Web + WebGPU; run inference chain; benchmark <10ms | ONNX load success; inference correctness vs PyTorch; latency benchmark | Python: forecast + train (ONNX files) |
| Frontend: MPC | MPCDashboard (3-panel: dispatch + indoor temp + storage SOC); MPCSlider (▶⏸ speed control); real-time metrics display | dashboard render with real ONNX data; slider playback | ONNX stream + Python: mpc |

**Cross-stream handoffs**:
- Python: forecast → Python: train: TFT .onnx file available as input feature for ResMLP training
- Python: train → Frontend: ONNX: mpc_policy.onnx + load_forecast.onnx available for browser loading
- Python: mpc → Frontend: MPC: MPCController API returns MPCResponse for dashboard rendering
- Python: features → Python: optimization: retrofit/capture/thermochem constraint factories ready for integration

---

## Sprint 5: Multi-Scenario + Polish (Aug 3–16, 14 days)

**Gate**: All 3 scenarios produce correct results; test coverage ≥80%.

| Stream | Tasks | New Tests (~30) | Dependencies |
|---|---|---|---|
| Python: scenarios | Run default.json, small_city_clean.json, southern_new_build.json end-to-end; fix scenario-specific issues; `scripts/compare.py` with fixed bug | 3-scenario regression; compare.py output validation | Sprint 4 complete |
| Python: features | Verify retrofit solves in all 3 scenarios; verify capture Pareto shift; verify thermochem dispatch; feature interaction tests (retrofit + capture simultaneously) | per-scenario feature tests; feature interaction tests | scenarios stream |
| Python: cross-disciplinary | **`analysis/storage_bound.py`** (GSM analytical lower bound, ~150 lines, Graves & Willems 2000); **`analysis/economics.py`** LMP decomposition `decompose_marginal_price()` (~50 lines, Schweppe 1988); **adaptive piecewise breakpoint refinement wrapper** (~50 lines, Shao 2024, wraps existing piecewise.py); **`analysis/partitioning.py`** community-detection zone validation (~60 lines, Huzsvar 2023, Leiden algorithm); piecewise iterative refinement integration test | GSM bound vs. LP storage comparison; LMP decomposition validation; adaptive piecewise variable count reduction test; community-detection modularity score test | Sprint 2 physics (piecewise API, NodeResponse LMP fields) |
| Python: validation | **`scripts/cop_comparison.py`** (constant COP vs. SOS2 COP, ~100 lines, Verhelst 2012 — quantitative justification for piecewise linearization); **`data/clustering.py` OPTICS auto-clustering** (~200 lines, Marquant 2017 — optional config flag, falls back to manual zones; core evidence for Concern 1 resolution); **`scripts/empirical_gap.py`** LP-MILP gap comparison on reduced scenario (~200 lines, 2 zones × 4 sources × 24h, HiGHS MIP — direct evidence for "why LP, not MILP"); **sensitivity analysis** (`analysis/sensitivity.py` parametric sweep with `causal_assumptions: CausalGraph | None = None` placeholder); **`scripts/admm_self_check.py`** 2-round vs. full-system LP comparison (~100 lines, 3 scenarios × 1 cold-snap condition each — quantifies single-pass aggregation accuracy gap) | COP comparison output validation; OPTICS cluster quality vs. manual zones; MILP-LP empirical gap ≤2% verification; ADMM single-pass accuracy ≤3% validation; sensitivity output validation | scenarios stream (3 scenarios ready); Sprint 2 piecewise API |
| Frontend: network | NetworkEditor (Cytoscape.js: drag-drop nodes, edge editing, pipe properties form); FlowAnimation (WebGPU: particle flow along pipes, color = temperature, speed = velocity) | editor undo/redo; animation frame rate | Sprint 3 pages |
| Frontend: LLM editor | `lib/llm.ts` (function calling loop); `lib/scenario-tools.ts` (12 tool schemas + executors); LLMSettings (baseUrl/api-key localStorage); LLMChat (messages + tool cards); LLMDiff (optional) | tool executor unit tests (12); Zod schema validation tests; function calling loop mock test | Sprint 3 types + ScenarioForm |
| Frontend: polish | Multi-scenario comparison view (side-by-side); error states (network failure, solver timeout, infeasibility); loading skeletons; responsive layout (mobile ≤ tablet ≤ desktop) | comparison view data; error state render; loading state render | scenarios stream |
| Tests: coverage | Fill coverage gaps to ≥80% (focus: control/ and new physics modules); integration tests for all API endpoints; frontend component tests (incl. LLM tools) | coverage report | All streams |

**Cross-stream handoffs**:
- Python: scenarios → Frontend: polish: 3-scenario comparison data available for comparison view
- Python: scenarios → Tests: coverage: all modules exercised for coverage measurement
- Python: features → Python: scenarios: features functional across all 3 scenarios
- Frontend: LLM editor — zero backend dependency; browser calls LLM API directly

**Team allocation**: 数学/统计组 (3人) 承担 Python: validation 流（脚本性质，不依赖 LP 架构，与 energy 组并行）。Energy 组 (4人) 承担 scenarios + features + cross-disciplinary。Python: cross-disciplinary 的 5 个模块（GSM, LMP, adaptive piecewise, community detection, piecewise refinement）各 ~50–150 行，独立可并行；Python: validation 的 4 个脚本（COP comparison, OPTICS, tightness proof, sensitivity）各 ~100–200 行，同样独立可并行。

**Sprint 5 总代码增量**: ~720 行（cross-disciplinary ~310 行 + validation ~410 行），均为增量模块或独立脚本，零破坏性变更。全部 9 项可 4+3 人并行推进，预计 10–12 天完成。

---

## Sprint 6: Documentation + Hardening (Aug 17 – Sep 14, 29 days)

**Gate**: All 5 deliverables submitted by Sep 15.

| Stream | Tasks | Key Outputs | Dependencies |
|---|---|---|---|
| Report | Sections: Introduction + Literature Review + Model Formulation + Three Features + Optimization Results (3 scenarios) + Economic Analysis + Carbon Assessment + MPC Closed-Loop Validation + Discussion + Conclusion; ≤10K words; all figures as 300 dpi PNG + SVG | PDF report | Sprint 5 results |
| PPT | Team intro (1 slide); scenario overview (2 slides); technology roadmap (1 slide); key results charts (4 slides); innovation highlights (2 slides); backup slides (appendix) | PPT file | Report |
| Data deliverables | Input datasets: 3 scenario JSONs + weather CSV + building archetypes CSV; output datasets: optimization results CSV + dispatch time series CSV + Pareto points CSV + MPC logs CSV; field definitions document (Markdown) | ZIP package | Sprint 5 scenarios |
| Hardening | Error handling: all API endpoints return meaningful errors; solver timeout recovery: auto-retry with relaxed tolerance; input validation: Pydantic validators on all user-facing inputs; edge cases: empty zones, extreme weather (-30°C), infeasibility graceful degradation | Fixed bugs + error messages | All code |
| Testing | Final coverage report ≥80%; performance benchmarks (investment LP <10s, operation LP <120s, MPC LP <0.5s, NN inference <10ms); fix all failing tests | Coverage report + benchmark table | Hardening |
| Rehearsal | Dry-run demo: scenario upload → optimize → dashboard explore → MPC live demo; prepare Q&A for Nov oral defense | Rehearsal notes | All complete |

**No cross-stream handoffs** — this sprint is sequential: results → report → PPT + data → rehearsal. Streams collapse into a single review→polish→submit pipeline.

---

## Cumulative Test Growth

| Sprint End | Tests (approx.) | Coverage (approx.) |
|---|---|---|
| Sprint 1 | 45 (migrated) | ~40% |
| Sprint 2 | 90 | ~55% |
| Sprint 3 | 107 | ~65% |
| Sprint 4 | 135 | ~75% |
| Sprint 5 | 150 | ≥80% |
| Sprint 6 | 150+ | ≥80% (maintained) |

---

*Overview written 2026-06-12. Sprint 2 detail plan to be written after Sprint 1 gate passes.*
