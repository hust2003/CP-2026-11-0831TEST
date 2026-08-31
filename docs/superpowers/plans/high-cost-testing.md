# Plan: 高成本项测试 + R11 架构违规修复

**Goal:** 覆盖 validate.py 纯辅助函数（零 LP）、planning.py `run_operation_pipeline`（集成测试）、修复 topology_candidate.py R11 违规。
**Base SHA:** d82992b

---

## Task A: 修复 topology_candidate.py R11 架构违规

**目标:** `test_init_exports.py::test_no_optimization_import_in_forge` 预失败——`topology_candidate.py:139` 从 `thermanexus.optimization._default_params` 导入 `get_default_params`，违反 R11（forge/ 禁止导入 optimization/）。

**修复:** 仿 `siting_source.py:33` 的 YAML 加载模式——直接在 `topology_candidate.py` 读 `data/config/default_optimization.yaml` 取 `network.sinuosity_factor`，去掉对 `optimization._default_params` 的导入。

- 在 `topology_candidate.py` 顶部加一个模块级缓存加载器 `_load_network_sinuosity() -> float`：
  - 用 `yaml.safe_load(Path("data/config/default_optimization.yaml").read_text(encoding="utf-8"))` 读 YAML。
  - 取 `raw["network"]["sinuosity_factor"]`，fallback 默认值 `1.3`（与现值一致）。
  - 加 try/except FileNotFoundError + 通用 Exception，fallback 1.3。
- `_compute_pipe_length_m` 的 Euclidean fallback 块（138-143 行）替换为调用 `_load_network_sinuosity()`，删除 `from thermanexus.optimization._default_params import get_default_params`。
- 不引入新依赖（yaml / Path 已在 forge 内使用）。

**验证:** `uv run pytest tests/forge/test_init_exports.py -q --no-cov` 全过；`grep -r "optimization" thermanexus/forge/topology_candidate.py` 无结果。

**文件:** `thermanexus/forge/topology_candidate.py`。

---

## Task B: validate.py 5 个纯辅助函数单元测试

**目标:** 覆盖 `orchestration/api/routes/validate.py` 的纯函数（零 LP、零场景）。这些函数当前全部未覆盖，是文件 41%→~75% 提升的主力。

**背景:** 未覆盖大块 471-743 是 `_run_validation_pipeline`（跑投资+运行 LP，集成测试，本任务不覆盖）。但 63-310 行有 5 个纯函数可零成本覆盖。

**测试文件:** `orchestration/tests/test_validate_helpers.py`（新建）。

**测试要点（TDD）:**

1. `test_summarize_comfort_counts_violations`:
   - 输入 `zone_temps = {"z1": [17.0, 21.0, 25.0]}`（t_min=18, t_max=22），断言 violation_hours == 2（17.0 低越限 + 25.0 高越限），max_overshoot_c == 3.0（25-22），zones["z1"].min_temp == 17.0。
   - 空 temps `{"z1": []}` → total_hours == 0, violation_hours == 0。

2. `test_synthesize_sim_dispatch_noisy_nonnegative`:
   - 构造 `rng = np.random.default_rng(42)`，lp_dispatch = {"s1": 10.0}，调用 `_synthesize_sim_dispatch(lp_dispatch, rng, noise_std=0.05)`，断言结果非负（>= 0）、key 为 "s1"。
   - noise_std=0 → 结果 == 原值（10.0，用 approx）。
   - 负 clip 路径：lp_dispatch = {"s1": 0.001} + 大 noise_std → 结果 >= 0（clip 生效）。

3. `test_synthesize_indoor_temps_saturation`:
   - supply == demand → imbalance 0 → indoor ≈ setpoint（仅噪声，approx setpoint, abs tol 1.0）。
   - supply >> demand → indoor > setpoint（过热方向）。
   - supply << demand → indoor < setpoint。
   - zone_ids 含无数据 zone → 结果只含有数据 zone。

4. `test_build_oversupply_check_none_when_no_hourly`:
   - hourly = [] → 返回 None。
   - hourly 全在带内 → exceeds_threshold == False。
   - hourly 全越上限 → exceeds_threshold == True，oversupply_hours > 0。

5. `test_winter_medoid_window_start`:
   - cluster_result = None → 返回 0。
   - 构造最小 weather（3 天 T_out，day1 最冷）+ cluster_result = ([day_idx, ...], [w,...])，断言返回 == 最冷日 × 24。需构造 WeatherData-like 对象（只需 T_out 数组 + 支持切片）；若 WeatherData 构造太重，用简单 namespace 对象。

**约束:** 不引入新依赖；import 被测函数 `from orchestration.api.routes.validate import _summarize_comfort, _synthesize_sim_dispatch, _synthesize_indoor_temps, _build_oversupply_check, _winter_medoid_window_start`。

---

## Task C: flows `run_operation_pipeline` 集成测试

**目标:** 覆盖 `orchestration/core/flows/operation.py` 的 `run_operation_pipeline`（全季节调度管线，77% 未覆盖的主因之一）。

**背景:** 现有 `orchestration/tests/test_api_operation.py` 在路由层 mock 了 `run_operation_pipeline`（测路由接线）；**没有测试跑真实管线**。本任务补真实调用。

**策略:** 仿 `tests/test_solve_investment_pipeline.py` 模板——构造极小合成场景（2 区、每区 ~1000 m²、单热源），跑真实 `run_operation_pipeline`，断言 status optimal + 结果结构。小场景运行 LP 远快于 120s。

**关键参照:**
- `tests/test_solve_investment_pipeline.py` 的 `_scenario_json(tmp_path)` 构造 2 区链式场景 + `run_scenario_pipeline` 装配 ModelInput。
- `orchestration/tests/test_api.py` 的 `temp_config_dir()` fixture（隔离 THERMANEXUS_CONFIG_DIR + registry）。
- `SAMPLE_SCENARIO` 最小场景结构（test_api.py:13）。
- 真实管线入口：`from orchestration.core.flows.operation import run_operation_pipeline`（或经 `core.planning` shim 兼容）；需 `scenario_path(scenario_id)` 解析到磁盘上的场景 JSON。

**测试文件:** `orchestration/tests/test_planning_operation.py`（新建）。

**测试要点:**

需要一个能跑通的极小场景。两种路径：
(a) **纯单元路径（快、确定性）：** 直接构造 `run_operation_pipeline` 所需的 inputs（config + ModelInput + capacities），绕过 `scenario_path` 读盘——但 `run_operation_pipeline` 内部会调 `scenario_path` 读盘，所以必须 patch `scenario_path` 或写盘。
(b) **集成路径（真实）：** 写极小场景 JSON 到 tmp + patch `scenario_path` 指向它，跑真实管线。

选 (b) 更真实，但场景构造复杂。**折中方案：** 写一个最小可解场景（仿 `_scenario_json`），patch `orchestration.core.planning.scenario_path`，调用 `run_operation_pipeline(scenario_id)`，断言：
- result["status"] in ("ok", "optimal")
- "total_supply_mwh" in result 且 > 0
- "season_hours" > 0
- 不要求具体数值（场景太小可能边界，只测结构 + 可行性）

**标注 `@pytest.mark.slow`**（端到端 LP 解，符合 pyproject.toml slow marker 约定）。

**约束:** 不引入新依赖；复用现有场景构造 helpers。若场景构造过于复杂，允许只覆盖 `run_operation_pipeline` 的早期退出/错误路径（FileNotFoundError → 诊断结构）作为最低保底，真实成功路径留后续。

---

## 执行顺序

Task A（R11 修复，独立）→ Task B（validate 纯函数，独立）→ Task C（planning 集成，独立）。
三任务文件互不重叠，可串行执行（每任务仍走 implementer → spec reviewer → code quality reviewer）。

## 不在范围

- validate.py `_run_validation_pipeline` 大块（471-743）——需全投资+运行 LP，留后续。
- composer/pipeline.py、experiments/*——性价比低，暂缓。
- `--cov` numpy 双加载 ImportError——环境怪癖，非代码缺陷，记录但不修。
