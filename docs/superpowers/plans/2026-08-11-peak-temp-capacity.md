# 投资容量温度分级兜底 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 投资 LP 容量决策注入极端冷日温度可行下限（`peak_temp_capacity` 约束），I-1 根因（温度分级容量缺口）治本——54-zone K5 op 全季从 infeasible 转 optimal。

**Architecture:** ① pipeline 装配 `ModelInput.t_req_peak`（全季最冷日所需供水温度，HeatingCurve 口径）→ ② 新约束工厂 `peak_temp_capacity`（INVESTMENT_CONSTRAINTS）：`Σ_{i: source_t_max[i] ≥ t_req_peak, 非制冷门控} _capacity_var[i,z] ≥ peak_demand_mw[z] × margin`（引用 `_capacity_var`，`add_investment_variables` 重建段对 x_new 生效，排除 `_cooling_gated_sources`）→ ③ op 侧零改动（C6 已正确）。管径兜底（pipe-peak-flow，已完成）与温度兜底正交共存。

**Tech Stack:** Python 3.14, Pyomo + HiGHS, contracts/ModelInput, thermanexus.optimization（constraints/_peak_demand 模式、investment.py add_investment_variables 重建先例、_base_model source_t_max）、thermanexus.data.pipeline、pytest。

**Spec:** `docs/superpowers/specs/2026-08-11-peak-temp-capacity-design.md`（worktree pipe-peak-flow，commit e6bb65c，审查修正已并入）

---

### Task 1: `t_req_peak` 装配（pipeline + ModelInput 契约）

**Files:**
- Modify: `contracts/model_input.py`（新字段 + slice_time 透传）、`thermanexus/data/pipeline.py`（装配）
- Test: `tests/test_model_input.py`（或现有 model_input 测试）、`tests/test_pipeline.py`

- [ ] **Step 1: 写失败测试**
  - `ModelInput.t_req_peak` 字段：默认 None；构造时传入保留。
  - `slice_time` 透传：切片后 `t_req_peak` 不变（非 None）。
  - pipeline 装配：`run_scenario_pipeline('xian-54-001')` 后
    `result.model_input.t_req_peak` ≈ 82.7（对照 HeatingCurve 手算：
    `HeatingCurve.resolve(config.network_params).t_supply(T_out.min())`，
    xian-54-001 T_out.min()=−8.4 → ≈82.7）；无天气数据路径为 None。
- [ ] **Step 2: 运行确认失败** — `uv run pytest tests/test_model_input.py tests/test_pipeline.py -k "t_req_peak" -v` → FAIL
- [ ] **Step 3: 实现**
  - `contracts/model_input.py`：`t_req_peak: float | None = None`（字段位置：
    峰值相关字段附近，如 peak_demand_mw 旁；docstring 补一句"全季最冷日
    所需供水温度 [°C]，温度分级容量约束的数据源（spec 2026-08-11）"）。
    **`slice_time` 的显式 ModelInput(...) 构造器必须透传该字段**（
    contracts/model_input.py:240-288——遗漏则静默丢 None → 约束 no-op）。
  - `thermanexus/data/pipeline.py`：peak_demand_mw 计算段之后（555-592 附近）：
    ```python
    # 全季最冷日所需供水温度 [°C]（spec 2026-08-11 温度分级兜底）：
    # HeatingCurve 口径与 _base_model 的 C6 feasible 同源——投资 LP 据此
    # 保证极端冷日可行源容量 ≥ 全季峰值 × margin。
    from contracts import HeatingCurve  # 或顶部 import（contracts 为依赖叶）
    t_req_peak: float | None = None
    if n_timesteps >= 24 and weather is not None and len(weather.T_out) > 0:
        _curve = HeatingCurve.resolve(config.network_params)
        t_req_peak = float(_curve.t_supply(float(min(weather.T_out))))
    ```
    assemble_model_input 调用处传 `t_req_peak=t_req_peak`（确认
    assemble_model_input 签名支持 kwargs——若 ModelInput 构造在
    assemble 内部完成，则 assemble_model_input 加参数透传；读代码确认）。
  - **注意**：`assemble_model_input` 在典型日切片（model_input）与
    全季（peak_day_model_input 装配）两处调用——`t_req_peak` 是全季属性，
    两处都应携带（切片路径的 model_input 是投资 LP 输入，必须带）。
- [ ] **Step 4: 运行确认通过** — 同 Step 2 命令 → PASS
- [ ] **Step 5: 回归 + 提交**
  Run: `uv run ruff check contracts/model_input.py thermanexus/data/pipeline.py tests/test_model_input.py tests/test_pipeline.py`、`uv run mypy --strict contracts/model_input.py thermanexus/data/pipeline.py`、`uv run pytest tests/test_pipeline.py tests/test_investment.py -q` → 全过（已知 HiGHS 负载 flake 除外）
  ```bash
  git add contracts/model_input.py thermanexus/data/pipeline.py tests/test_model_input.py tests/test_pipeline.py
  git commit -m "feat(contracts,data): ModelInput.t_req_peak——全季最冷日供水温度（温度分级兜底数据源）"
  ```

---

### Task 2: `peak_temp_capacity` 约束工厂（含 x_new 重建）

**Files:**
- Create: `thermanexus/optimization/constraints/_peak_temp_capacity.py`
- Modify: `thermanexus/optimization/constraints/_registry.py`（INVESTMENT_CONSTRAINTS）、`thermanexus/optimization/constraints/__init__.py`（import）、`thermanexus/optimization/investment.py`（add_investment_variables 重建段）
- Test: `tests/test_constraints/test_peak_temp_capacity.py`

- [ ] **Step 1: 写失败测试**

  `tests/test_constraints/test_peak_temp_capacity.py`（参照 test_peak_flow_floor.py 的 fixture 模式——先读它）：

  ```python
  """peak_temp_capacity 工厂测试——极端冷日可行源容量下限（spec 2026-08-11）。"""

  class TestPeakTempCapacity:
      """Σ_{可行} x_cap ≥ peak_demand_mw × margin；t_req_peak=None → no-op。"""

      def _build(self, t_req_peak):
          # 复用 test_peak_flow_floor 的 1-2 zone + 多源（high/medium/low 级）
          # fixture 模式：源 source_ids 含 coal(high)/biomass(medium)/eboiler(low)；
          # model_input 带 t_req_peak；经 build_investment_model 构建
          ...

      def test_floor_binds_high_temp(self):
          # t_req_peak=82.7 → 仅 high 级计入 → Σ_{high} x_cap ≥ peak×margin 绑定
          ...

      def test_no_req_noop(self):
          model = self._build(None)
          assert not hasattr(model, "peak_temp_capacity_constr")

      def test_gated_sources_excluded(self):
          # absorption_chiller（制冷门控）不计入容量和
          ...

      def test_rebuilt_against_x_new(self):
          # 经 add_investment_variables 重建后约束引用 x_new（非 1e9 惰性）：
          # 构建投资模型后 x_new 存在且约束绑定实际容量
          ...
  ```

  （fixture 细节：先读 `tests/test_constraints/test_peak_flow_floor.py`（本 worktree 已有）
  与 `tests/test_investment.py` 的 minimal fixture；`_base_model.py:307`
  source_t_max 按 `_source_grade` 构建——测试源的 grade 由命名推断
  （coal→high、biomass→medium、electric→low），无需手动配置。）

- [ ] **Step 2: 运行确认失败** — `uv run pytest tests/test_constraints/test_peak_temp_capacity.py -v` → FAIL（ImportError: no module 'peak_temp_capacity'）
- [ ] **Step 3: 实现**

  `thermanexus/optimization/constraints/_peak_temp_capacity.py`：

  ```python
  """极端冷日可行源容量下限（spec 2026-08-11）——I-1 根因治本。

  ``ModelInput.t_req_peak``（全季最冷日所需供水温度）注入时追加：:

      Σ_{i ∈ I: t_max[i] ≥ t_req_peak, i ∉ 制冷门控} x_cap[i,z]
          ≥ peak_demand_mw[z] × margin      ∀z

  与 C1b 总量兜底（peak_demand）互补——保证温度分级（C6 supply_temp）
  下的极端日可行源容量；低温源（biomass/electric 等）在典型日可行但
  极端冷日不可行 → 有效容量缺口（54-zone 实证 27,608 MW）→ op 全季
  infeasible。``t_req_peak=None`` → no-op（向后兼容）。约束引用
  ``_capacity_var``（x_new if present else x_capacity）——投资构建经
  ``add_investment_variables`` 重建对 x_new 生效（peak_demand 同模式）。
  """

  from __future__ import annotations

  import pyomo.environ as pyo

  from contracts import Config, ModelInput
  from thermanexus.optimization.constraints._registry import register


  @register("peak_temp_capacity")
  def add_peak_temp_capacity(
      model: pyo.ConcreteModel,
      config: Config,
      model_input: ModelInput,
  ) -> None:
      """Σ_{可行源} x_cap[z] ≥ peak_demand_mw[z] × margin；无注入 → no-op。"""
      t_peak = model_input.t_req_peak
      if t_peak is None:
          return  # 未注入（向后兼容）
      if not hasattr(model, "peak_demand_mw"):
          return  # C1b 未激活（无峰值参数）
      if not hasattr(model, "source_t_max"):
          return  # 防御（单 zone 退化路径）
      feasible = {
          i: float(pyo.value(model.source_t_max[i])) >= t_peak
          for i in model.I
      }
      gated = getattr(model, "_cooling_gated_sources", set())
      margin = getattr(config, "peak_capacity_margin", 1.05)
      if margin <= 0.0:
          return  # 与 _peak_demand 同语义：margin≤0 视为禁用

      def _cap_var(m: pyo.ConcreteModel, i: object, z: object) -> object:
          if hasattr(m, "x_new"):
              return m.x_new[i, z]
          return m.x_capacity[i, z]

      def _temp_capacity_rule(m: pyo.ConcreteModel, z: str) -> object:
          return (
              sum(
                  _cap_var(m, i, z)
                  for i in m.I
                  if feasible[i] and i not in gated
              )
              >= pyo.value(m.peak_demand_mw[z]) * margin
          )

      model.peak_temp_capacity_constr = pyo.Constraint(
          model.Z, rule=_temp_capacity_rule
      )
  ```

  `thermanexus/optimization/constraints/_registry.py`：`"peak_temp_capacity"`
  追加进 INVESTMENT_CONSTRAINTS（`_registry.py:100-121` 列表，紧跟
  `"peak_flow_floor"`）；`constraints/__init__.py` 补模块 import。

  `thermanexus/optimization/investment.py` `add_investment_variables`：
  mirror `_invest_peak_rule`（303-319）重建段——`peak_temp_capacity` 激活
  时 delete 旧约束 → 对 x_new 重建（含 `_cooling_gated_sources` 排除）。
  读现有重建段（peak_demand 的 delete+rebuild 代码）照抄模式：
  ```python
  if "peak_temp_capacity" in active and hasattr(model, "peak_temp_capacity_constr"):
      model.del_component(model.peak_temp_capacity_constr)
      model.peak_temp_capacity_constr = pyo.Constraint(
          model.Z,
          rule=lambda m, z: (
              sum(m.x_new[i, z] for i in m.I if _feasible[i] and i not in gated)
              >= pyo.value(m.peak_demand_mw[z]) * margin
          ),
      )
  ```
  （`_feasible`/`gated`/`margin` 在 add_investment_variables 作用域内从
  model_input/config 重算——与重建段一致；或提取小辅助函数避免重复。）

- [ ] **Step 4: 运行确认通过** — `uv run pytest tests/test_constraints/test_peak_temp_capacity.py -v` → PASS
- [ ] **Step 5: 回归 + 提交**
  Run: `uv run ruff check thermanexus/optimization/constraints/ thermanexus/optimization/investment.py tests/test_constraints/test_peak_temp_capacity.py`、`uv run mypy --strict thermanexus/optimization/constraints/_peak_temp_capacity.py thermanexus/optimization/investment.py`、`uv run pytest tests/test_investment.py tests/test_operation.py tests/test_constraints/ -q` → 全过（已知 HiGHS 负载 flake 除外）
  ```bash
  git add thermanexus/optimization/constraints/_peak_temp_capacity.py thermanexus/optimization/constraints/_registry.py thermanexus/optimization/constraints/__init__.py thermanexus/optimization/investment.py tests/test_constraints/test_peak_temp_capacity.py
  git commit -m "feat(constraints): peak_temp_capacity 工厂——极端冷日可行源容量下限 + x_new 重建（I-1 根因治本）"
  ```

---

### Task 3: 集成验证——投资解容量结构变化

**Files:**
- Test: `tests/test_solve_investment.py`（或新 `tests/test_peak_temp_capacity_integration.py`）

- [ ] **Step 1: 写失败测试**

  ```python
  class TestPeakTempCapacityIntegration:
      """solve_investment 全链——温度缺口场景下高温源容量 ≥ 峰值×margin。"""

      def test_cold_peak_forces_high_temp_capacity(self):
          # 场景：high 源贵、medium/low 源便宜且容量大；全季含极端冷日
          # （T_out.min() 使 t_req_peak > medium 源 t_max）→ 投资解：
          # Σ_{high 级} x_cap ≥ peak × margin（对比无约束基线：medium/low 主导）
          ...

      def test_warm_scenario_unchanged(self):
          # 温和气候（t_req_peak ≤ medium t_max）→ 与无约束解一致
          # （约束不绑定——向后兼容实证）
          ...
  ```

  （fixture：复用 test_solve_investment.py 的 2-zone chained-pipe 模式；
  温度场景用合成 weather（含 −15°C 极端日）或手调 t_req_peak 注入。）

- [ ] **Step 2: 运行确认失败** — `uv run pytest tests/test_solve_investment.py -k PeakTempCapacityIntegration -v` → FAIL（无约束时 medium/low 主导）
- [ ] **Step 3: 实现** — 无新代码（Task 1/2 完成后约束自动生效）；若失败暴露装配/重建缺陷 → 修 Task 1/2 对应代码（本任务为验证任务，实现 = 修复暴露的 bug）。
- [ ] **Step 4: 运行确认通过** — 同 Step 2 → PASS
- [ ] **Step 5: 回归 + 提交**
  Run: `uv run pytest tests/test_solve_investment.py tests/test_investment.py tests/test_pipeline.py -q --no-cov` → 全过
  ```bash
  git add tests/test_solve_investment.py
  git commit -m "test(investment): 温度分级容量集成验证——极端冷日高温源下限 + 温和场景不变"
  ```

---

### Task 4: 验收运行（54-zone K5 op 全季门槛）

**Files:** 无新代码（复用 scripts/run_xian54_full_season.py）

- [ ] **Step 1: 数据就绪**（worktree 内已就绪：xian-54-001 场景 + weather symlink + snapshot）
- [ ] **Step 2: 主门槛** — sbatch `scripts/sbatch_xian54_peak_flow_verify.sbatch`
  Expected: 投资 optimal（objective 变化——coal/gas 增、biomass/electric 减）+
  **op 全季 status=optimal**（原 job 3739/3740 infeasible）。若仍 infeasible：
  读诊断 JSON → slack 指向 supply_temp 相关 → 按 spec §3.5 处理（54-zone
  derating 结构性 0 → 检查其他温度门控路径）→ 报告 BLOCKED 不绕过。
- [ ] **Step 3: 回归** — 13-zone K12 op 全季（scripts/run_xian13_full_season.py）
  + wuhan 全季（scripts/run_wuhan_full_year_validation.py）→ status optimal。
- [ ] **Step 4: 数字记录** — `data/derived/peak_temp_capacity_verify.json`：
  修复前后投资 objective（374.06 亿→新）、高温源容量（55,701→新）、
  op 状态、solver 时间。
- [ ] **Step 5: 提交（如产生脚本修改）**
  ```bash
  git add scripts/  # 按需
  git commit -m "feat(scripts): 温度分级容量兜底验收运行"
  ```

---

### Task 5: 文档 + 版本 + 全量回归

**Files:**
- Modify: `docs/deliverables/report.md`（数字注记）、`docs/superpowers/specs/2026-08-11-peak-temp-capacity-design.md`（§3 验收回填）、`docs/superpowers/specs/2026-08-11-pipe-peak-flow-floor-design.md`（§3.5 关联注记）、`pyproject.toml`、`frontend/package.json`（+ package-lock）

- [ ] **Step 1: 数字注记**（Task 4 结果）：投资/op/IRR/S9 新数字 + 演进注记
  （旧 374.06/16.91%/infeasible 为修复前）；I-1 根因演进一句话（管径兜底
  → 温度分级兜底双层治本）。
- [ ] **Step 2: spec 验收回填**（两 spec 的 §3：主门槛/回归/性能实测）
- [ ] **Step 3: 版本 bump 0.1.43 → 0.1.44**（pyproject.toml + frontend/package.json
  + package-lock + uv.lock 同步——注：0.1.43 若未发布则直接 0.1.43）
- [ ] **Step 4: 全量回归**：`uv run pytest -q`（~2000；HiGHS 负载 flake 隔离复跑）、
  `uv run ruff check thermanexus/ thermasim/ contracts/ composer/ orchestration/`、
  `uv run mypy --strict thermanexus/ thermasim/ contracts/ composer/ orchestration/`
- [ ] **Step 5: 提交**
  ```bash
  git add pyproject.toml frontend/package.json frontend/package-lock.json docs/deliverables/report.md docs/superpowers/specs/
  git commit -m "docs(report)+chore(version): 温度分级容量兜底后数字注记（I-1 根因治本），0.1.44"
  ```

---

## Self-Review 记录

- **Spec 覆盖**：① t_req_peak 装配 → Task 1；② 约束工厂 + x_new 重建 →
  Task 2；③ 集成验证 → Task 3；④ 验收 → Task 4；⑤ 文档/版本 → Task 5。
  无缺口。
- **审查修正并入**：幻影容量排除（_cooling_gated_sources）→ Task 2；
  x_new 重建（非 1e9 惰性）→ Task 2；注入 t_req_peak 而非掩码（data/
  不复制 _source_grade）→ Task 1/2；slice_time 显式透传 → Task 1；
  空可行集诊断 → Task 2；derating 触发措辞 → Task 5 注记。
- **占位符**：Task 2 重建段的 `_feasible`/`gated`/`margin` 作用域标注
  "从 model_input/config 重算或提取辅助函数"——实现时读现有
  `_invest_peak_rule` 模式选择，非 TBD。
- **类型一致**：`ModelInput.t_req_peak: float | None`；
  `peak_temp_capacity_constr` 命名（避开 `pipe_peak_flow`/`peak_flow_floor`
  等既有组件名）；注册名 `peak_temp_capacity` 全文档一致。
