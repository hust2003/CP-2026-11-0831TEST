# 管径定径全季峰值流量兜底 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 投资 LP 管径定径注入全季峰值流量下限（峰值日辅助 LP + w_p 下限重解），I-1 两阶段前提按构造成立——54-zone K5 op 全季从 infeasible 转 optimal。

**Architecture:** ① 典型日投资 LP（现状）→ ② 峰值日 24h 辅助 LP（容量固定、剔除 vel_cap 与储能，保守提取逐管峰值流量）→ ③ 重解投资 LP（新约束工厂 `peak_flow_floor`：`w_p[p] ≥ peak_flow_param[p]`）→ ④ P_old 校验报告。统一入口 `solve_investment(config, model_input, peak_day_model_input=None)` 在 thermanexus/optimization/investment.py；`run_scenario_pipeline` 的 PipelineResult 附带峰值日 ModelInput；全部投资数字调用点迁移。

**Tech Stack:** Python 3.14, Pyomo + HiGHS, contracts/ModelInput, thermanexus.optimization（investment/solver/constraints/_pipe_flow）、orchestration.core.planning、pytest。

**Spec:** `docs/superpowers/specs/2026-08-11-pipe-peak-flow-floor-design.md`（worktree pipe-peak-flow，commit a1fd17a）

---

### Task 1: `peak_flow_floor` 约束工厂（w_p 下限）

**Files:**
- Create: `thermanexus/optimization/constraints/_peak_flow_floor.py`
- Modify: `thermanexus/optimization/constraints/__init__.py`（注册进 INVESTMENT_CONSTRAINTS）
- Test: `tests/test_constraints/test_peak_flow_floor.py`

- [ ] **Step 1: 写失败测试**

`tests/test_constraints/test_peak_flow_floor.py`（新文件；参照 tests/test_constraints/test_wind_availability.py 的风格——先读它）：

```python
"""peak_flow_floor 工厂测试——w_p 全季峰值流量下限（I-1 治本，spec 2026-08-11）。"""

import pytest


class TestPeakFlowFloor:
    """w_p[p] ≥ peak_flow_param[p]；无参数注入 → no-op（向后兼容）。"""

    def _build(self, with_param):
        import numpy as np
        import pyomo.environ as pyo
        from contracts import ModelInput
        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import INVESTMENT_CONSTRAINTS
        # 复用 tests/test_investment.py 或 test_mpc.py 的 minimal config fixture 模式：
        # 1 zone + 1 管段 P=[0]（_pipe_defs 需要——查 _base_model 如何从
        # model_input/network 构建 P 与 _pipe_defs：network pipes 非空即可）
        ...

    def test_floor_binds(self):
        model = self._build(with_param=True)
        # peak_flow_param[0] = 500 时 w_p[0] 下限 500
        ...

    def test_no_param_noop(self):
        model = self._build(with_param=False)
        assert not hasattr(model, "peak_flow_param")
```

（fixture 细节：先读 `tests/test_investment.py` 的最小 Config/ModelInput 构造（含 network pipes 的样例）与 `_base_model.py` 中 P/`_pipe_defs` 的构建条件——P 非空才能测 w_p。w_p 变量在 _pipe_flow 工厂创建——确认 `peak_flow_floor` 工厂依赖 `pipe_flow` 先注册（INVESTMENT_CONSTRAINTS 顺序），或工厂内 `hasattr(model,"w_p")` 守卫。）

- [ ] **Step 2: 运行确认失败**
Run: `uv run pytest tests/test_constraints/test_peak_flow_floor.py -v`
Expected: FAIL（ImportError: no module 'peak_flow_floor'）

- [ ] **Step 3: 实现**

`thermanexus/optimization/constraints/_peak_flow_floor.py`：

```python
"""峰值日全季流量下限（I-1 治本，spec 2026-08-11）——w_p 定径下限注入。

``solve_investment`` 第 ③ 步把全季峰值日流量（峰值日辅助 LP 提取的逐管
q⁺+q⁻ 峰值）注入 ``peak_flow_param[p]``，本工厂追加：:

    w_p[p] >= peak_flow_param[p]      ∀p

与 ``_pipe_flow`` 的 ``w_p ≥ q⁺+q⁻`` 同式并存（max 语义）；无参数注入
（旧调用方/测试）零影响。组件名避开 ``_pipe_flow.py:141`` 已占用的
``pipe_peak_flow``。
"""

from __future__ import annotations

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("peak_flow_floor")
def add_peak_flow_floor(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """w_p[p] ≥ peak_flow_param[p]；无 param 或无 w_p → no-op。"""
    if not hasattr(model, "w_p"):
        return  # P 空 / pipe_flow 未激活（单 zone 退化）
    if not hasattr(model, "peak_flow_param"):
        return  # 未注入（向后兼容）
    if len(model.P) == 0:
        return

    def _floor_rule(m: pyo.ConcreteModel, p: int) -> object:
        return m.w_p[p] >= m.peak_flow_param[p]

    model.peak_flow_floor_constr = pyo.Constraint(
        model.P, rule=_floor_rule
    )
```

`thermanexus/optimization/constraints/__init__.py`：把 `"peak_flow_floor"` 追加进 `INVESTMENT_CONSTRAINTS` 列表（先读该文件确认列表定义位置与 `_registry` 导入方式；工厂模块经 `_registry` 的包导入机制自动注册——确认 `__init__.py` 是否显式 import 各工厂模块，按现状模式补 `from thermanexus.optimization.constraints import _peak_flow_floor  # noqa: F401` 或依赖注册器）。

- [ ] **Step 4: 运行确认通过**
Run: `uv run pytest tests/test_constraints/test_peak_flow_floor.py -v`
Expected: PASS

- [ ] **Step 5: 回归 + 提交**
Run: `uv run ruff check thermanexus/optimization/constraints/ tests/test_constraints/test_peak_flow_floor.py`、`uv run mypy --strict thermanexus/optimization/constraints/_peak_flow_floor.py`、`uv run pytest tests/test_investment.py tests/test_operation.py -q` → 全过
```bash
git add thermanexus/optimization/constraints/_peak_flow_floor.py thermanexus/optimization/constraints/__init__.py tests/test_constraints/test_peak_flow_floor.py
git commit -m "feat(constraints): peak_flow_floor 工厂——w_p 全季峰值流量下限（I-1 治本）"
```

---

### Task 2: PipelineResult 附带峰值日 ModelInput

**Files:**
- Modify: `thermanexus/data/pipeline.py`（PipelineResult + 峰值日装配）
- Test: `tests/test_pipeline.py`

- [ ] **Step 1: 写失败测试**

`tests/test_pipeline.py` 追加（读现有文件找合适位置与 fixture 模式）：

```python
class TestPeakDayModelInput:
    """PipelineResult.peak_day_model_input——全季 max 总需求日 24h 切片。"""

    def test_peak_day_slice(self):
        # 用现有 test_pipeline 的 fixture（真实 xian-001 场景）跑
        # run_scenario_pipeline('xian-001', n_typical_days=5)：
        result = ...
        pdi = result.peak_day_model_input
        assert pdi is not None
        assert pdi.n_timesteps == 24
        # 峰值日 = 全季 max 总需求日：切片内峰值 == 全季逐区峰值之和
        full_daily = ...  # 从 result.demand_dict 算逐日总需求
        peak_day = int(full_daily.argmax())
        assert (pdi.demand.sum(axis=1).max()) == pytest.approx(
            full_daily[peak_day] / 1000.0
        )

    def test_heating_only_scenario(self):
        # xian-001（cooling_demand=false）同样有 peak_day_model_input
        ...
```

- [ ] **Step 2: 运行确认失败**
Run: `uv run pytest tests/test_pipeline.py -k TestPeakDayModelInput -v`
Expected: FAIL（AttributeError: no attribute 'peak_day_model_input'）

- [ ] **Step 3: 实现**

`pipeline.py`：
1. `PipelineResult` 增加字段 `peak_day_model_input: ModelInput | None = None`（docstring 补一句）。
2. `run_scenario_pipeline` 内（peak_demand_mw 计算段之后、return 之前）加：

```python
    # 峰值日 24h ModelInput（I-1 治本，spec 2026-08-11）：全季 max 总需求
    # 所在日切片——管径定径全季峰值流量下限的数据源（solve_investment ②）。
    peak_day_model_input: ModelInput | None = None
    if n_timesteps >= 24 and demand_dict:
        _full_n = len(weather.T_out)
        _daily_total = np.array(
            [
                sum(
                    demand_dict.get((t, z.id), 0.0)
                    for z in config.spatial.zones
                )
                for t in range(_full_n)
            ]
        )
        _peak_day = int(_daily_total.argmax()) // 24
        _peak_day_mi = assemble_model_input(config, weather, demand_dict, None)
        peak_day_model_input = _peak_day_mi.slice_time(
            _peak_day * 24, _peak_day * 24 + 24
        )
```

（`assemble_model_input` 已在函数内 import；`ModelInput` 类型需 import——确认现有 import；`weather` 变量在 cooling 分支是供热季切片——峰值日从 demand_dict 全量索引计算，与 weather 无关——核对 `_full_n = len(weather.T_out)` 与 demand_dict 键的 t 上限一致：demand_dict 由 weather 生成，键范围相同。）

3. return 处把 `peak_day_model_input` 放入 PipelineResult。

- [ ] **Step 4: 运行确认通过**
Run: `uv run pytest tests/test_pipeline.py -k TestPeakDayModelInput -v`
Expected: PASS

- [ ] **Step 5: 回归 + 提交**
Run: `uv run ruff check thermanexus/data/pipeline.py tests/test_pipeline.py`、`uv run mypy --strict thermanexus/data/pipeline.py`、`uv run pytest tests/test_pipeline.py tests/test_mpc.py -q` → 全过（已知 HiGHS 负载 flake 除外）
```bash
git add thermanexus/data/pipeline.py tests/test_pipeline.py
git commit -m "feat(data): PipelineResult 附带峰值日 24h ModelInput（I-1 治本数据源）"
```

---

### Task 3: `solve_investment` 统一入口（三步求解 + P_old 报告）

**Files:**
- Modify: `thermanexus/optimization/investment.py`（新函数）、`thermanexus/optimization/solver.py`（SolveResult 字段）
- Test: `tests/test_investment.py`（或新 `tests/test_solve_investment.py`）

- [ ] **Step 1: 写失败测试**

新文件 `tests/test_solve_investment.py`：

```python
"""solve_investment 统一入口——峰值日辅助 LP + w_p 下限重解（spec 2026-08-11）。"""


class TestSolveInvestment:
    """①典型日 → ②辅助 LP 提流 → ③重解；None → 现状行为。"""

    def test_none_backward_compat(self):
        # run_scenario_pipeline('xian-001', n_typical_days=5) → solve_investment(
        #   config, mi, peak_day_model_input=None) → 与现 solve(inv_model) 结果
        # 一致（objective 位级一致或 ≤1e-3 相对差）——对照基线：
        # build_investment_model + solve 的直接路径
        ...

    def test_floor_raises_objective(self):
        # 带 peak_day_model_input：w_p 下限使管径 ≥ 无下限解
        # → 投资 objective（含管 CAPEX）≥ 无下限 objective（相对差 ≥ 1e-4 或
        # 管径集合变化——以 w_p 实际被绑定为判据，读模型 w_p 值对比）
        ...

    def test_peak_flow_report(self):
        # SolveResult.pipe_peak_flow_report 非 None：含逐管 w_p^peak 与
        # P_old 超限标记（xian-001 预期无超限）
        ...
```

- [ ] **Step 2: 运行确认失败**
Run: `uv run pytest tests/test_solve_investment.py -v`
Expected: FAIL（ImportError: solve_investment）

- [ ] **Step 3: 实现**

`solver.py` 的 `SolveResult` dataclass 追加字段（默认 None 向后兼容）：

```python
    pipe_peak_flow_report: dict[str, Any] | None = None
    # 峰值日全季流量下限报告（spec 2026-08-11）：{"w_p_peak_mw": {p: float},
    # "p_old_exceeded": {p: {"flow_mw": f, "capacity_mw": c}}, ...}——None 未启用
```

`investment.py` 新函数（放在 build_investment_model 之后）：

```python
def solve_investment(
    config: Config,
    model_input: ModelInput,
    peak_day_model_input: ModelInput | None = None,
    solver_timeout_s: int = 7200,
    threads: int | None = None,
) -> SolveResult:
    """投资 LP 统一入口——峰值日全季流量下限（spec 2026-08-11）。

    ① 典型日投资 LP（现状）→ capacities + w_p^td
    ② 峰值日辅助 LP（peak_day_model_input 非 None 时）：op 语义剔除
       pipe_flow/storage_dynamics（保守：源直接满足峰值日，vel_cap 不约束
       提取——vel_cap 正是被定径对象），容量 fix 自 ① → 逐管 q⁺+q⁻ 峰值
    ③ 重解投资 LP：注入 peak_flow_param = ② 的逐管峰值 → 新定径
       （投资侧 vel_cap 与管径无关——P_new 恒 DN1600——一次 solve 收敛）
    ④ P_old 校验：w_p^peak 对照既有管固定容量 → pipe_peak_flow_report

    peak_day_model_input=None → 仅 ①（行为与现状逐位一致）。
    """
    from dataclasses import replace as _replace

    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import (
        INVESTMENT_CONSTRAINTS, OPERATION_CONSTRAINTS,
    )
    from thermanexus.optimization.operation import fix_capacities
    from thermanexus.optimization.solver import (
        SolveResult, extract_dispatch, solve,
    )

    inv_model = build_investment_model(config, model_input)
    result = solve(inv_model, "cost", solver_timeout_s=solver_timeout_s,
                   threads=threads)
    if result.status not in ("ok", "optimal"):
        return result  # 无解不执行 ②③——诊断留给调用方

    if peak_day_model_input is None:
        return result

    # ② 峰值日辅助 LP（op 语义剔除 pipe_flow + storage_dynamics）
    peak_mi = _replace(
        peak_day_model_input, storage_ids=[], cluster_weights=None
    )
    aux_constraints = [
        c for c in OPERATION_CONSTRAINTS
        if c not in ("pipe_flow", "storage_dynamics")
    ]
    aux = _build_base_model(config, peak_mi, aux_constraints)
    caps = {
        src: {z: v for z, v in zones.items()}
        for src, zones in _extract_capacity_dict(model_input, result).items()
    }
    fix_capacities(aux, caps)
    aux_result = solve(aux, "cost", solver_timeout_s=solver_timeout_s,
                       solver_method="simplex", threads=threads)
    if aux_result.status not in ("ok", "optimal"):
        raise RuntimeError(
            f"峰值日辅助 LP 非 optimal: {aux_result.status}——"
            f"峰值日流量下限不可提取"
        )
    import pyomo.environ as pyo  # noqa: F401

    w_p_peak: dict[int, float] = {}
    for p in aux.P:
        w_p_peak[int(p)] = float(
            max(
                pyo.value(aux.q_plus[t, p]) + pyo.value(aux.q_minus[t, p])
                for t in aux.T
            )
        )

    # ③ 重解：注入下限
    inv_model2 = build_investment_model(config, model_input)
    inv_model2.peak_flow_param = pyo.Param(
        inv_model2.P, initialize={p: w_p_peak[p] for p in inv_model2.P}
    )
    # 激活契约（评审修正）：peak_flow_floor 工厂在 build 期 dispatch 时无参
    # 必然 no-op——attach 参数后必须 re-dispatch 恰好一次，否则下限静默失效
    from thermanexus.optimization.constraints._registry import (
        CONSTRAINT_REGISTRY,
    )

    CONSTRAINT_REGISTRY["peak_flow_floor"](
        inv_model2, config, model_input
    )
    assert hasattr(inv_model2, "peak_flow_floor_constr"), (
        "peak_flow_floor re-dispatch 后必须生成约束——激活契约被破坏"
    )
    result2 = solve(inv_model2, "cost", solver_timeout_s=solver_timeout_s,
                    threads=threads)

    # ④ P_old 校验报告
    report: dict[str, Any] = {"w_p_peak_mw": w_p_peak, "p_old_exceeded": {}}
    for p in inv_model2.P:
        if getattr(inv_model2._pipe_defs[p], "is_existing", False):
            cap = ...  # 既有管固定 vel_cap（_pipe_flow 同口径计算）
            if w_p_peak.get(int(p), 0.0) > cap:
                report["p_old_exceeded"][int(p)] = {
                    "flow_mw": w_p_peak[int(p)], "capacity_mw": cap,
                }
    result2.pipe_peak_flow_report = report
    return result2
```

注：
- **溴化锂门控义务（Task 2 质量审查交接，必须落实）**：Task 2 装配的
  `peak_day_model_input.cooling_mask` 为 None（assemble_model_input 不自动
  从 weather 取）→ `_cooling_gate.py` 在 mask 注入前不激活 → 辅助 LP 中
  absorption_chiller 可在供热峰值日出力 → 流量被置换 → **w_p^peak 非保守
  （欠定径）**——与 spec §2.1b 对储能防护的失败模式同类。峰值日必然在
  供热季域（weather 域内）→ 注入 24h 全 False `cooling_mask`（或等价门控）
  即可。须在辅助 LP 构造处（`_replace` 后）落实 + 测试覆盖（cooling 场景
  断言溴化锂不出力）。
- `_extract_capacity_dict` 是**内部辅助**——从 result 的 capacities 提取
  {source: {zone: MW}}：可直接用 `extract_dispatch(inv_model).capacities`
  （{zone: {src: MW}}）转置；或复用 planning._extract_investment_outputs 的
  逻辑（orchestration 侧，thermanexus 不 import orchestration——在 investment.py
  内部用 extract_dispatch 转置实现，写明）。
- ④ 的既有管 vel_cap 计算口径与 `_pipe_flow.py:164-190` 的 P_old 分支一致
  （场景管径 × v_max_dual_index × delta_t）——提取为小辅助函数或在
  `_pipe_flow` 复用（读代码后选：不重复实现口径）。
- `solve_investment` 的 `threads`/`solver_method` 传参口径与现有调用一致
  （b2 用 solver_timeout_s=7200；run_xian54_full_season 用 threads=16）。

- [ ] **Step 4: 运行确认通过**
Run: `uv run pytest tests/test_solve_investment.py -v`
Expected: PASS

- [ ] **Step 5: 回归 + 提交**
Run: `uv run ruff check thermanexus/optimization/investment.py thermanexus/optimization/solver.py tests/test_solve_investment.py`、`uv run mypy --strict thermanexus/optimization/investment.py thermanexus/optimization/solver.py`、`uv run pytest tests/test_investment.py tests/test_operation.py tests/test_solve_investment.py -q` → 全过
```bash
git add thermanexus/optimization/investment.py thermanexus/optimization/solver.py tests/test_solve_investment.py
git commit -m "feat(investment): solve_investment 统一入口——峰值日辅助 LP + w_p 下限重解 + P_old 报告"
```

---

### Task 4: 调用点迁移（planning + scripts）

**Files:**
- Modify: `orchestration/core/planning.py`（run_full_optimize_pipeline 及其投资求解段）、`scripts/b2_legacy_baseline_verify.py`、`scripts/run_xian54_full_season.py`、`scripts/mix_batch.py`、`scripts/s9_gate_check.py`

- [ ] **Step 1: planning 迁移**
读 `planning.py` 的投资 LP 求解段（run_full_optimize_pipeline 内 `build_investment_model` + `solve` 调用点；`_ensure_derived_with_solve` 经 run_full_optimize_pipeline 继承）。改为：

```python
    from thermanexus.optimization.investment import solve_investment
    ...
    inv_result = solve_investment(
        config, model_input,
        peak_day_model_input=pipeline.peak_day_model_input,
        solver_timeout_s=..., threads=...,
    )
```

（`pipeline` 变量名以实际代码为准；保留原 solve 的超时/线程口径。`run_scenario_pipeline` 的返回值需持有 `peak_day_model_input`——确认调用处是否已持有 PipelineResult 或仅取 model_input——按实际结构调整。）

- [ ] **Step 2: scripts 迁移**
b2/run_xian54_full_season/mix_batch/s9_gate_check 各自的投资求解点改为 `solve_investment(..., peak_day_model_input=pipe.peak_day_model_input, ...)`（保持各脚本超时/线程参数）。`pipe` = 各自的 run_scenario_pipeline 返回值。
**保持现状的**：直接调 build_investment_model 的筛选/实验脚本（b3/b6/sweep/compare 等）不改。

- [ ] **Step 3: 验证**
Run: `uv run ruff check orchestration/core/planning.py scripts/b2_legacy_baseline_verify.py scripts/run_xian54_full_season.py scripts/mix_batch.py scripts/s9_gate_check.py`（scripts 的既有历史 ruff 错误除外——新改动行必须干净）、`uv run mypy --strict orchestration/core/planning.py`、`uv run pytest orchestration/tests/test_api_optimize.py orchestration/tests/test_api_validate.py -q` → 全过
运行冒烟：`PYTHONPATH=. uv run python -c "from thermanexus.optimization.investment import solve_investment; print('ok')"`

- [ ] **Step 4: 提交**
```bash
git add orchestration/core/planning.py scripts/b2_legacy_baseline_verify.py scripts/run_xian54_full_season.py scripts/mix_batch.py scripts/s9_gate_check.py
git commit -m "refactor(planning,scripts): 投资求解统一走 solve_investment（峰值流量下限生效）"
```

---

### Task 5: 验收运行（op 全季门槛）

**Files:**
- 无新代码（复用 run_xian54_full_season.py 与既有 op 回归脚本）

- [ ] **Step 1: 数据与场景就绪**（worktree 内）
```bash
ln -s /home/ZWZ/ZWZ/CP-202611/data/composed data/composed 2>/dev/null || true
ln -s /home/ZWZ/ZWZ/CP-202611/data/external/weather data/external/weather 2>/dev/null || true
mkdir -p data/derived logs
cp -r /home/ZWZ/ZWZ/CP-202611/data/derived/xian-54-001 data/derived/ 2>/dev/null || true
cp -r /home/ZWZ/ZWZ/CP-202611/data/derived/xian-001 data/derived/ 2>/dev/null || true
uv sync --all-groups --extra composer
```

- [ ] **Step 2: 主门槛——54-zone K5 op 全季**
sbatch 提交 `scripts/run_xian54_full_season.py`（复制主 checkout 的既有 sbatch 模式：partition=cpu、16 cpus、time 06:00:00、PYTHONPATH=. uv run python scripts/run_xian54_full_season.py，logs/op_fullseason_54_%A.out/.err——run_xian54_full_season.py 在 feat-legacy-54 worktree 里，从主 checkout 复制过来：`cp /home/ZWZ/ZWZ/CP-202611/.claude/worktrees/feat-legacy-54/scripts/run_xian54_full_season.py scripts/` 后按其内容跑）。
Expected: `operation status=optimal`——objective 亿 + 与原 infeasible 对比（修复前 job 3730 infeasible）。若仍 infeasible：读诊断 → 报告 BLOCKED（含 slack/诊断证据），不绕过。

- [ ] **Step 3: 回归——13-zone K12 op 全季**
现有 op 全季回归路径（b2 或 13-zone op 校验脚本——查 scripts/ 的 13-zone op 全季 runner，如 s1 校验/validate 系列；若无专用 runner，用 run_scenario_pipeline + build_operation_model 冒烟）→ status optimal。

- [ ] **Step 4: 数字对比记录**
投资 objective（54-zone 374.78 亿→新；13-zone 481.15 亿→新）、IRR（16.91%→新，b2 重跑）、S9 组合（35/42→新，若需全批则延后——至少 gate 的 base 组合重验）。写入 `data/derived/pipe_peak_flow_verify.json`（对比表：修复前后投资 objective、op 状态、w_p 被绑定的管数）。

- [ ] **Step 5: 提交（如产生脚本修改）**
```bash
git add scripts/run_xian54_full_season.py  # 若从 worktree 复制后需提交
git commit -m "feat(scripts): 54-zone op 全季验收（峰值流量下限后）"
```

---

### Task 6: 文档 + 版本 + 全量回归

**Files:**
- Modify: `docs/deliverables/report.md`、`docs/superpowers/specs/2026-08-11-pipe-peak-flow-floor-design.md`（验收回填）、`pyproject.toml`、`frontend/package.json`（+ package-lock）

- [ ] **Step 1: 数字注记**（Task 5 结果）：投资/op/IRR/S9 新数字 + 演进注记（旧 374.78/16.91%/infeasible 为修复前）；I-1 根治说明（峰值流量下限机制一句话）
- [ ] **Step 2: spec §3 验收回填**（主门槛/回归/性能实测）
- [ ] **Step 3: 版本 bump 0.1.42 → 0.1.43**（pyproject.toml + frontend/package.json + package-lock + uv.lock 同步）
- [ ] **Step 4: 全量回归**：`uv run pytest -q`（~2000；HiGHS 负载 flake 隔离复跑）、`uv run ruff check thermanexus/ thermasim/ contracts/ composer/ orchestration/`、`uv run mypy --strict thermanexus/ thermasim/ contracts/ composer/ orchestration/`
- [ ] **Step 5: 提交**
```bash
git add pyproject.toml frontend/package.json frontend/package-lock.json docs/deliverables/report.md docs/superpowers/specs/2026-08-11-pipe-peak-flow-floor-design.md
git commit -m "docs(report)+chore(version): 峰值流量下限后数字注记（I-1 根治），0.1.43"
```

---

## Self-Review 记录

- **Spec 覆盖**：① 辅助 LP 构型（剔除 vel_cap/储能）→ Task 3；② w_p 下限工厂 → Task 1；③ 峰值日装配 → Task 2；④ P_old 报告 → Task 3；调用点统一 → Task 4；验收 → Task 5；文档/版本 → Task 6。无缺口。
- **占位符**：无 TBD/TODO；Task 3 的 `_extract_capacity_dict`/P_old vel_cap 口径标注"实现时复用既有代码"（_pipe_flow.py:164-190）——为显式实现指引，非占位。
- **类型一致**：`solve_investment(config, model_input, peak_day_model_input=None, solver_timeout_s=7200, threads=None) -> SolveResult` 在各 Task 引用一致；`peak_flow_param`/`peak_flow_floor_constr`/`pipe_peak_flow_report` 命名唯一（避开 `_pipe_flow.py` 的 `pipe_peak_flow`）。
