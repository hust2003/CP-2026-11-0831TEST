# Scenario Builder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bridge composer `gpkg + meta.json` output into validated `ScenarioModel` JSON (`data/composed/city/{city}/{city}-001.json`), starting with a single-zone MVP for 西安 that passes end-to-end optimization.

**Architecture:** One module `thermanexus/forge/scenario_builder.py` with an abstract `ScenarioBuilder` base + `SingleZoneBuilder` (MVP) + `MultiZoneBuilder` (stub for Phase 2) + a single public entry `build_scenario_from_composer(city, builder=SingleZoneBuilder)`. gpkg IO isolated in `_load_buildings` (geopandas, the only geopandas touch in forge/). Tunable constants live in `data/config/scenario_defaults.yaml` (PyYAML), loaded once and injected as `ScenarioDefaults`. Building-type→ARCHETYPE mapping is era-based per spec §6.

**Tech Stack:** Python 3.14, Pydantic v2, geopandas (loaders only), PyYAML, pytest, `contracts/{scenario,physical,archetypes}.py`, `thermanexus/forge/{spatial_clustering,topology_candidate,classification,siting_source}.py` (Phase 2 only).

---

## File Structure

**Create:**
- `thermanexus/forge/scenario_builder.py` — loaders (`_load_buildings`, `_load_meta`, `_load_scenario_defaults`), `ScenarioDefaults` schema, `ScenarioBuilder` base, `SingleZoneBuilder`, `MultiZoneBuilder` stub, `build_scenario_from_composer`
- `data/config/scenario_defaults.yaml` — tunable defaults
- `tests/test_scenario_builder.py` — pure-memory unit tests + one integration test

**Modify:**
- `pyproject.toml` — add `pyyaml>=6.0` to `dependencies` (runtime, because forge/ imports it)
- `thermanexus/forge/__init__.py` — export `build_scenario_from_composer`, `ScenarioBuilder`, `SingleZoneBuilder`, `MultiZoneBuilder`
- `thermanexus/forge/CLAUDE.md` — add PyYAML to deps table + `scenario_builder` to module inventory + public-interface table

---

## Task 1: Add PyYAML runtime dependency

**Files:**
- Modify: `pyproject.toml:8-21`

- [ ] **Step 1: Add pyyaml to main dependencies**

In the `dependencies` list (keep alphabetical-ish order; place after `pydantic>=2`), add:
```
"pyyaml>=6.0",
```

- [ ] **Step 2: Verify install**

Run: `uv sync`
Expected: succeeds, `pyyaml` resolves

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml
git commit -m "build: add pyyaml runtime dependency for scenario_builder config"
```

---

## Task 2: Create tunable defaults YAML

**Files:**
- Create: `data/config/scenario_defaults.yaml`

- [ ] **Step 1: Write the defaults file**

Create `data/config/scenario_defaults.yaml` with the full content shown in spec §7 (the YAML block). Key fields: `discount_rate: 0.05`, `grid_emission_factor_tCO2_per_MWh: 0.5817`, `fuel_prices` (gas 300, biomass 200, coal 120), `electricity_price_CNY_per_MWh: 650.0`, `archetype_mapping.u_wall_threshold: 0.8` + `heavy_eras`/`light_eras`, `heating_season` table (严寒/寒冷/夏热冬冷/夏热冬暖/温和), `technologies.default_enabled_sources` + `default_enabled_storage`.

Notes:
- biomass default is 200.0 (composer cannot produce provincial biomass prices → meta returns None → YAML fallback covers it)
- 夏热冬暖/温和 heating_season `none` means "no district heating"; `_map_temporal` must handle `none` → either skip temporal heating_season or raise. **Decision**: raise `ValueError` (a non-heating city shouldn't run the heating optimizer without explicit override) — document in the function docstring

- [ ] **Step 2: Validate YAML parses**

Run: `python -c "import yaml; d=yaml.safe_load(open('data/config/scenario_defaults.yaml')); print(list(d.keys()))"`
Expected: prints top-level keys list, no YAMLError

- [ ] **Step 3: Commit**

```bash
git add data/config/scenario_defaults.yaml
git commit -m "feat(scenario_builder): add tunable defaults YAML"
```

---

## Task 3: Failing test — single zone builds valid ScenarioModel (RED)

**Files:**
- Create: `tests/test_scenario_builder.py`

- [ ] **Step 1: Write the test (failing)**

```python
"""Tests for scenario_builder: composer → ScenarioModel bridge."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from contracts.archetypes import ARCHETYPES
from contracts.physical import BuildingRecord
from thermanexus.forge import SingleZoneBuilder, build_scenario_from_composer

# Synthetic but representative: 4 building types, all heated, known eras.
def _make_buildings() -> list[BuildingRecord]:
    return [
        BuildingRecord(
            building_id=1, building_type="residential", era="pre-1980",
            floor_area_m2=120.0, footprint_area_m2=40.0, n_floors=3,
            U_wall_W_per_m2K=1.2, U_roof_W_per_m2K=0.9, SHGC=0.6, ACH=0.4,
            climate_zone="2", centroid_lon=108.95, centroid_lat=34.27,
            is_heated=True,
        ),
        BuildingRecord(
            building_id=2, building_type="residential", era="post-2015",
            floor_area_m2=90.0, footprint_area_m2=30.0, n_floors=6,
            U_wall_W_per_m2K=0.5, U_roof_W_per_m2K=0.4, SHGC=0.45, ACH=0.5,
            climate_zone="2", centroid_lon=108.96, centroid_lat=34.28,
            is_heated=True,
        ),
        BuildingRecord(
            building_id=3, building_type="commercial", era=None,
            floor_area_m2=5000.0, footprint_area_m2=1200.0, n_floors=8,
            U_wall_W_per_m2K=0.6, U_roof_W_per_m2K=0.5, SHGC=0.4, ACH=1.0,
            climate_zone="2", centroid_lon=108.94, centroid_lat=34.26,
            is_heated=True,
        ),
        BuildingRecord(
            building_id=4, building_type="industrial", era="2001-2015",
            floor_area_m2=8000.0, footprint_area_m2=4000.0, n_floors=2,
            U_wall_W_per_m2K=0.7, U_roof_W_per_m2K=0.6, SHGC=0.3, ACH=2.0,
            climate_zone="2", centroid_lon=108.93, centroid_lat=34.25,
            is_heated=True,
        ),
    ]


def test_single_zone_builds_valid_model(tmp_path: Path) -> None:
    """Single-zone MVP: synthetic buildings → valid ScenarioModel."""
    buildings = _make_buildings()
    meta = {
        "city": "西安",
        "climate_zone": "2",
        "energy_prices": {
            "city": "西安",
            "electricity_tou_8760h": None,
            "electricity_flat": 650.0,
            "electricity_tou_ratio": None,
            "gas_price_CNY_per_MWh": 356.0,
            "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None,
            "source_note": "test",
        },
    }
    defaults_yaml = "data/config/scenario_defaults.yaml"

    builder = SingleZoneBuilder(defaults_yaml=defaults_yaml)
    model = builder.build(city="西安", buildings=buildings, meta=meta)

    # ScenarioModel validates required fields on construction
    assert model.meta.id == "西安-001"
    assert len(model.spatial.zones) == 1
    archetype_types = {a.type for a in model.spatial.zones[0].building_archetypes}
    # All mapped types must be valid ARCHETYPES keys
    assert archetype_types.issubset(set(ARCHETYPES.keys()))
    # residential era="pre-1980" → heavy, post-2015 → light → 2 residential keys present
    assert "residential_heavy" in archetype_types
    assert "residential_light" in archetype_types
    # Economic required fields present (Pydantic would have raised otherwise)
    assert model.economic.discount_rate == 0.05
    assert model.economic.fuel_prices.coal_CNY_per_MWh == 138.0
    assert model.economic.electricity_price_CNY_per_MWh == 650.0
    assert model.economic.grid_emission_factor_tCO2_per_MWh == 0.5817
    # Known issue regression guard (see Task 8): carbon stays 0 until LCA data is added
    assert model.economic.carbon_price_CNY_per_tCO2 == 0.0
    # Temporal
    assert model.temporal.heating_season.start == "11-01"
    assert model.temporal.n_typical_days == 12
    # Network empty (single-zone MVP)
    assert model.spatial.network.pipes == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_scenario_builder.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'thermanexus.forge.scenario_builder'` (or import error)

- [ ] **Step 3: Do not commit yet** — commit only after the test passes (Task 4).

---

## Task 4: Implement `scenario_builder.py` happy-path (GREEN for Task 3)

**Files:**
- Create: `thermanexus/forge/scenario_builder.py`

- [ ] **Step 1: Implement module skeleton + loaders + ScenarioDefaults**

Pseudocode (write real implementation, this is the structure):

```
scenario_builder.py

DEFAULTS_PATH = Path("data/config/scenario_defaults.yaml")

@dataclass(slots=True)
class ScenarioDefaults:       # Pydantic BaseModel preferred — validate YAML on load
    discount_rate: float
    grid_emission_factor: float
    fuel_prices: dict[str, float]          # keys: natural_gas, biomass, coal
    electricity_price: float
    u_wall_threshold: float
    heavy_eras: list[str]
    light_eras: list[str]
    heating_season: dict[str, dict[str, str]]  # climate_zone_name -> {start, end}
    enabled_sources: list[str]
    enabled_storage: list[str]

def _load_scenario_defaults(path) -> ScenarioDefaults:
    # yaml.safe_load → ScenarioDefaults(**...)  ; Pydantic validates

def _load_buildings(gpkg_path) -> list[BuildingRecord]:
    # gpd.read_file(gpkg_path, layer="buildings") → for each row, BuildingRecord(...) ;
    # is_heated defaults True (match composer gpkg_writer)

def _load_meta(meta_path) -> dict:
    # json.load
```

- [ ] **Step 2: Implement `ScenarioBuilder` base (abstract methods + build orchestration)**

```
class ScenarioBuilder(Protocol):   # or ABC; forge uses functions, so a Protocol
    def __init__(self, defaults_yaml: str | Path) -> None:
        self.defaults = _load_scenario_defaults(defaults_yaml)

    def build(self, city, buildings, meta, catalogue=None) -> ScenarioModel:
        zones = self._partition_zones(buildings, meta)
        pipes = self._build_pipes(zones)
        sites = self._build_sites(zones)
        return ScenarioModel(
            meta=self._map_meta(city, meta),
            spatial=SpatialConfig(zones=zones, network=NetworkConfig(pipes=pipes), heat_source_sites=sites),
            temporal=self._map_temporal(meta),
            comfort=ComfortConfig(),
            economic=self._map_economic(meta),
            network_params=NetworkParams(),
            technologies=self._map_technologies(),
            optimization=OptimizationConfig(),
        )

    def _partition_zones(self, buildings, meta) -> list[ZoneConfig]: ...  # abstract
    def _build_pipes(self, zones) -> list[PipeDef]: ...                  # abstract
    def _build_sites(self, zones) -> list[HeatSourceSite]: ...           # abstract
    def _map_meta(self, city, meta) -> ScenarioMeta: ...
    def _map_temporal(self, meta) -> TemporalConfig: ...  # reads climate_zone, handles "none" → ValueError
    def _map_technologies(self) -> TechnologyConfig: ...
    def _map_economic(self, meta) -> EconomicParams: ...  # meta→YAML→fallback precedence
```

- [ ] **Step 3: Implement `_map_building_type` (the core mapping)**

Key logic (real code, not pseudocode — keep it exact):
```python
def _map_building_type(
    self, gpkg_type: str, era: str | None, u_wall: float, climate_zone: str,
) -> str:
    _ZONE_NAME = {"1": "严寒", "2": "寒冷", "3": "夏热冬冷", "4": "夏热冬暖", "5": "温和"}
    zone_name = _ZONE_NAME.get(climate_zone, "寒冷")
    is_southern = zone_name in {"夏热冬冷", "夏热冬暖", "温和"}

    if gpkg_type == "residential":
        if era in self.defaults.heavy_eras:
            return "southern_residential" if is_southern else "residential_heavy"
        if era in self.defaults.light_eras:
            return "southern_residential" if is_southern else "residential_light"
        if era in {"2001-2015"}:
            heavy = u_wall > self.defaults.u_wall_threshold
            return "southern_residential" if is_southern else (
                "residential_heavy" if heavy else "residential_light"
            )
        # era is None → conservative default (heavy / southern_residential)
        return "southern_residential" if is_southern else "residential_heavy"
    if gpkg_type == "commercial":
        return "southern_commercial" if is_southern else "commercial"
    if gpkg_type == "industrial":
        return "industrial"
    if gpkg_type == "public":
        return "southern_commercial" if is_southern else "commercial"
    # Unknown → fallback + warning
    logging.warning("Unknown building_type %r, falling back to commercial", gpkg_type)
    return "commercial"
```

- [ ] **Step 4: Implement `SingleZoneBuilder`**

```python
class SingleZoneBuilder(ScenarioBuilder):
    def _partition_zones(self, buildings, meta) -> list[ZoneConfig]:
        heated = [b for b in buildings if b.is_heated]
        # aggregate: archetype_key -> (count, total_floor_area_m2)
        agg: dict[str, tuple[int, float]] = {}
        for b in heated:
            key = self._map_building_type(b.building_type, b.era, b.U_wall_W_per_m2K, meta["climate_zone"])
            cnt, area = agg.get(key, (0, 0.0))
            agg[key] = (cnt + 1, area + b.floor_area_m2)
        archetypes = [
            BuildingArchetypeRef(type=k, count=c, total_floor_area_m2=round(a, 2))
            for k, (c, a) in agg.items()
        ]
        return [ZoneConfig(id=meta["city"], name=meta["city"], building_archetypes=archetypes)]

    def _build_pipes(self, zones) -> list[PipeDef]:
        return []

    def _build_sites(self, zones) -> list[HeatSourceSite]:
        return []
```

`_map_meta` sets `id="{city}-001"`, `name=meta["city"]`, `description` (auto-generated one-liner), `tags=[zone_name]`, `base_preset=""`, `created=""`.

`_map_economic` precedence: `meta["energy_prices"]["gas_price_CNY_per_MWh"]` if not None → `self.defaults.fuel_prices["natural_gas"]` → same for coal/biomass (biomass meta is None in 西安 → YAML 200.0). `electricity_flat` from meta. `discount_rate` / `grid_emission_factor` from defaults (not in meta). `carbon_price=0.0`. `electricity_price_profile = meta["energy_prices"].get("electricity_tou_8760h")` — pass through as-is (8760 list or None).

`_map_temporal`: look up `self.defaults.heating_season[zone_name]`; if `start == "none"` raise `ValueError("City {!r} climate zone {!r} has no heating season — override temporal.heating_season explicitly".format(city, zone_name))`. Otherwise `HeatingSeason(start, end)`.

`_map_technologies`: build `TechnologyOverride(enabled=True, is_existing=False, overrides={})` for each source/storage in defaults lists.

- [ ] **Step 5: Implement `MultiZoneBuilder` stub**

```python
class MultiZoneBuilder(ScenarioBuilder):
    """Phase 2 placeholder — raises if build() is called before implementation.

    splitting/pipe/siting logic lives here in Phase 2. Provided so callers can
    import it and subtype checks pass.
    """

    def _partition_zones(self, buildings, meta):
        raise NotImplementedError("MultiZoneBuilder is a Phase 2 placeholder")

    def _build_pipes(self, zones):
        raise NotImplementedError("MultiZoneBuilder is a Phase 2 placeholder")

    def _build_sites(self, zones):
        raise NotImplementedError("MultiZoneBuilder is a Phase 2 placeholder")
```

- [ ] **Step 6: Implement public entry `build_scenario_from_composer`**

```python
def build_scenario_from_composer(
    city: str,
    builder: type[ScenarioBuilder] = SingleZoneBuilder,
    *,
    catalogue: TechnoEconomicConfig | None = None,
    defaults_yaml: str | Path = DEFAULTS_PATH,
) -> ScenarioModel:
    city_dir = Path("data/composed/city") / city
    gpkg_path = city_dir / f"{city}.gpkg"
    meta_path = city_dir / f"{city}_meta.json"
    buildings = _load_buildings(gpkg_path)
    meta = _load_meta(meta_path)
    return builder(defaults_yaml=defaults_yaml).build(
        city=city, buildings=buildings, meta=meta, catalogue=catalogue,
    )
```

- [ ] **Step 7: Run Task 3 test — verify it passes**

Run: `uv run pytest tests/test_scenario_builder.py::test_single_zone_builds_valid_model -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add thermanexus/forge/scenario_builder.py tests/test_scenario_builder.py
git commit -m "feat(forge): add scenario_builder single-zone MVP with YAML defaults"
```

---

## Task 5: Unknown building_type warns + falls back (RED→GREEN)

**Files:**
- Modify: `tests/test_scenario_builder.py`, `thermanexus/forge/scenario_builder.py`

- [ ] **Step 1: Write the failing test** (append to test file)

```python
def test_unmapped_type_warns_and_falls_back(caplog) -> None:
    rec = BuildingRecord(
        building_id=99, building_type="church", era=None,
        floor_area_m2=300.0, footprint_area_m2=200.0, n_floors=1,
        U_wall_W_per_m2K=1.0, U_roof_W_per_m2K=0.8, SHGC=0.5, ACH=0.6,
        climate_zone="2", centroid_lon=108.95, centroid_lat=34.27, is_heated=True,
    )
    meta = {"city": "西安", "climate_zone": "2", "energy_prices": {"city": "西安",
            "electricity_flat": 650.0, "gas_price_CNY_per_MWh": 356.0,
            "coal_price_CNY_per_MWh": 138.0, "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None, "source_note": "t"}}
    with caplog.at_level(logging.WARNING):
        model = SingleZoneBuilder().build(
            city="西安", buildings=[rec], meta=meta)
    assert any("church" in r.message for r in caplog.records), \
        "Expected a warning mentioning the unmapped type 'church'"
    archetypes = model.spatial.zones[0].building_archetypes
    assert len(archetypes) == 1
    assert archetypes[0].type == "commercial"  # fallback target
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_scenario_builder.py::test_unmapped_type_warns_and_falls_back -v`
Expected: FAIL — warning not logged (if `logging.warning` branch missing) or AssertionError

- [ ] **Step 3: The `_map_building_type` from Task 4 already has the `logging.warning` + `return "commercial"` fallback branch.** If Step 2 failed only because caplog captured nothing, check that `logging.warning` is imported. No logic change should be needed — re-run to confirm pass.

Run: `uv run pytest tests/test_scenario_builder.py::test_unmapped_type_warns_and_falls_back -v`
Expected: PASS (after confirming import `logging` is present in scenario_builder.py)

- [ ] **Step 4: Commit**

```bash
git add thermanexus/forge/scenario_builder.py tests/test_scenario_builder.py
git commit -m "feat(scenario_builder): warn + fallback for unknown building_type"
```

---

## Task 6: Unheated buildings are excluded (RED→GREEN)

**Files:**
- Modify: `tests/test_scenario_builder.py`

- [ ] **Step 1: Write the failing test**

```python
def test_unheated_excluded() -> None:
    buildings = _make_buildings() + [
        BuildingRecord(
            building_id=5, building_type="residential", era="post-2015",
            floor_area_m2=9999.0, footprint_area_m2=30.0, n_floors=6,
            U_wall_W_per_m2K=0.5, U_roof_W_per_m2K=0.4, SHGC=0.45, ACH=0.5,
            climate_zone="2", centroid_lon=108.96, centroid_lat=34.28,
            is_heated=False,  # <- should be excluded
        ),
    ]
    meta = {"city": "西安", "climate_zone": "2", "energy_prices": {"city": "西安",
            "electricity_flat": 650.0, "gas_price_CNY_per_MWh": 356.0,
            "coal_price_CNY_per_MWh": 138.0, "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None, "source_note": "t"}}
    model = SingleZoneBuilder().build(city="西安", buildings=buildings, meta=meta)
    all_area = sum(a.total_floor_area_m2 for a in model.spatial.zones[0].building_archetypes)
    # The 9999.0 m² unheated building must not be present
    assert all_area < 9999.0, "Unheated building was incorrectly included"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_scenario_builder.py::test_unheated_excluded -v`
Expected: FAIL — `all_area >= 9999.0` (the `is_heated` filter only exists in `SingleZoneBuilder._partition_zones` from Task 4; if the filter was omitted, this exposes it)

- [ ] **Step 3: Confirm Task 4's filter `heated = [b for b in buildings if b.is_heated]` is present.** Add it if missing, then re-run.

Run: `uv run pytest tests/test_scenario_builder.py::test_unheated_excluded -v`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add thermanexus/forge/scenario_builder.py tests/test_scenario_builder.py
git commit -m "feat(scenario_builder): exclude unheated buildings from aggregation"
```

---

## Task 7: Economic meta-precedence + southern climate zone mapping (RED→GREEN)

**Files:**
- Modify: `tests/test_scenario_builder.py`

- [ ] **Step 1: Write the failing test (two behaviors)**

```python
def test_economic_uses_meta_over_yaml() -> None:
    """meta provides gas=999 → model must reflect meta, not YAML default."""
    buildings = _make_buildings()
    meta = {"city": "西安", "climate_zone": "2", "energy_prices": {"city": "西安",
            "electricity_flat": 650.0, "gas_price_CNY_per_MWh": 999.0,   # meta override
            "coal_price_CNY_per_MWh": 138.0, "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None, "source_note": "t"}}
    model = SingleZoneBuilder().build(city="西安", buildings=buildings, meta=meta)
    assert model.economic.fuel_prices.natural_gas_CNY_per_MWh == 999.0


def test_southern_climate_zone_selects_southern_archetype() -> None:
    """A southern-zone city (zone=3) must map residential to southern_residential."""
    # Clone buildings but set climate_zone=3 (夏热冬冷)
    south = []
    for b in _make_buildings():
        south.append(evolve(b, climate_zone="3"))   # pydantic evolve or dataclasses.replace
    meta = {"city": "武汉", "climate_zone": "3", "energy_prices": {"city": "武汉",
            "electricity_flat": 650.0, "gas_price_CNY_per_MWh": 356.0,
            "coal_price_CNY_per_MWh": 138.0, "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None, "source_note": "t"}}
    model = SingleZoneBuilder().build(city="武汉", buildings=south, meta=meta)
    archetype_types = {a.type for a in model.spatial.zones[0].building_archetypes}
    assert "southern_residential" in archetype_types
    assert "residential_heavy" not in archetype_types
```

Note: `BuildingRecord` is a `@dataclass(slots=True)` — use `dataclasses.replace(b, climate_zone="3")` to evolve. Add `import dataclasses` to the test file.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_scenario_builder.py::test_economic_uses_meta_over_yaml tests/test_scenario_builder.py::test_southern_climate_zone_selects_southern_archetype -v`
Expected: FAIL — meta precedence defaults to YAML (gas 356) OR southern mapping not wired

- [ ] **Step 3: Verify implementation from Task 4 already handles both.** `_map_economic` should read `meta["energy_prices"]["gas_price_CNY_per_MWh"]` if not None; `_map_building_type` zone_name lookup already routes southern zone. If either branch is missing, add it, then re-run.

Run: `uv run pytest tests/test_scenario_builder.py::test_economic_uses_meta_over_yaml tests/test_scenario_builder.py::test_southern_climate_zone_selects_southern_archetype -v`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add thermanexus/forge/scenario_builder.py tests/test_scenario_builder.py
git commit -m "feat(scenario_builder): economic meta-precedence + southern archetype routing"
```

---

## Task 8: Known-issue regression guard (RED→GREEN)

**Files:**
- Modify: `tests/test_scenario_builder.py`

- [ ] **Step 1: Write the failing test**

```python
def test_electric_cost_zero_is_known_issue() -> None:
    """builder must NOT silently 'fix' the electric OPEX=0 gap.

    Setting carbon_price > 0 masks a real data gap; the correct behavior is to
    keep carbon_price=0 and rely on follow-up LCA data from composer / a future
    carbon spec. This test guards against a well-meaning regression.
    """
    buildings = _make_buildings()
    meta = {"city": "西安", "climate_zone": "2", "energy_prices": {"city": "西安",
            "electricity_flat": 650.0, "gas_price_CNY_per_MWh": 356.0,
            "coal_price_CNY_per_MWh": 138.0, "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None, "source_note": "t"}}
    model = SingleZoneBuilder().build(city="西安", buildings=buildings, meta=meta)
    assert model.economic.carbon_price_CNY_per_tCO2 == 0.0  # known issue — do not paper over
```

- [ ] **Step 2: Run test to verify it passes immediately**

Run: `uv run pytest tests/test_scenario_builder.py::test_electric_cost_zero_is_known_issue -v`
Expected: PASS (Task 4 already sets carbon_price=0.0). If it PASSES at first run, the test is still valuable as regression guard — keep it.

- [ ] **Step 3: Commit**

```bash
git add tests/test_scenario_builder.py
git commit -m "test(scenario_builder): add carbon_price=0 known-issue regression guard"
```

---

## Task 9: End-to-end integration test — 西安 gpkg → optimize (RED→GREEN)

**Files:**
- Modify: `tests/test_scenario_builder.py`

- [ ] **Step 1: Write the failing test**

```python
@pytest.mark.integration
def test_xi_an_end_to_end(tmp_path: Path) -> None:
    """Real 西安 gpkg → ScenarioModel → write JSON → optimize pipeline."""
    from thermanexus.api.routes.optimize import _run_optimize_pipeline

    # Build from real composer output
    model = build_scenario_from_composer("西安")
    assert isinstance(model, ScenarioModel)

    # Write JSON (mirrors how the API will serve it)
    out_dir = Path("data/composed/city/西安")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "西安-001.json"
    out_path.write_text(model.model_dump_json(ensure_ascii=False, indent=2), encoding="utf-8")
    assert out_path.exists()

    # Run the same pipeline the API calls (uses _load_scenario + _run_optimize_pipeline)
    result = _run_optimize_pipeline("西安-001")
    assert result.status == "optimal", f"Expected optimal, got {result.status}"
    assert result.objective > 0.0, "Objective should be positive for a real city"
    # Capacity sanity: no source should exceed 1e9 (old bug) or be zero
    total_capacity = sum(v for v in result.capacities.values())
    assert 0.0 < total_capacity < 1e9, f"Implausible total capacity: {total_capacity}"
```

Note: `_run_optimize_pipeline` and `result.capacities` shape depend on the existing API route — look at `thermanexus/api/routes/optimize.py` to adapt the assertion names (attribute vs dict). If `_run_optimize_pipeline` returns a dataclass with `.status`/`.objective`, use attribute access as shown.

- [ ] **Step 2: Run integration test**

Run: `uv run pytest tests/test_scenario_builder.py::test_xi_an_end_to_end -v -m integration`
Expected: PASS (investment LP ~ seconds for a single zone)

- [ ] **Step 3: Commit**

```bash
git add tests/test_scenario_builder.py
git commit -m "test(scenario_builder): add 西安 end-to-end integration test"
```

---

## Task 10: Wire into forge public API + docs

**Files:**
- Modify: `thermanexus/forge/__init__.py`, `thermanexus/forge/CLAUDE.md`

- [ ] **Step 1: Update `thermanexus/forge/__init__.py`**

Add the import block (alphabetical-ish within the existing style):
```python
from thermanexus.forge.scenario_builder import (
    MultiZoneBuilder,
    ScenarioBuilder,
    SingleZoneBuilder,
    build_scenario_from_composer,
)
```
Append the same four names to `__all__`.

- [ ] **Step 2: Update `thermanexus/forge/CLAUDE.md`**

In the **依赖规则** bullet list, add `PyYAML` to the `forge/ 只依赖:` set.

In the **模块职责与实现状态** table, add a row:
```
| `scenario_builder.py` | composer gpkg+meta → ScenarioModel JSON (loaders + SingleZoneBuilder + MultiZoneBuilder) | ~350 | ✅ MVP |
```

In the **公开接口** table, add:
```
| `build_scenario_from_composer(city, builder=SingleZoneBuilder) -> ScenarioModel` | `thermanexus.forge.scenario_builder` | API / CLI |
| `ScenarioBuilder / SingleZoneBuilder / MultiZoneBuilder` | `thermanexus.forge.scenario_builder` | Phase 2 扩展 |
```

- [ ] **Step 3: Verify imports work**

Run: `uv run python -c "from thermanexus.forge import build_scenario_from_composer, SingleZoneBuilder; print('OK')"`
Expected: prints `OK`

- [ ] **Step 4: Run the full scenario_builder test suite**

Run: `uv run pytest tests/test_scenario_builder.py -v`
Expected: all 7 tests pass (6 unit + 1 integration)

- [ ] **Step 5: Commit**

```bash
git add thermanexus/forge/__init__.py thermanexus/forge/CLAUDE.md
git commit -m "feat(forge): expose scenario_builder in public API + update CLAUDE.md"
```

---

## Task 11: Final verification + lint + typecheck

**Files:** (none — verification only)

- [ ] **Step 1: Lint**

Run: `uv run ruff check thermanexus/forge/scenario_builder.py tests/test_scenario_builder.py`
Expected: clean (ruff already excludes `tests/` strictness but new code must pass)

- [ ] **Step 2: Type check**

Run: `uv run mypy --strict thermanexus/forge/scenario_builder.py`
Expected: no errors (mypy excludes `tests/` but must pass on scenario_builder.py). Note: geopandas/stubs may be loose — use `# type: ignore[import-untyped]` sparingly if only for `gpd.read_file` return type.

- [ ] **Step 3: Full test + coverage**

Run: `uv run pytest tests/test_scenario_builder.py -v --cov=thermanexus.forge --cov-report=term-missing`
Expected: all tests pass, ≥80% coverage on `scenario_builder.py`

- [ ] **Step 4: Commit only if there were fixes**

If lint/typecheck forced changes, commit them. Otherwise, no commit needed.

---

## Self-Review (run after writing all tasks)

- [ ] **Spec coverage:** walk spec §4–§11 — each design decision (D1–D6) and component (loader, defaults, mapping, economic, temporal, technologies, extension) maps to a task. §12 testing maps to Tasks 3–9.
- [ ] **Placeholder scan:** all code blocks show real code or clearly-labeled pseudocode; no "TBD" / "similar to Task N".
- [ ] **Type consistency:** `ScenarioDefaults` declared once (Task 4) and reused; `_map_building_type` signature stable across Tasks 4,5,6,7; `build_scenario_from_composer` signature consistent in Task 4 + Task 9.
