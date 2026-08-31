# Plan: 提升 composer / forge / thermasim / orchestration 测试覆盖率

**Goal:** 提升四模块实测覆盖率，消除 0% 覆盖的源码文件，补齐覆盖率门槛配置缺陷，清理空壳测试目录。
**Base SHA:** 4c6f4e8d6f2767a997e7ee8ecc06d6d99d11c945

实测基线: composer 70% / forge 87% / thermasim 91% / orchestration 66%。
其中 orchestration 核心层（core + backends）≈80%+，被 experiments 脚本（20–64%）拉低。

---

## Task 1: 覆盖率门槛配置 + 清理空壳测试目录

**目标:** composer 测试已存在但未计入 80% 门槛；两个遗留目录只剩 `__pycache__`。

**改动:**
- `pyproject.toml` `[tool.pytest.ini_options].addopts`: 在 `--cov=orchestration` 后追加 `--cov=composer`，让 composer 计入覆盖率门槛。
- 删除 `tests/test_orchestration/` 与 `tests/test_api/` 两个空壳目录（仅含 stale `__pycache__`，无 .py 源文件；orchestration 的真实测试在 `orchestration/tests/`，已在 `testpaths` 中）。
- 在 `conftest.py` 或适当位置无需改动——确认 `orchestration/tests` 与 `tests` 两个 rootdir 都保留在 `testpaths`。

**验证:** `uv run pytest tests/composer --cov=composer --cov-report=term-missing -q` 显示 composer 计入；`ls tests/test_orchestration tests/test_api` 报错 "No such file"。

**文件:** `pyproject.toml`, 删除两个目录。

---

## Task 2: forge/derived_writer.py 测试（0% → ~90%）

**目标:** 覆盖 `write_derived`（ScenarioModel + 容量解 → 四份 JSON）与 `_json_default`。

**背景:** `thermanexus/forge/derived_writer.py` 是纯 I/O：调 `contracts.scenario.scenario_to_derived` 生成 DerivedDesign，再序列化四份 JSON 到 `out_dir`。依赖 `ScenarioModel` / `TechnoEconomicConfig`。

**测试要点（TDD）:**
- 构造最小 `ScenarioModel`（用现有 fixtures 或内联构造，参考 `tests/test_scenario_builder.py` 的工厂），调用 `write_derived(scenario, capacities, tmp_path)`，断言返回目录、四个文件存在、JSON 可解析且 `sources.json` 为 list。
- 覆盖 `_json_default` 的 `model_dump` 分支与 `TypeError` 分支（传入无 `model_dump` 的对象）。
- 覆盖 `out_dir` 已存在时 `mkdir(exist_ok=True)` 不报错。

**文件:** `tests/forge/test_derived_writer.py`（新建）。

**约束:** 不引入新依赖；复用已有 fixtures（`tests/fixtures/`）。

---

## Task 3: thermasim/data/derived.py 测试（0% → ~90%）

**目标:** 覆盖 `load_derived` 的四种存在/缺失组合。

**背景:** `thermasim/data/derived.py` 读 `derived/{scenario_id}/` 下四份 JSON，缺失文件用空列表/默认 `NetworkDesign` 兜底。纯 I/O + Pydantic 解析。

**测试要点:**
- 在 `tmp_path` 构造完整 derived 目录（sources/pipes/storage/network 各一份合法 JSON），调用 `load_derived`，断言 `DerivedDesign` 各字段解析正确。
- 缺失 `sources.json` → `sources == []`；全部缺失 → 全空列表 + 默认 `NetworkDesign`。
- `derived_root` 参数指向 `tmp_path`。

**文件:** `tests/test_thermasim/test_derived.py`（新建）。

---

## Task 4: thermasim/data/sim_spec_assembler.py 测试（0% → ~80%）

**目标:** 覆盖 `default_design`、`_total_design_load_mw`、`assemble_sim_spec` 三条路径。

**背景:** `default_design(buildings)` 是纯函数（`emitter_UA * (75 - setpoint)` 估算 + 1.2 裕度 + 下限 1 MW）。`assemble_sim_spec` 调 `load_composed(city)` 读 gpkg——集成重，用 monkeypatch 替换 `load_composed` 返回合成 `BuildingSpec` 列表，避免读真实 gpkg。

**测试要点:**
- `_total_design_load_mw`: 空列表 → 0；含 `is_heated=False` 建筑 → 跳过。
- `default_design`: 给定一个已知 `BuildingSpec`，断言返回单源 `gas_boiler`、`capacity_MW >= 1.0`、节点 "0"、效率 0.9；全 `is_heated=False` → 容量 == 1.0（下限）。
- `assemble_sim_spec`: monkeypatch `load_composed` 返回合成 buildings，scenario_id 为 None → 走 `default_design`；scenario_id 指向存在的 derived 目录 → 走 `load_derived`。

**文件:** `tests/test_thermasim/test_sim_spec_assembler.py`（新建，或并入 test_derived 同文件——若合并需在报告中说明）。

**约束:** 不读真实 gpkg；`BuildingSpec` 构造参考 `contracts/sim_spec.py`。

---

## Task 5: orchestration/api/routes/diagnostics.py 纯函数测试（41% → 补 `_extract_source_output`）

**目标:** 覆盖 `_extract_source_output(model)` 纯函数（从 pyomo ConcreteModel 提取 `source_id → 出力`）。

**背景:** `diagnostics.py:28` 的 `_extract_source_output` 是纯函数，但 `run_diagnostics` 端点要跑完整 LP 解（慢、需场景数据）。先补纯函数，端点集成测试留待后续。

**测试要点:**
- 构建最小 pyomo `ConcreteModel`，加 `model.I = Set(...)`、`model.x_source[source, t] = Var(...)`，赋值 `.value`，调 `_extract_source_output(model)`，断言返回 dict 与期望值。
- 空 model（无 `x_source`）→ 返回 `{}` 或合理兜底（按实现断言）。

**文件:** `tests/test_diagnostics_api.py`（已有）追加，或 `orchestration/tests/test_diagnostics.py`（已有）。放入 `orchestration/tests/` 以便计入 orchestration 包覆盖率。

**约束:** 不引入新依赖；pyomo 已是依赖。端点集成测试不在此任务范围（避免 120s LP 解）。

---

## 不在本计划范围（明确排除）

- `orchestration/experiments/*`（离线脚本，覆盖率性价比低，不阻塞门槛）。
- `orchestration/core/planning.py` 的 `run_operation_pipeline`（需完整 LP 解 + 场景数据，单测成本高，留后续）。
- `orchestration/api/routes/validate.py` 大段未覆盖（`validate_scenario_sync` 端点跑全投资+运行 LP，集成测试，留后续）。
- `composer/pipeline.py`（63%，集成重，留后续）。
- `cli.py` / `__main__.py` / `tile.py` / `weather_mapper.py` / `gba_reader.py` / `osm_reader.py`（需外部 CLI/数据，留后续）。

---

## 执行顺序

Task 1（配置）→ Task 2 / Task 3 / Task 4（三个新建测试文件，彼此独立）→ Task 5（补 orchestration 纯函数）。

Task 2/3/4 实现子任务可串行（单 implementer 顺序执行亦可）；每任务仍走 implementer → spec reviewer → code quality reviewer 三阶段评审。
