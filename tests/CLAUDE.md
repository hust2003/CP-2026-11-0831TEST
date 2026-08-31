# tests/CLAUDE.md

## 测试夹具外部依赖

tests/ 从 thermanexus 内部包 import 的确切符号：

| 导入符号 | 来源模块 | 用途 |
|---------|---------|------|
| `BuildingParams` | `thermanexus.physics.building` | 1R1C 参数——test_building.py, test_cabr_platform.py |
| `Building1R1C` | `thermanexus.physics.building` | 1R1C 模型——test_building.py |
| `ARCHETYPES` | `thermanexus.physics.building` | 原型目录——test_building.py |
| `PiecewiseLinear1D, PiecewiseLinear2D, ConvexHull, SegmentedPipe, TwoNodeStorage` | `thermanexus.physics.piecewise` | 分段线性化——test_piecewise.py |
| `ScenarioModel` | `contracts` | 场景校验——test_config.py |
| `knee_point` | `thermanexus.analysis.decision` | Pareto 膝点——test_decision.py |
| `pytest` | `pytest` | 测试框架——所有 test_*.py |
| `numpy` | `numpy` | 数值数组——所有 test_*.py |

## 测试夹具 (fixtures)

`tests/fixtures/cabr_platform_defaults.py` — CABR 建研能碳云 (aihvac.online) 平台参数，通过 Playwright 采集（2026-06-15）。

### Modules captured

| Module | Constant | Key data |
|---|---|---|
| 1 — 建筑负荷 | `BUILDING_LOAD_BEIJING_OFFICE` | 18 default params + TRNSYS expected results (422/527 kW peak) |
| 1 — derived | `BUILDING_LOAD_BEIJING_OFFICE_LUMPED` | Aggregated to `BuildingParams`-compatible dict |
| 2 — 多能源 LCC | `MULTI_ENERGY_SYSTEM_DEFAULTS` | Capacities, COPs, unit costs, carbon factors |
| 2 — API | `MULTI_ENERGY_API_DEFAULTS` | Full `/api/mteng_params` response incl. Beijing TOU 24h price curve |
| 5 — 热电协同 | `THERMOELECTRIC_COOPT_DEFAULTS` | Heat pump, thermal storage, battery defaults |
| 7 — GSlab | `GSLAB_DEFAULTS` | Borehole, soil, U-tube, operation params |
| — 天气 | `OPEN_METEO_CONFIG` | Open-Meteo API endpoints and parameters |
| — 城市 | `CABR_CITIES` | 7 cities × (lat, lng) |

### Usage pattern

```python
from tests.fixtures.cabr_platform_defaults import (
    BUILDING_LOAD_BEIJING_OFFICE,          # orientation-decomposed
    BUILDING_LOAD_BEIJING_OFFICE_LUMPED,  # lumped for BuildingParams
    MULTI_ENERGY_API_DEFAULTS,            # includes ele_price_con (24h TOU)
    CABR_CITIES,
)

# Construct BuildingParams from lumped defaults
p = BuildingParams(**BUILDING_LOAD_BEIJING_OFFICE_LUMPED)

# Get Beijing TOU electricity price
tou = MULTI_ENERGY_API_DEFAULTS["default_config"]["ele_price_con"]
```

### CABR API endpoints (verified)

| Endpoint | Method | Engine | Response |
|---|---|---|---|
| `/api/trnsys/calculate` | POST | TRNSYS (Fortran) | 574 KB JSON, ~7s |
| `/api/mteng_params` | GET | — | Full defaults + 8760h load |
| `/api/optimize_json` | POST | — | 24h co-optimization |

### Architecture note

CABR platform uses the same pattern as ThermaNexus: thin browser frontend, heavy server-side computation. Their engine is commercial TRNSYS; ours is open-source HiGHS. This architecture isomorphism means `thermanexus/` can integrate as a microservice behind their nginx with zero paradigm mismatch.

## Test Conventions

- All tests use `pytest`
- Fixture data in `tests/fixtures/` is read-only — tests consume, never mutate
- Numeric tolerances: use `pytest.approx()` with `rel=0.01` for engineering quantities, wider for simplified-vs-full-model comparisons
- CABR expected results (TRNSYS output) serve as calibration benchmarks, not pass/fail gates — 1R1C is a simplified model, not TRNSYS
