# Carbon Spec Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Flip `carbon_price` from hard-coded `0.0` → YAML-configurable with non-zero default **80.0 CNY/tCO₂** (中国全国碳市场 2025-26 均价) so the already-correct carbon-tax terms in `build_cost_objective` activate, and Xi'an single-city investment LP re-allocates away from 100% electric_boiler by true capex+opex+carbon competition.

**Architecture:** Config-only change flowing `scenario_defaults.yaml` → `ScenarioDefaults` → `_map_economic` → `ScenarioModel.economic.carbon_price_CNY_per_tCO₂` → `build_cost_objective` (unchanged). The carbon-tax formulas in `objectives.py` (lines 123-137) are guarded by `if carbon_price > 0.0` which is currently never true; flipping the default activates them. Per spec §5.4: **no change** to `objectives.py`, `contracts/scenario.py`, `techno_economic.json`, or any source `emission_factor`. No fake carbon rate is injected.

**Tech Stack:** Python 3.14, Pydantic v2, PyYAML, pytest, ruff (line-length 100), mypy --strict.

**Design spec (authoritative):** `docs/superpowers/specs/2026-07-19-carbon-spec-and-phase-2-design.md` §5.

---

## File Structure

**Modify (4 files):**
- `data/config/scenario_defaults.yaml` — add `carbon_price_CNY_per_tCO₂: 80.0`
- `thermanexus/forge/scenario_builder.py` — `ScenarioDefaults` field + `_load_scenario_defaults` parse (with KeyError-defensiveness P1 fix, HANDOFF line 119) + `_map_economic` flip + docstring update
- `tests/test_scenario_builder.py` — flip `test_electric_cost_zero_is_known_issue` + flip carbon assertion in `test_single_zone_builds_valid_model` + add Xi'an end-to-end non-zero carbon + re-allocation tests

**Verify-only (no change, confirm pre-conditions):**
- `thermanexus/optimization/objectives.py` — carbon-tax terms already correct (lines 123-137)
- `contracts/scenario.py` — `carbon_price_CNY_per_tCO₂` field already exists (line 282, default 0.0)

---

## Pre-conditions (verify before editing)

These confirm the plan's "don't touch these files" assumptions are sound.

- [ ] **Confirm objectives.py needs no edit**

Run: `grep -n "carbon_price" thermanexus/optimization/objectives.py`
Expected: 4 hits — `carbon_price = config.economic.carbon_price_CNY_per_tCO₂` (line 84), two guarded source terms `if carbon_price > 0.0 and ef > 0.0` (line 123), guarded grid term `if carbon_price > 0.0 and grid_ef > 0.0` (line 136). The formulas are correct; they just need `carbon_price > 0`.

- [ ] **Confirm EconomicParams field exists**

Run: `grep -n "carbon_price_CNY_per_tCO₂" contracts/scenario.py`
Expected: field declared line 273, default `0.0` at line 282. No change needed — `_map_economic` already sets this field, we only change the value it writes.

- [ ] **Confirm current broken behavior (baseline)**

Run: `uv run pytest tests/test_scenario_builder.py::test_electric_cost_zero_is_known_issue tests/test_scenario_builder.py::test_single_zone_builds_valid_model -v --no-cov`
Expected: PASS (both assert `carbon_price == 0.0`). This is the "fixed wrong" baseline these tests will flip.

---

## Task 1: Add `carbon_price_CNY_per_tCO₂` to the defaults YAML

**Files:**
- Modify: `data/config/scenario_defaults.yaml`

- [ ] **Step 1: Add the carbon price key**

In `data/config/scenario_defaults.yaml`, add a `carbon_price_CNY_per_tCO₂` key at the **top level** alongside `discount_rate` / `grid_emission_factor_tCO₂_per_MWh` (carbon-economics block). Insert after the `grid_emission_factor_tCO₂_per_MWh` line:

```yaml
carbon_price_CNY_per_tCO2: 80.0   # 全国碳市场均价 ~80 CNY/tCO2（2025-26 参考价，可调）。
                                  # 设为 0 可退回到无碳税行为。非零值激活 objectives.py 碳税项。
```

Notes:
- Use the `carbon_price_CNY_per_tCO₂` spelling to mirror `EconomicParams.carbon_price_CNY_per_tCO₂` (the ` contracts/` field uses the subscript `₂`). YAML keys are ASCII-safe here; the builder maps explicitly so the spelling need not match exactly, but matching the spec §5.1 example reduces cognitive load.
- 80.0 CNY/tCO₂ is the 全国碳市场 2025-26 均价 (spec D1, open question Q5). It is a user-facing knob — not a code constant — so it lives in YAML per the file header's contract.

- [ ] **Step 2: Validate YAML still parses**

Run: `python -c "import yaml; d=yaml.safe_load(open('data/config/scenario_defaults.yaml')); print('carbon_price_CNY_per_tCO2 =', d['carbon_price_CNY_per_tCO2'])"`
Expected: `carbon_price_CNY_per_tCO2 = 80.0`, no YAMLError.

- [ ] **Step 3: Commit**

```bash
git add data/config/scenario_defaults.yaml
git commit -m "feat(scenario_defaults): add configurable carbon_price_CNY_per_tCO2 (80 CNY/tCO2)"
```

---

## Task 2: Wire carbon_price through ScenarioDefaults + builder (RED)

**Files:**
- Modify: `thermanexus/forge/scenario_builder.py`

This task makes the two builder changes. After it, `_map_economic` will write `dp.carbon_price_CNY_per_tCO₂` (currently 0, soon 80 once YAML is parsed) instead of hard-coded `0.0`. We do this *after* Task 1 so the YAML key exists when the loader parses it.

- [ ] **Step 1: Add the field to `ScenarioDefaults`**

In `thermanexus/forge/scenario_builder.py`, add `carbon_price_CNY_per_tCO₂: float` to the `ScenarioDefaults` model. Append it in the field list (after `enabled_storage`, line 152) and document it in the class docstring `Attributes` block:

```python
    carbon_price_CNY_per_tCO₂: float
        Carbon price for emissions costing [CNY/tCO₂].  Non-zero values
        activate the carbon-tax terms in ``objectives.build_cost_objective``
        (guarded by ``if carbon_price > 0.0``).  Sourced from
        ``scenario_defaults.yaml``.
```

And in the field body:
```python
    carbon_price_CNY_per_tCO₂: float
```

(field at line 152, add after `enabled_storage: list[str]`).

- [ ] **Step 2: Parse the key in `_load_scenario_defaults` AND wrap top-level parse in friendly error (P1 tech debt, HANDOFF line 119)**

Replace the body of `_load_scenario_defaults` (lines 178-192). The current code does a bare `raw["archetype_mapping"]` / `raw["technologies"]` etc. — a missing top-level key raises a bare `KeyError` with no file context. Wrap the whole parse-and-construct in a `try/except` that re-raises a friendly `ValueError` naming the missing key and the YAML path. This is the HANDOFF §P1 item ("`_load_scenario_defaults` 缺顶层 KeyError 防御 → 应 wrap 友好 ValidationError"):

```python
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    try:
        archetype = raw["archetype_mapping"]
        technologies = raw["technologies"]
        return ScenarioDefaults(
            discount_rate=raw["discount_rate"],
            grid_emission_factor_tCO2_per_MWh=raw["grid_emission_factor_tCO2_per_MWh"],
            fuel_prices=_FuelPricesYAML(**raw["fuel_prices"]),
            electricity_price_CNY_per_MWh=raw["electricity_price_CNY_per_MWh"],
            u_wall_threshold=archetype["u_wall_threshold"],
            heavy_eras=list(archetype["heavy_eras"]),
            light_eras=list(archetype["light_eras"]),
            heating_season=raw["heating_season"],
            enabled_sources=list(technologies["default_enabled_sources"]),
            enabled_storage=list(technologies["default_enabled_storage"]),
            carbon_price_CNY_per_tCO₂=raw["carbon_price_CNY_per_tCO2"],
        )
    except KeyError as exc:
        raise ValueError(
            f"scenario_defaults.yaml missing required top-level key {exc!r} "
            f"— check {Path(path).resolve()}"
        ) from exc
```

Notes:
- The `except KeyError` catch wraps **only** the key-access block, NOT the `yaml.safe_load` call — a malformed YAML should still raise the native `yaml.YAMLError` so the user gets a parse-location message. The docstring's `Raises` already lists both `yaml.YAMLError` and `pydantic.ValidationError`; add `ValueError` to the list:
  ```
  Raises
  ------
  ValueError
      If the YAML is missing a required top-level key.
  yaml.YAMLError, pydantic.ValidationError
      If the file fails to parse or validate.
  ```
- `carbon_price_CNY_per_tCO₂` is a required field (no default) in `ScenarioDefaults`. This is intentional: the YAML *always* ships the key (Task 1), and a missing key should fail loudly with a helpful message rather than silently falling back to 0.0 — exactly the P1 fix. This matches how `discount_rate`, `grid_emission_factor_tCO₂_per_MWh` etc. are already required with no default.

- [ ] **Step 3: Flip `_map_economic` to read from defaults**

In `_map_economic` (line 507), replace the hard-coded `0.0`:

```python
            carbon_price_CNY_per_tCO₂=dp.carbon_price_CNY_per_tCO₂,
```

- [ ] **Step 4: Update `_map_economic` docstring**

The docstring (line 475) currently reads:
```
        - ``carbon_price``: **hard-coded 0.0** (known issue, spec §11 / Task 8).
```
Replace with:
```
        - ``carbon_price``: from ``scenario_defaults.yaml``
          (``carbon_price_CNY_per_tCO₂``), non-zero default ~80 CNY/tCO₂
          (spec §5, D1).  Previously hard-coded 0.0 — that "known issue" is
          resolved by this change.
```

- [ ] **Step 5: Run the scenario_builder suite — expect the two carbon assertions to now FAIL (RED)**

Run: `uv run pytest tests/test_scenario_builder.py::test_electric_cost_zero_is_known_issue tests/test_scenario_builder.py::test_single_zone_builds_valid_model -v --no-cov`
Expected: **FAIL** — both assert `carbon_price == 0.0` but the builder now emits `80.0`. This is the expected RED state proving the config flip took effect before we update the assertions.

- [ ] **Step 6: Do not commit yet** — commit only after the flipped tests pass (Task 3).

---

## Task 3: Flip the carbon tests + add override test (RED → GREEN)

**Files:**
- Modify: `tests/test_scenario_builder.py`

The `test_electric_cost_zero_is_known_issue` test's *intent* (spec §5.3) changes from "guard zero carbon price" → "guard carbon_price is configurable with non-zero default". The carbon assertion inside `test_single_zone_builds_valid_model` (line 86) must flip too, otherwise it breaks for the right reason.

- [ ] **Step 1: Flip `test_single_zone_builds_valid_model` carbon assertion**

In `test_single_zone_builds_valid_model` (line 85-86), the comment+assertion read:
```python
    # Known issue regression guard (see Task 8): carbon stays 0 until LCA data is added
    assert model.economic.carbon_price_CNY_per_tCO₂ == 0.0
```
Replace with:
```python
    # Carbon price now YAML-configurable with non-zero default (spec §5 D1).
    # 80.0 CNY/tCO2 is the 2025-26 全国碳市场均价 fallback.
    assert model.economic.carbon_price_CNY_per_tCO₂ == 80.0
```

- [ ] **Step 2: Rewrite `test_electric_cost_zero_is_known_issue`**

Replace the whole test (lines 193-214) with a test that guards the *new* contract — configurable + non-zero default. Keep the original name (it documents the heritage) but flip its assertion.

Note: the test file already imports `Path` (line 8) but not `yaml` — add `import yaml` near the top with the other stdlib imports.

```python
def test_electric_cost_zero_is_known_issue(tmp_path: Path) -> None:
    """carbon_price is now YAML-configurable with a NON-ZERO default.

    Historical context (the original "known issue"): carbon_price was
    hard-coded 0.0, which masked electric-tech emissions (no LCA data).
    That gap is resolved NOT by injecting a fake emission_factor (spec §1,
    rejected alternative) but by flipping carbon_price to a real non-zero
    default so the already-correct carbon-tax terms in
    ``objectives.build_cost_objective`` activate.

    This test guards BOTH:
      1. the YAML default is non-zero (not silently regressed back to 0.0), and
      2. the value is configurable (a custom YAML override is honored).
    """
    from thermanexus.forge import SingleZoneBuilder

    buildings = _make_buildings()
    meta = {
        "city": "西安", "climate_zone": "2",
        "energy_prices": {"city": "西安", "electricity_flat": 650.0,
            "gas_price_CNY_per_MWh": 356.0, "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None,
            "source_note": "t"},
    }

    # (1) Default YAML → non-zero carbon price.
    model = SingleZoneBuilder().build(city="西安", buildings=buildings, meta=meta)
    assert model.economic.carbon_price_CNY_per_tCO₂ != 0.0, (
        "carbon_price default must be non-zero to activate carbon-tax terms"
    )
    assert model.economic.carbon_price_CNY_per_tCO₂ == 80.0

    # (2) A custom YAML override is honored → proves it is a user-facing
    #     knob, not a new hard-coded constant.  Use an isolated temp YAML.
    defaults = yaml.safe_load(
        Path("data/config/scenario_defaults.yaml").read_text(encoding="utf-8")
    )
    defaults["carbon_price_CNY_per_tCO₂"] = 0.0
    custom_path = tmp_path / "custom_defaults.yaml"
    custom_path.write_text(yaml.safe_dump(defaults), encoding="utf-8")
    model_zero = SingleZoneBuilder(defaults_yaml=custom_path).build(
        city="西安", buildings=buildings, meta=meta)
    assert model_zero.economic.carbon_price_CNY_per_tCO₂ == 0.0, (
        "carbon_price must be overridable via scenario_defaults.yaml"
    )
```

- [ ] **Step 3: Run the two flipped tests — expect GREEN**

Run: `uv run pytest tests/test_scenario_builder.py::test_electric_cost_zero_is_known_issue tests/test_scenario_builder.py::test_single_zone_builds_valid_model -v --no-cov`
Expected: **PASS**. Both now agree the default is 80.0 and the override path works.

- [ ] **Step 4: Commit**

```bash
git add thermanexus/forge/scenario_builder.py tests/test_scenario_builder.py
git commit -m "feat(scenario_builder): flip carbon_price to YAML-configurable non-zero default (spec D1)

- add carbon_price_CNY_per_tCO2 field to ScenarioDefaults (80 CNY/tCO2)
- read carbon_price through _map_economic from YAML instead of hard-coded 0.0
- wrap top-level YAML parse in friendly ValueError (P1: HANDOFF KeyError defense)
- flip test_electric_cost_zero_is_known_issue → 'configurable + non-zero default' guard
- flip carbon assertion in test_single_zone_builds_valid_model (0.0 → 80.0)"
```

---

## Task 4: Xi'an end-to-end — re-allocation away from 100% electric_boiler (RED → GREEN integration)

**Files:**
- Modify: `tests/test_scenario_builder.py`

This is the spec §5.5 success criterion: the Xi'an investment LP must no longer return 100% electric_boiler. It requires the real 西安 gpkg, so it's an integration test (marked `@pytest.mark.integration`) — it will be RED only in the sense that it's newly added and proves the end-to-end behavior; with Tasks 1-3 done it should pass.

- [ ] **Step 1: Append the integration test**

```python
@pytest.mark.integration
def test_xi_an_carbon_reallocates_away_from_all_electric() -> None:
    """Success criterion (spec §5.5): with carbon_price=80, Xi'an mix is no
    longer 100% electric_boiler.

    Before the fix, carbon_price=0 made electric_boiler artificially cheap
    (capex + electricity, no carbon cost) → the solver picked it for 100% of
    capacity.  With carbon_price=80 the grid carbon term
    (``carbon_price * grid_ef * x_grid_import`` in objectives.py:137) now
    penalizes grid-electric sources, so some other source(s) must win on
    true capex+opex+carbon competition.
    """
    from thermanexus.api.routes.optimize import _run_optimize_pipeline

    model = build_scenario_from_composer("西安")
    # The builder must have picked up the non-zero default from YAML.
    assert model.economic.carbon_price_CNY_per_tCO₂ == 80.0

    # Run the investment LP on typical days (same pipeline as the API).
    result = _run_optimize_pipeline("西安-001")
    assert result["status"] == "optimal", (
        f"Expected optimal, got {result.get('status')}: {result.get('detail')}"
    )

    # capacities: dict[zone_id, dict[tech_id, capacity_MW]]
    zone_caps = result["capacities"]
    assert len(zone_caps) == 1, "single-zone MVP expects exactly one zone"
    tech_caps = next(iter(zone_caps.values()))
    total = sum(tech_caps.values())
    assert total > 0.0, "total capacity must be positive"
    elec = tech_caps.get("electric_boiler", 0.0)
    # The key assertion: electric_boiler is NOT 100% of the mix.
    assert elec < total, (
        f"electric_boiler should no longer be 100% of capacity "
        f"(electric_boiler={elec:.2f}, total={total:.2f})"
    )
    # And at least two distinct sources carry capacity (real competition).
    active_sources = [t for t, c in tech_caps.items() if c > 1e-3]
    assert len(active_sources) >= 2, (
        f"Expected ≥2 active sources after carbon pricing, got {active_sources}"
    )
```

Notes:
- Reuses the existing `西安-001.json` write that `test_xi_an_end_to_end` already performs — but this test does NOT write the JSON itself; it just calls `_run_optimize_pipeline("西安-001")`. To avoid a missing-file race with the parallel test, have the test write the JSON itself (idempotent) before solving, mirroring `test_xi_an_end_to_end` step 2. **Important**: add the JSON-write block so the test is self-contained:

```python
    # Write the JSON (idempotent) so the pipeline can find 西安-001.
    out_path = Path("data/composed/西安-001.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        model.model_dump_json(ensure_ascii=False, indent=2), encoding="utf-8")
```

Insert this right before the `_run_optimize_pipeline` call.

- [ ] **Step 2: Run the integration test**

Run: `uv run pytest tests/test_scenario_builder.py::test_xi_an_carbon_reallocates_away_from_all_electric -v -m integration --no-cov`
Expected: **PASS**. The solver returns optimal, electric_boiler < 100%, ≥2 active sources. If it fails with `electric_boiler == total`, the carbon term isn't being applied — debug `_run_optimize_pipeline`'s path from scenario JSON → `config.economic.carbon_price_CNY_per_tCO₂` → `build_cost_objective` before assuming the fix is wrong (the fix is verifiably correct per Task 2; most likely the pipeline reloads the JSON from disk, so the on-disk `西安-001.json` must carry the non-zero value — the write in the test guarantees this).

- [ ] **Step 3: Commit**

```bash
git add tests/test_scenario_builder.py
git commit -m "test(scenario_builder): Xi'an end-to-end carbon re-allocation away from 100% electric_boiler"
```

---

## Task 5: Final verification + lint + typecheck

**Files:** (none — verification only)

- [ ] **Step 1: Lint (line-length 100, ruff)**

Run: `uv run ruff check thermanexus/forge/scenario_builder.py tests/test_scenario_builder.py`
Expected: clean. Common trip-ups from this plan: the YAML-path f-string in Task 2 may exceed 100 cols — if so, break it across lines. Verify before declaring done.

- [ ] **Step 2: Type check**

Run: `uv run mypy --strict thermanexus/forge/scenario_builder.py`
Expected: no errors. The `carbon_price_CNY_per_tCO₂: float` field has no default (required) — consistent with `discount_rate` etc., so `ScenarioDefaults(**raw)`-style construction still type-checks. The `except KeyError as exc` narrowing is fine under strict mode.

- [ ] **Step 3: Full scenario_builder test suite**

Run: `uv run pytest tests/test_scenario_builder.py -v --no-cov`
Expected: all tests pass (unit assert 80.0 + flipped guard + 西安 integration).

- [ ] **Step 4: Commit only if lint/typecheck forced changes**

If Steps 1-2 required edits, commit them (e.g. `git commit -m "style(scenario_builder): fix ruff line-length / mypy strict"`). Otherwise no commit needed.

---

## Self-Review (run after writing all tasks)

- [ ] **Spec coverage:** walk spec §5 — D1 (YAML + non-zero default) → Task 1; field + loader → Task 2; test flip → Task 3; success criterion (re-allocation) → Task 4; "no change to objectives/contracts/techno_economic/emission_factor" preserved throughout. §5.4 "不影响" list respected: objectives.py, techno_economic.json, source emission_factor all untouched.
- [ ] **Cross-blocker correctness:** this is Block 1 of the 3-block sequence (spec §7). It unblocks Block 2 (optimization architecture confirm) and Block 3 (Phase 2 MultiZone). No code outside Block 1's scope (OPTICS / pipes / MultiZoneBuilder) is touched — confirmed, those stay Phase 2.
- [ ] **Placeholder scan:** all code blocks show real code or clearly-labeled pseudocode; no "TBD". The test in Task 4 has a self-contained JSON-write so it's not redundant on `test_xi_an_end_to_end`.
- [ ] **Type consistency:** `ScenarioDefaults.carbon_price_CNY_per_tCO₂` declared once (Task 2) and read in exactly one place (`_map_economic`); `_load_scenario_defaults` structure stable; `carbon_price_CNY_per_tCO₂` spelling matches the `contracts/scenario.py` field (subscript ₂) everywhere.
- [ ] **No fake carbon rate:** verified — we never write a source `emission_factor`; we only flip `carbon_price`. The activating formulas (`objectives.py:123-137`) use the *existing per-source* `ef` (zero for electric_boiler today) and the *grid* term (`grid_ef=0.5817`). This is the spec-compliant lever.
- [ ] **Regression surface:** grep the codebase for other readers of `carbon_price_CNY_per_tCO₂` to confirm none assert `== 0.0` in a way that breaks. Known readers — `objectives.py` (now activates, intended), `test_objectives.py` `test_cost_objective_with_carbon_price` (sets its own value, unaffected), `test_investment.py` fixture (sets its own value, unaffected). The only `== 0.0` *builder* assertions were the two flipped in Task 3.
