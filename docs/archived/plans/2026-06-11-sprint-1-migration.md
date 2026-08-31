# Sprint 1: Migration + Contracts — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Old codebase migrated to new `thermanexus/` structure with all 45 tests passing, Next.js app compiling, and API/TypeScript contracts locked — enabling three-stream parallel development in Sprint 2.

**Architecture:** Copy 21 Python files from `../CP-202611-orig/src/` to `thermanexus/` subpackages; replace all `src.` imports with `thermanexus.`; create missing infrastructure files (pyproject.toml, uv.lock, scenario.py, schemas.py, TS types, component stubs). Config YAML files converted to JSON scenarios.

**Tech Stack:** Python 3.14, Pyomo + HiGHS, Pydantic v2, FastAPI, Next.js 15 + TypeScript, PyYAML

---

## File Structure (Sprint 1 Changes)

```
Create:
  pyproject.toml
  pyproject.toml + uv.lock
  thermanexus/__init__.py                 # update with public API exports
  thermanexus/config/__init__.py          # update with public API exports
  thermanexus/config/scenario.py          # ScenarioModel + conversion
  thermanexus/physics/__init__.py         # update with public API exports
  thermanexus/data/__init__.py            # update with public API exports
  thermanexus/optimization/__init__.py    # update with public API exports
  thermanexus/analysis/__init__.py        # update with public API exports
  thermanexus/visualization/__init__.py   # update with public API exports
  thermanexus/control/__init__.py         # update with public API exports
  api/schemas.py                       # Pydantic request/response models
  config/default.json                  # YAML→JSON conversion
  config/small_city_clean.json
  config/southern_new_build.json
  app/src/components/ScenarioForm.tsx
  app/src/components/ScenarioList.tsx
  app/src/components/OptimizeButton.tsx
  app/src/components/OptimizeProgress.tsx
  app/src/components/OptimizeResult.tsx
  app/src/components/charts/CostChart.tsx
  app/src/components/charts/EmissionChart.tsx
  app/src/components/charts/StorageChart.tsx
  app/src/components/charts/ParetoChart.tsx
  app/src/components/charts/SankeyChart.tsx

Modify (copy + import replace from ../CP-202611-orig/src/):
  thermanexus/config/models.py            # from src/utils/config.py
  thermanexus/physics/building.py         # from src/components/building.py
  thermanexus/physics/heat_source.py      # from src/components/heat_source.py
  thermanexus/physics/storage.py          # from src/components/storage.py
  thermanexus/physics/network.py          # from src/components/network_model.py
  thermanexus/optimization/constraints.py # from src/optimization/constraints.py
  thermanexus/optimization/investment.py  # from src/optimization/investment.py
  thermanexus/optimization/operation.py   # from src/optimization/operation.py
  thermanexus/optimization/objectives.py  # from src/optimization/objectives.py
  thermanexus/optimization/solver.py      # from src/optimization/solver.py
  thermanexus/optimization/pareto.py      # from src/optimization/pareto.py
  thermanexus/data/weather.py             # from src/data/weather.py
  thermanexus/data/demand.py              # from src/data/demand.py
  thermanexus/data/clustering.py          # from src/data/clustering.py
  thermanexus/data/loader.py              # from src/data/loader.py
  thermanexus/analysis/economics.py       # from src/analysis/economics.py
  thermanexus/analysis/emissions.py       # from src/analysis/emissions.py
  thermanexus/analysis/metrics.py         # from src/analysis/metrics.py
  thermanexus/analysis/sensitivity.py     # from src/analysis/sensitivity.py
  thermanexus/visualization/plots.py      # from src/visualization/plots.py
  thermanexus/visualization/pareto_plot.py
  thermanexus/visualization/sankey.py

Modify (existing files):
  app/src/types/scenario.ts            # finalize type definitions
  app/src/components/charts/index.ts   # verify all 7 exports resolve
  app/src/lib/api.ts                   # verify against api/schemas.py

Copy (verbatim from old, no import changes needed):
  tests/                               # 7 test files
  scripts/run_all.py → scripts/run_all.py (import paths need updating)
  scripts/demo.py   → scripts/demo.py
  scripts/compare.py → scripts/compare.py
```

---

## Task 1: Infrastructure Setup

**Files:**
- Create: `pyproject.toml`, `pyproject.toml + uv.lock`
- Modify: None

- [ ] **Step 1: Create pyproject.toml**

```toml
[build-system]
requires = ["setuptools>=75.0", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "thermanexus"
version = "0.1.0"
description = "城镇供热源荷匹配与规划-运行闭环模型"
requires-python = ">=3.12"
dependencies = [
    "pyomo>=6.7.0",
    "highspy>=1.5.0",
    "pandas>=2.0.0",
    "numpy>=1.24.0",
    "scipy>=1.10.0",
    "scikit-learn>=1.3.0",
    "scikit-learn-extra>=0.3.0",
    "matplotlib>=3.7.0",
    "plotly>=5.15.0",
    "seaborn>=0.12.0",
    "pydantic>=2.0.0",
    "PyYAML>=6.0",
    "openpyxl>=3.1.0",
    "fastapi>=0.115.0",
    "uvicorn[standard]>=0.30.0",
    "torch>=2.4.0",
    "onnx>=1.16.0",
    "onnxruntime>=1.18.0",
]

[project.optional-dependencies]
test = ["pytest>=7.4.0", "pytest-cov>=4.1.0"]

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.setuptools.packages.find]
include = ["thermanexus*", "api*"]
```

- [ ] **Step 2: Install dependencies with uv**

```bash
cd /Users/admin/Code/PROJECT/CP-202611
uv sync                    # install all dependencies from pyproject.toml
uv sync --group dev        # include dev tools (ruff, mypy, pytest)
```
Expected: all packages install without errors. `pyproject.toml` already exists with full dependency specification.

- [ ] **Step 4: Initialize git**

Run:
```bash
cd /Users/admin/Code/PROJECT/CP-202611
git init
git add pyproject.toml uv.lock .gitignore CLAUDE.md README.md
git commit -m "chore: initial project infrastructure"
```
Expected: initial commit created.

---

## Task 2: Migrate config/models.py (Pydantic Models)

**Files:**
- Create: `thermanexus/config/models.py` (from `../CP-202611-orig/src/utils/config.py`)
- Verify: no imports from `src.*` remain

- [ ] **Step 1: Copy and verify old file**

Read the old file to confirm content:
```bash
cat ../CP-202611-orig/src/utils/config.py | head -5
```
Expected: Shows Pydantic BaseModel imports.

- [ ] **Step 2: Copy to new location**

```bash
cp ../CP-202611-orig/src/utils/config.py thermanexus/config/models.py
```

- [ ] **Step 3: Check for internal `src.` imports**

```bash
grep -n "from src" thermanexus/config/models.py
```
Expected: no output (this file has no internal imports from `src.`).

- [ ] **Step 4: Verify the file is syntactically valid**

```bash
uv run python -c "from thermanexus.config.models import Config, SourceParams, StorageParams; print('OK')"
```
Expected: `OK` (or import errors about missing deps from other modules — these will resolve as we migrate more files).

- [ ] **Step 5: Commit**

```bash
git add thermanexus/config/models.py
git commit -m "feat: migrate Pydantic config models from old codebase"
```

---

## Task 3: Migrate Physics Modules (4 files)

**Files:**
- Create: `thermanexus/physics/building.py` (from `src/components/building.py`)
- Create: `thermanexus/physics/heat_source.py` (from `src/components/heat_source.py`)
- Create: `thermanexus/physics/storage.py` (from `src/components/storage.py`)
- Create: `thermanexus/physics/network.py` (from `src/components/network_model.py`)

- [ ] **Step 1: Copy all four physics files**

```bash
cp ../CP-202611-orig/src/components/building.py thermanexus/physics/building.py
cp ../CP-202611-orig/src/components/heat_source.py thermanexus/physics/heat_source.py
cp ../CP-202611-orig/src/components/storage.py thermanexus/physics/storage.py
cp ../CP-202611-orig/src/components/network_model.py thermanexus/physics/network.py
```

- [ ] **Step 2: Replace imports in building.py**

Old imports to find and replace:
```bash
grep -n "from src" thermanexus/physics/building.py
```
Expected: `from src.utils.config import BuildingParams` or similar.

Replace with sed:
```bash
sed -i '' 's/from src\.utils\.config import/from thermanexus.config.models import/g' thermanexus/physics/building.py
sed -i '' 's/from src\.components\./from thermanexus.physics./g' thermanexus/physics/building.py
```

- [ ] **Step 3: Replace imports in heat_source.py**

```bash
sed -i '' 's/from src\.utils\.config import/from thermanexus.config.models import/g' thermanexus/physics/heat_source.py
sed -i '' 's/from src\.components\./from thermanexus.physics./g' thermanexus/physics/heat_source.py
```

- [ ] **Step 4: Replace imports in storage.py**

```bash
sed -i '' 's/from src\.utils\.config import/from thermanexus.config.models import/g' thermanexus/physics/storage.py
sed -i '' 's/from src\.components\./from thermanexus.physics./g' thermanexus/physics/storage.py
```

- [ ] **Step 5: Replace imports in network.py**

```bash
sed -i '' 's/from src\.utils\.config import/from thermanexus.config.models import/g' thermanexus/physics/network.py
sed -i '' 's/from src\.components\./from thermanexus.physics./g' thermanexus/physics/network.py
```

- [ ] **Step 6: Verify all imports are clean**

```bash
grep -rn "from src\." thermanexus/physics/
```
Expected: no output.

- [ ] **Step 7: Verify Python can import**

```bash
uv run python -c "
from thermanexus.config.models import Config
from thermanexus.physics.building import Building1R1C, BuildingParams, BuildingArchetype
from thermanexus.physics.heat_source import HeatSource
from thermanexus.physics.storage import ShortTermStorage, SeasonalStorage
from thermanexus.physics.network import PipeSegment, DistrictHeatingNetwork
print('All physics imports OK')
"
```
Expected: `All physics imports OK`. If import errors, fix remaining `src.` references manually.

- [ ] **Step 8: Commit**

```bash
git add thermanexus/physics/building.py thermanexus/physics/heat_source.py thermanexus/physics/storage.py thermanexus/physics/network.py
git commit -m "feat: migrate physics modules (building, heat_source, storage, network)"
```

---

## Task 4: Migrate Optimization Modules (6 files)

**Files:**
- Create: `thermanexus/optimization/constraints.py`
- Create: `thermanexus/optimization/investment.py`
- Create: `thermanexus/optimization/operation.py`
- Create: `thermanexus/optimization/objectives.py`
- Create: `thermanexus/optimization/solver.py`
- Create: `thermanexus/optimization/pareto.py`

- [ ] **Step 1: Copy all six optimization files**

```bash
cp ../CP-202611-orig/src/optimization/constraints.py thermanexus/optimization/constraints.py
cp ../CP-202611-orig/src/optimization/investment.py thermanexus/optimization/investment.py
cp ../CP-202611-orig/src/optimization/operation.py thermanexus/optimization/operation.py
cp ../CP-202611-orig/src/optimization/objectives.py thermanexus/optimization/objectives.py
cp ../CP-202611-orig/src/optimization/solver.py thermanexus/optimization/solver.py
cp ../CP-202611-orig/src/optimization/pareto.py thermanexus/optimization/pareto.py
```

- [ ] **Step 2: Replace all `src.` imports across all six files**

```bash
for f in thermanexus/optimization/constraints.py thermanexus/optimization/investment.py thermanexus/optimization/operation.py thermanexus/optimization/objectives.py thermanexus/optimization/solver.py thermanexus/optimization/pareto.py; do
  sed -i '' 's/from src\.utils\.config import/from thermanexus.config.models import/g' "$f"
  sed -i '' 's/from src\.components\./from thermanexus.physics./g' "$f"
  sed -i '' 's/from src\.optimization\./from thermanexus.optimization./g' "$f"
  sed -i '' 's/from src\.data\./from thermanexus.data./g' "$f"
done
```

- [ ] **Step 3: Verify no remaining old imports**

```bash
grep -rn "from src\." thermanexus/optimization/
```
Expected: no output.

- [ ] **Step 4: Verify imports resolve**

```bash
uv run python -c "
from thermanexus.optimization.solver import solve
from thermanexus.optimization.objectives import build_cost_objective, build_emission_objective
print('Optimization imports OK')
"
```
Expected: `Optimization imports OK`.

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/
git commit -m "feat: migrate optimization modules (6 files)"
```

---

## Task 5: Migrate Data Pipeline (4 files)

**Files:**
- Create: `thermanexus/data/weather.py`, `demand.py`, `clustering.py`, `loader.py`

- [ ] **Step 1: Copy and replace imports**

```bash
cp ../CP-202611-orig/src/data/weather.py thermanexus/data/weather.py
cp ../CP-202611-orig/src/data/demand.py thermanexus/data/demand.py
cp ../CP-202611-orig/src/data/clustering.py thermanexus/data/clustering.py
cp ../CP-202611-orig/src/data/loader.py thermanexus/data/loader.py

for f in thermanexus/data/weather.py thermanexus/data/demand.py thermanexus/data/clustering.py thermanexus/data/loader.py; do
  sed -i '' 's/from src\.utils\.config import/from thermanexus.config.models import/g' "$f"
  sed -i '' 's/from src\.components\./from thermanexus.physics./g' "$f"
  sed -i '' 's/from src\.data\./from thermanexus.data./g' "$f"
done

grep -rn "from src\." thermanexus/data/
```

- [ ] **Step 2: Commit**

```bash
git add thermanexus/data/
git commit -m "feat: migrate data pipeline modules (weather, demand, clustering, loader)"
```

---

## Task 6: Migrate Analysis + Visualization (7 files)

**Files:**
- Create: `thermanexus/analysis/economics.py`, `emissions.py`, `metrics.py`, `sensitivity.py`
- Create: `thermanexus/visualization/plots.py`, `pareto_plot.py`, `sankey.py`

- [ ] **Step 1: Copy and replace imports**

```bash
cp ../CP-202611-orig/src/analysis/economics.py thermanexus/analysis/economics.py
cp ../CP-202611-orig/src/analysis/emissions.py thermanexus/analysis/emissions.py
cp ../CP-202611-orig/src/analysis/metrics.py thermanexus/analysis/metrics.py
cp ../CP-202611-orig/src/analysis/sensitivity.py thermanexus/analysis/sensitivity.py
cp ../CP-202611-orig/src/visualization/plots.py thermanexus/visualization/plots.py
cp ../CP-202611-orig/src/visualization/pareto_plot.py thermanexus/visualization/pareto_plot.py
cp ../CP-202611-orig/src/visualization/sankey.py thermanexus/visualization/sankey.py

for f in thermanexus/analysis/*.py thermanexus/visualization/*.py; do
  sed -i '' 's/from src\.utils\.config import/from thermanexus.config.models import/g' "$f"
  sed -i '' 's/from src\.components\./from thermanexus.physics./g' "$f"
  sed -i '' 's/from src\.analysis\./from thermanexus.analysis./g' "$f"
  sed -i '' 's/from src\.visualization\./from thermanexus.visualization./g' "$f"
done

grep -rn "from src\." thermanexus/analysis/ thermanexus/visualization/
```

- [ ] **Step 2: Commit**

```bash
git add thermanexus/analysis/ thermanexus/visualization/
git commit -m "feat: migrate analysis and visualization modules"
```

---

## Task 7: Port Tests and Verify They Pass

**Files:**
- Copy: `tests/test_building.py`, `test_clustering.py`, `test_components.py`, `test_config.py`, `test_optimization.py`, `test_pareto.py`, `test_weather.py`
- Modify: `tests/__init__.py`

- [ ] **Step 1: Copy test files**

```bash
cp ../CP-202611-orig/tests/test_*.py tests/
```

- [ ] **Step 2: Replace imports in all test files**

```bash
for f in tests/test_*.py; do
  sed -i '' 's/from src\.utils\.config import/from thermanexus.config.models import/g' "$f"
  sed -i '' 's/from src\.components\./from thermanexus.physics./g' "$f"
  sed -i '' 's/from src\.optimization\./from thermanexus.optimization./g' "$f"
  sed -i '' 's/from src\.data\./from thermanexus.data./g' "$f"
  sed -i '' 's/from src\.analysis\./from thermanexus.analysis./g' "$f"
  sed -i '' 's/from src\.visualization\./from thermanexus.visualization./g' "$f"
done
```

- [ ] **Step 3: Run all tests**

```bash
uv run pytest -v
```
Expected: 45 passed. If any fail, inspect error — likely a missed `src.` import in a helper or test file. Fix and re-run.

- [ ] **Step 4: Run with coverage**

```bash
uv run pytest -v --cov=thermanexus --cov-report=term-missing
```
Expected: coverage report generated.

- [ ] **Step 5: Commit**

```bash
git add tests/
git commit -m "test: port 45 tests from old codebase, all passing"
```

---

## Task 8: Create scenario.py (ScenarioModel + JSON IO)

**Files:**
- Create: `thermanexus/config/scenario.py`

- [ ] **Step 1: Write scenario.py**

```python
"""ScenarioModel — self-contained JSON scenario, single-file reproducible.

Mirrors the JSON structure in docs/superpowers/specs/2026-06-11-thermanexus-design.md Section 10.
Provides scenario_to_config() and config_to_scenario() for round-trip conversion.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from thermanexus.config.models import Config, SourceParams, StorageParams


class RetrofitOverride(BaseModel):
    ramp_max_pct_per_h: Optional[float] = None
    ramp_cost_CNY_per_MW_per_pct: Optional[float] = None
    min_load_min: Optional[float] = None
    min_load_cost_CNY_per_MW_per_pct: Optional[float] = None


class CarbonCaptureOverride(BaseModel):
    capture_rate_max: float = 0.90
    regeneration_heat_MWh_per_tCO2: float
    electricity_MWh_per_tCO2: float = 0.05
    capex_CNY_per_tCO2_per_h: float
    opex_CNY_per_tCO2: float = 50.0


class SourceOverride(BaseModel):
    enabled: bool = True
    is_existing: bool = False
    retrofit: Optional[RetrofitOverride] = None
    carbon_capture: Optional[CarbonCaptureOverride] = None


class StorageOverride(BaseModel):
    enabled: bool = True
    capacity_MWh: float
    power_MW: float
    T_charge_threshold_C: Optional[float] = None
    T_discharge_threshold_C: Optional[float] = None
    energy_density_kWh_per_m3: Optional[float] = None


class TechnologiesSection(BaseModel):
    sources: dict[str, SourceOverride]
    storage: dict[str, StorageOverride]


class PipeDef(BaseModel):
    from_zone: str
    to_zone: str
    length_m: float
    diameter_mm: Optional[float] = None
    roughness_mm: float = 0.1
    heat_loss_coefficient_W_per_mK: float = 0.8


class NetworkSection(BaseModel):
    pipes: list[PipeDef]
    pump_max_head_m: float = 50.0
    pump_efficiency: float = 0.72


class ZoneDef(BaseModel):
    id: str
    name: str
    building_archetypes: list[dict] = Field(default_factory=list)


class SpatialSection(BaseModel):
    zones: list[ZoneDef]
    network: NetworkSection


class HeatingSeason(BaseModel):
    start: str  # "MM-DD"
    end: str    # "MM-DD"


class TemporalSection(BaseModel):
    heating_season: HeatingSeason
    time_resolution_h: int = 1
    n_typical_days: int = 12


class ComfortSection(BaseModel):
    T_min: float = 18.0
    T_max: float = 22.0


class EconomicSection(BaseModel):
    discount_rate: float = 0.05
    fuel_prices: dict[str, float] = Field(default_factory=dict)
    electricity_price_CNY_per_MWh: float = 600.0
    grid_emission_factor_tCO2_per_MWh: float = 0.58


class NetworkParamsSection(BaseModel):
    supply_temp_C: float = 110.0
    return_temp_C: float = 50.0
    ground_temp_C: float = 10.0


class OptimizationSection(BaseModel):
    pareto: bool = True
    pareto_points: int = 20
    solver_timeout_s: int = 600


class MetaSection(BaseModel):
    id: str
    name: str
    description: str = ""
    base_preset: Optional[str] = None
    created: str = Field(default_factory=lambda: date.today().isoformat())
    tags: list[str] = Field(default_factory=list)


class ScenarioModel(BaseModel):
    """Self-contained scenario definition. Single JSON file → reproducible run."""
    meta: MetaSection
    spatial: SpatialSection
    temporal: TemporalSection
    comfort: ComfortSection = Field(default_factory=ComfortSection)
    economic: EconomicSection = Field(default_factory=EconomicSection)
    network_params: NetworkParamsSection = Field(default_factory=NetworkParamsSection)
    technologies: TechnologiesSection
    optimization: OptimizationSection = Field(default_factory=OptimizationSection)

    @classmethod
    def from_json(cls, path: str | Path) -> "ScenarioModel":
        with open(path, encoding="utf-8") as f:
            return cls.model_validate(json.load(f))

    def to_json(self, path: str | Path) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.model_dump(mode="json"), f, indent=2, ensure_ascii=False)


def scenario_to_config(scenario: ScenarioModel) -> Config:
    """Convert ScenarioModel → legacy Config for LP model construction."""
    # Build SourceParams and StorageParams dicts from scenario.technologies
    sources = {}
    for src_id, override in scenario.technologies.sources.items():
        if not override.enabled:
            continue
        # Start from techno_economic defaults (loaded separately) and apply overrides
        src_params = SourceParams(
            name=src_id,
            is_existing=override.is_existing,
            # ... additional defaults from techno_economic catalog
        )
        sources[src_id] = src_params

    storage = {}
    for stor_id, override in scenario.technologies.storage.items():
        if not override.enabled:
            continue
        stor_params = StorageParams(
            name=stor_id,
            capacity_MWh=override.capacity_MWh,
            power_MW=override.power_MW,
        )
        storage[stor_id] = stor_params

    return Config(
        name=scenario.meta.name,
        zones=[z.id for z in scenario.spatial.zones],
        sources=sources,
        storage=storage,
        discount_rate=scenario.economic.discount_rate,
    )


def config_to_scenario(config: Config) -> ScenarioModel:
    """Reverse: Config → ScenarioModel (for saving results)."""
    raise NotImplementedError("config_to_scenario: implement in Sprint 2 after Config is stable")
```

- [ ] **Step 2: Verify scenario.py imports**

```bash
uv run python -c "from thermanexus.config.scenario import ScenarioModel, scenario_to_config; print('scenario.py OK')"
```
Expected: `scenario.py OK`.

- [ ] **Step 3: Commit**

```bash
git add thermanexus/config/scenario.py
git commit -m "feat: add ScenarioModel with JSON I/O and config conversion"
```

---

## Task 9: Convert YAML Configs to JSON

**Files:**
- Create: `config/default.json`, `config/small_city_clean.json`, `config/southern_new_build.json`

- [ ] **Step 1: Write conversion script and run**

```bash
uv run python -c "
import yaml, json
from pathlib import Path

for name in ['default', 'small_city_clean', 'southern_new_build']:
    yaml_path = Path('../CP-202611-orig/config') / f'{name}.yaml'
    json_path = Path('config') / f'{name}.json'
    if yaml_path.exists():
        with open(yaml_path) as f:
            data = yaml.safe_load(f)
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        print(f'Converted: {name}.yaml → {name}.json')
    else:
        print(f'MISSING: {yaml_path}')
"
```
Expected: three "Converted" lines.

- [ ] **Step 2: Copy techno_economic.yaml**

```bash
cp ../CP-202611-orig/config/techno_economic.yaml config/techno_economic.yaml
```

- [ ] **Step 3: Commit**

```bash
git add config/
git commit -m "feat: add scenario configs (JSON + YAML techno_economic catalog)"
```

---

## Task 10: Define API Schemas and Route Signatures

**Files:**
- Create: `api/schemas.py`
- Modify: `api/routes/optimize.py`, `api/routes/pareto.py`, `api/routes/mpc.py`, `api/routes/scenario.py`

- [ ] **Step 1: Write api/schemas.py**

```python
"""Pydantic request/response models for the ThermaNexus API.

These types form the HTTP contract between app/ (TypeScript) and api/ (Python).
Must stay in sync with app/src/types/scenario.ts.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


# ── Scenario CRUD ──────────────────────────────────────────────

class ScenarioSummary(BaseModel):
    id: str
    name: str
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    created: str


class ScenarioDetail(ScenarioSummary):
    data: dict  # full ScenarioModel dict


class ScenarioListResponse(BaseModel):
    scenarios: list[ScenarioSummary]


class ScenarioCreateRequest(BaseModel):
    data: dict  # ScenarioModel JSON


class ScenarioUpdateRequest(BaseModel):
    data: dict


# ── Optimization ───────────────────────────────────────────────

class OptimizeRequest(BaseModel):
    scenario_id: str
    mode: str = "full"  # "investment" | "operation" | "full"


class OptimizeStatus(BaseModel):
    status: str  # "queued" | "running" | "done" | "error"
    progress: float = 0.0  # 0.0–1.0
    message: str = ""


class OptimizeResult(BaseModel):
    status: str
    objective: Optional[float] = None
    solver_time_s: Optional[float] = None
    capacity_mix: dict[str, float] = Field(default_factory=dict)    # source → MW
    cost_breakdown: dict[str, float] = Field(default_factory=dict)   # category → CNY/yr
    emissions: dict[str, float] = Field(default_factory=dict)        # category → tCO2/yr


# ── Pareto ─────────────────────────────────────────────────────

class ParetoRequest(BaseModel):
    scenario_id: str
    n_points: int = 20


class ParetoPoint(BaseModel):
    cost: float
    emissions: float
    scenario_id: str


class ParetoResponse(BaseModel):
    points: list[ParetoPoint]
    dominated_count: int


# ── MPC ────────────────────────────────────────────────────────

class MPCRunRequest(BaseModel):
    scenario_id: str
    mode: str = "lp"  # "lp" | "nn"
    n_steps: int = 672  # 168h × 4 weeks
    lookahead_h: int = 48
    control_step_h: int = 6
    forecast_error_sigma: float = 0.0  # 0 = perfect forecast, >0 = noise injection


class MPCLogEntry(BaseModel):
    step: int
    hour: int
    dispatch: dict[str, float]   # source_id → MW
    storage_soc: dict[str, float]  # storage_id → MWh
    indoor_temp: dict[str, float]  # zone_id → °C
    objective: float


class MPCResponse(BaseModel):
    status: str
    log: list[MPCLogEntry]
    comfort_violations: int
    total_cost: float
    total_emissions: float
```

- [ ] **Step 2: Write route signature stubs with typed signatures**

Update `api/routes/optimize.py`:
```python
"""POST /optimize — trigger investment + operation LP solve."""

from fastapi import APIRouter
from api.schemas import OptimizeRequest, OptimizeStatus, OptimizeResult

router = APIRouter(prefix="/optimize", tags=["optimize"])


@router.post("/run", response_model=OptimizeStatus)
async def run_optimize(req: OptimizeRequest) -> OptimizeStatus:
    """Trigger optimization. Returns immediately with status; poll GET /status."""
    raise NotImplementedError("Sprint 3")


@router.get("/status/{task_id}", response_model=OptimizeStatus)
async def get_status(task_id: str) -> OptimizeStatus:
    raise NotImplementedError("Sprint 3")


@router.get("/result/{task_id}", response_model=OptimizeResult)
async def get_result(task_id: str) -> OptimizeResult:
    raise NotImplementedError("Sprint 3")
```

Update `api/routes/pareto.py`:
```python
"""POST /pareto — epsilon-constraint Pareto front generation."""

from fastapi import APIRouter
from api.schemas import ParetoRequest, ParetoResponse

router = APIRouter(prefix="/pareto", tags=["pareto"])


@router.post("/run", response_model=ParetoResponse)
async def run_pareto(req: ParetoRequest) -> ParetoResponse:
    raise NotImplementedError("Sprint 3")
```

Update `api/routes/mpc.py`:
```python
"""POST /mpc/run — MPC closed-loop simulation."""

from fastapi import APIRouter
from api.schemas import MPCRunRequest, MPCResponse

router = APIRouter(prefix="/mpc", tags=["mpc"])


@router.post("/run", response_model=MPCResponse)
async def run_mpc(req: MPCRunRequest) -> MPCResponse:
    raise NotImplementedError("Sprint 3")
```

Update `api/routes/scenario.py`:
```python
"""CRUD /scenario — scenario JSON management."""

from fastapi import APIRouter
from api.schemas import (
    ScenarioListResponse,
    ScenarioDetail,
    ScenarioCreateRequest,
    ScenarioUpdateRequest,
)

router = APIRouter(prefix="/scenario", tags=["scenario"])


@router.get("/", response_model=ScenarioListResponse)
async def list_scenarios() -> ScenarioListResponse:
    raise NotImplementedError("Sprint 2")


@router.get("/{scenario_id}", response_model=ScenarioDetail)
async def get_scenario(scenario_id: str) -> ScenarioDetail:
    raise NotImplementedError("Sprint 2")


@router.post("/", response_model=ScenarioDetail)
async def create_scenario(req: ScenarioCreateRequest) -> ScenarioDetail:
    raise NotImplementedError("Sprint 2")


@router.put("/{scenario_id}", response_model=ScenarioDetail)
async def update_scenario(scenario_id: str, req: ScenarioUpdateRequest) -> ScenarioDetail:
    raise NotImplementedError("Sprint 2")
```

- [ ] **Step 3: Wire routes in api/main.py**

Read current `api/main.py` and add router mounting after the app creation line:
```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="ThermaNexus API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Route registration
from api.routes import scenario, optimize, pareto, mpc
app.include_router(scenario.router)
app.include_router(optimize.router)
app.include_router(pareto.router)
app.include_router(mpc.router)


@app.get("/health")
async def health():
    return {"status": "ok"}
```

- [ ] **Step 4: Verify API starts**

```bash
uv run python -c "
from api.main import app
print(f'Routes: {[r.path for r in app.routes]}')
"
```
Expected: list of route paths including `/health`, `/scenario/`, `/optimize/run`, `/pareto/run`, `/mpc/run`.

- [ ] **Step 5: Commit**

```bash
git add api/
git commit -m "feat: define API schemas and route signatures (locked contract)"
```

---

## Task 11: Finalize TypeScript Types and Create Missing Component Stubs

**Files:**
- Modify: `app/src/types/scenario.ts`
- Create: 10 missing component stub files
- Modify: `app/src/components/charts/index.ts`

- [ ] **Step 1: Update app/src/types/scenario.ts to match api/schemas.py**

Read current file, then update to include OptimizeResult, ParetoPoint, MPCRunRequest, MPCLogEntry types:

```typescript
// app/src/types/scenario.ts

export interface ScenarioMeta {
  id: string;
  name: string;
  description: string;
  base_preset?: string;
  created: string;
  tags: string[];
}

export interface BuildingCluster {
  archetype: string;
  count: number;
  floor_area_m2: number;
}

export interface Zone {
  id: string;
  name: string;
  building_clusters: BuildingCluster[];
}

export interface PipeDef {
  from_zone: string;
  to_zone: string;
  length_m: number;
  diameter_mm?: number;
  roughness_mm: number;
  heat_loss_coefficient_W_per_mK: number;
}

export interface NetworkDef {
  pipes: PipeDef[];
  pump_max_head_m: number;
  pump_efficiency: number;
}

export interface SpatialSection {
  zones: Zone[];
  network: NetworkDef;
}

export interface HeatingSeason {
  start: string;
  end: string;
}

export interface TemporalSection {
  heating_season: HeatingSeason;
  time_resolution_h: number;
  n_typical_days: number;
}

export interface SourceOverride {
  enabled: boolean;
  is_existing: boolean;
  retrofit?: {
    ramp_max_pct_per_h?: number;
    ramp_cost_CNY_per_MW_per_pct?: number;
    min_load_min?: number;
    min_load_cost_CNY_per_MW_per_pct?: number;
  };
  carbon_capture?: {
    capture_rate_max: number;
    regeneration_heat_MWh_per_tCO2: number;
    electricity_MWh_per_tCO2: number;
    capex_CNY_per_tCO2_per_h: number;
    opex_CNY_per_tCO2: number;
  };
}

export interface StorageOverride {
  enabled: boolean;
  capacity_MWh: number;
  power_MW: number;
}

export interface TechnologiesSection {
  sources: Record<string, SourceOverride>;
  storage: Record<string, StorageOverride>;
}

export interface Scenario {
  meta: ScenarioMeta;
  spatial: SpatialSection;
  temporal: TemporalSection;
  comfort: { T_min: number; T_max: number };
  economic: {
    discount_rate: number;
    fuel_prices: Record<string, number>;
    electricity_price_CNY_per_MWh: number;
    grid_emission_factor_tCO2_per_MWh: number;
  };
  network_params: {
    supply_temp_C: number;
    return_temp_C: number;
    ground_temp_C: number;
  };
  technologies: TechnologiesSection;
  optimization: {
    pareto: boolean;
    pareto_points: number;
    solver_timeout_s: number;
  };
}

// ── API response types (must match api/schemas.py) ─────────────

export interface OptimizeResult {
  status: string;
  objective?: number;
  solver_time_s?: number;
  capacity_mix: Record<string, number>;
  cost_breakdown: Record<string, number>;
  emissions: Record<string, number>;
}

export interface ParetoPoint {
  cost: number;
  emissions: number;
  scenario_id: string;
}

export interface MPCLogEntry {
  step: number;
  hour: number;
  dispatch: Record<string, number>;
  storage_soc: Record<string, number>;
  indoor_temp: Record<string, number>;
  objective: number;
}

export interface MPCResponse {
  status: string;
  log: MPCLogEntry[];
  comfort_violations: number;
  total_cost: number;
  total_emissions: number;
}
```

- [ ] **Step 2: Create missing component stubs**

Create 10 stub files (each returns a `<div>` with the component name for compilation):

```bash
cd /Users/admin/Code/PROJECT/CP-202611/app

# Scenario page components
cat > src/components/ScenarioForm.tsx << 'EOF'
export default function ScenarioForm() {
  return <div>ScenarioForm — Sprint 2</div>;
}
EOF

cat > src/components/ScenarioList.tsx << 'EOF'
export default function ScenarioList() {
  return <div>ScenarioList — Sprint 2</div>;
}
EOF

# Optimize page components
cat > src/components/OptimizeButton.tsx << 'EOF'
export default function OptimizeButton() {
  return <div>OptimizeButton — Sprint 3</div>;
}
EOF

cat > src/components/OptimizeProgress.tsx << 'EOF'
export default function OptimizeProgress() {
  return <div>OptimizeProgress — Sprint 3</div>;
}
EOF

cat > src/components/OptimizeResult.tsx << 'EOF'
export default function OptimizeResult() {
  return <div>OptimizeResult — Sprint 3</div>;
}
EOF

# Missing chart components
for chart in CostChart EmissionChart StorageChart ParetoChart SankeyChart; do
  cat > "src/components/charts/${chart}.tsx" << EOF
export default function ${chart}() {
  return <div>${chart} — Sprint 3</div>;
}
EOF
done
```

- [ ] **Step 3: Update charts/index.ts**

Verify all 7 chart exports are present:
```typescript
export { default as CapacityChart } from "./CapacityChart";
export { default as DispatchChart } from "./DispatchChart";
export { default as CostChart } from "./CostChart";
export { default as EmissionChart } from "./EmissionChart";
export { default as StorageChart } from "./StorageChart";
export { default as ParetoChart } from "./ParetoChart";
export { default as SankeyChart } from "./SankeyChart";
```

- [ ] **Step 4: Verify Next.js compiles**

```bash
cd app && npm install && npx next build
```
Expected: build succeeds (placeholder pages OK).

- [ ] **Step 5: Commit**

```bash
git add app/
git commit -m "feat: finalize TypeScript types and add missing component stubs"
```

---

## Task 12: Update __init__.py Files with Public API Exports

**Files:**
- Modify: all `thermanexus/*/__init__.py` files

- [ ] **Step 1: Update thermanexus/__init__.py**

```python
"""ThermaNexus — 城镇供热源荷匹配与规划-运行闭环模型."""

__version__ = "0.1.0"
```

- [ ] **Step 2: Update thermanexus/config/__init__.py**

```python
"""Configuration data models (Pydantic) and scenario JSON I/O."""

from thermanexus.config.models import (
    Config,
    TechnoEconomicConfig,
    SourceParams,
    StorageParams,
    EconomicParams,
    NetworkParams,
    ScenarioConfig,
)
from thermanexus.config.scenario import ScenarioModel, scenario_to_config, config_to_scenario

__all__ = [
    "Config",
    "TechnoEconomicConfig",
    "SourceParams",
    "StorageParams",
    "EconomicParams",
    "NetworkParams",
    "ScenarioConfig",
    "ScenarioModel",
    "scenario_to_config",
    "config_to_scenario",
]
```

- [ ] **Step 3: Update remaining __init__.py files**

`thermanexus/physics/__init__.py`:
```python
"""Physical component models."""
from thermanexus.physics.building import BuildingParams, Building1R1C, BuildingArchetype
from thermanexus.physics.heat_source import HeatSource
from thermanexus.physics.storage import ShortTermStorage, SeasonalStorage
from thermanexus.physics.network import PipeSegment, DistrictHeatingNetwork
from thermanexus.physics.piecewise import (
    PiecewiseLinear1D,
    PiecewiseLinear2D,
    ConvexHull,
    SegmentedPipe,
    TwoNodeStorage,
)
```

`thermanexus/optimization/__init__.py`:
```python
"""LP optimization models — investment, operation, Pareto."""
from thermanexus.optimization.solver import solve
from thermanexus.optimization.objectives import build_cost_objective, build_emission_objective
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.pareto import compute_payoff_table, run_epsilon_constraint, filter_pareto_set
```

`thermanexus/data/__init__.py`:
```python
"""Data pipeline — weather, demand, clustering, I/O."""
```

`thermanexus/analysis/__init__.py`:
```python
"""Post-optimization metrics — pure functions, no Pyomo references."""
```

`thermanexus/visualization/__init__.py`:
```python
"""Static matplotlib plots — for scripts only, NOT used by app/."""
```

`thermanexus/control/__init__.py`:
```python
"""MPC controller + dual neural network training and ONNX export.

Architecture:
  LoadForecaster (TFT): 72h history → 48h demand forecast
  MPCPolicy (ResMLP):   forecast + state → 6h dispatch
  MPCController:         rolling horizon, LP or NN mode

Browser inference chain:
  state → TFT (ONNX, <8ms) → forecast → ResMLP (ONNX, <0.5ms) → dispatch
        → Projection LP (≤100 vars, <5ms) → feasible control
"""
```

- [ ] **Step 4: Verify imports work after __init__.py updates**

```bash
uv run python -c "
from thermanexus.physics import Building1R1C, HeatSource, ShortTermStorage, PipeSegment
from thermanexus.optimization import solve, build_investment_model
from thermanexus.config import ScenarioModel
print('All public API imports OK')
"
```
Expected: `All public API imports OK`.

- [ ] **Step 5: Commit**

```bash
git add thermanexus/*/__init__.py thermanexus/__init__.py
git commit -m "feat: define public API exports for all thermanexus subpackages"
```

---

## Task 13: Migrate Scripts (run_all, demo, compare)

**Files:**
- Modify: `scripts/run_all.py`, `scripts/demo.py`, `scripts/compare.py`

- [ ] **Step 1: Copy scripts from old codebase**

```bash
cp ../CP-202611-orig/run_all.py scripts/run_all.py
cp ../CP-202611-orig/demo/demo.py scripts/demo.py
cp ../CP-202611-orig/compare_scenarios.py scripts/compare.py
```

- [ ] **Step 2: Replace imports in scripts**

```bash
for f in scripts/run_all.py scripts/demo.py scripts/compare.py; do
  sed -i '' 's/from src\.utils\.config import/from thermanexus.config.models import/g' "$f"
  sed -i '' 's/from src\.components\./from thermanexus.physics./g' "$f"
  sed -i '' 's/from src\.optimization\./from thermanexus.optimization./g' "$f"
  sed -i '' 's/from src\.data\./from thermanexus.data./g' "$f"
  sed -i '' 's/from src\.analysis\./from thermanexus.analysis./g' "$f"
  sed -i '' 's/from src\.visualization\./from thermanexus.visualization./g' "$f"
done
grep -rn "from src\." scripts/
```

- [ ] **Step 3: Fix known bug in compare.py**

The old `compare_scenarios.py` has a bug — `BuildingArchetype` called with wrong kwarg names. Find and fix:
```bash
grep -n "BuildingArchetype" scripts/compare.py
```

Replace occurrences of wrong parameter names:
- `U_wall=` → `U_wall_W_per_m2K=`
- `SHGC=` → `shgc=`
- `floor_height_m=` → `ceiling_height_m=`
- Remove `infiltration_ACH=` parameter (does not exist in BuildingArchetype)

- [ ] **Step 4: Verify scripts import**

```bash
uv run python -c "import scripts.run_all; import scripts.demo; print('Scripts import OK')"
```

- [ ] **Step 5: Commit**

```bash
git add scripts/
git commit -m "feat: migrate CLI scripts with import path updates and bug fix"
```

---

## Task 14: Final Integration Verification

- [ ] **Step 1: Run full test suite**

```bash
uv run pytest -v
```
Expected: 45 passed, 0 failed.

- [ ] **Step 2: Verify Next.js build**

```bash
cd app && npx next build
```
Expected: build succeeds.

- [ ] **Step 3: Verify API starts**

```bash
uv run uvicorn api.main:app --port 8000 &
sleep 2
curl http://localhost:8000/health
kill %1
```
Expected: `{"status":"ok"}`.

- [ ] **Step 4: Run coverage report**

```bash
uv run pytest -v --cov=thermanexus --cov-report=term-missing
```

- [ ] **Step 5: Final commit**

```bash
git add -A
git commit -m "chore: Sprint 1 complete — all 45 tests pass, Next.js compiles, API contracts locked"
```

---

*Sprint 1 gate: 45 tests pass in new structure, Next.js compiles, API schemas + TS types locked, scenario JSONs exist. Ready for parallel development in Sprint 2.*
