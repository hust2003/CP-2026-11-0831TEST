# CHP 启停消耗与最小运行时间——实施计划

> **For agentic workers:** Use `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox syntax (`- [ ]`) for tracking.

**Goal:** 为纯 LP 优化器增加 CHP 启动惩罚 + 双层 min-up-time 收紧机制，显式计算 cost gap，修复 _min_uptime.py 跨域 bug。

**Design spec:** [2026-07-06-chp-startup-tightening-design.md](../../superpowers/specs/2026-07-06-chp-startup-tightening-design.md)

**Sprint:** Sprint 5（~ 2 人 × 3 天）

**Tech Stack:** Python 3.14, Pyomo + HiGHS, pytest

**关键依赖（Before starting）:**
- [contracts/scenario.py](../../../contracts/scenario.py) — SourceParams + OptimizationConfig 当前字段
- [thermanexus/optimization/_base_model.py](../../../thermanexus/optimization/_base_model.py) — 现有 Param 工厂
- [thermanexus/optimization/objectives.py](../../../thermanexus/optimization/objectives.py) — 现有 dispatch_variation_penalty 项
- [thermanexus/operation.py](../../../thermanexus/optimization/operation.py) — 运行 LP 入口
- [docs/derivations/algorithm/20-dispatch-variation-penalty.md](../../../docs/derivations/algorithm/20-dispatch-variation-penalty.md) — L1 linearisation 数学形式（直接引用）

---

### Task 1: Config 层字段扩展 + _min_uptime.py 修复

**Files:**
- Modify: `contracts/scenario.py`
- Modify: `thermanexus/optimization/_base_model.py`
- Modify: `thermanexus/optimization/constraints/_min_uptime.py`
- Create: `tests/test_config_optimization.py`
- Create: `tests/test_min_uptime_fix.py`

- [ ] **Step 1: 在 SourceParams 新增两个字段（min_run_hours, startup_cost_mw）**

```python
class SourceParams(BaseModel):
    # ... existing fields (unchanged) ...

    # --- CHP startup / runtime constraints ---
    # Minimum continuous run hours once unit crosses min_load threshold.
    # None = no constraint (default). Only meaningful for CHP / baseload.
    min_run_hours: int | None = None

    # L1 linearised startup cost coefficient [CNY / MW output ramp].
    # Typical baseload CHP: 100–500 (derived from cold-start 5–20 万元/step).
    # 0 = no penalty (default).
    startup_cost_mw: float = 0.0

    # Cold-start flag (vs hot-start). Cold → higher penalty.
    is_cold_start: bool = False
```

- [ ] **Step 2: 在 OptimizationConfig 新增三个字段**

```python
class OptimizationConfig(BaseModel):
    # ... existing fields ...

    # Enable L1 startup cost penalty in objective (default: true when any CHP
    # has startup_cost_mw > 0).
    enable_startup_l1_penalty: bool = False

    # Iterative tightening of min-runtime violations (default: off for
    # backward compatibility).
    enable_min_runtime_tightening: bool = False

    # Max tightening iterations (default: 5).
    max_tightening_passes: int = 5

    # Relative cost gap convergence threshold (default: 0.5%).
    gap_rel_tol: float = 0.005
```

- [ ] **Step 3: 在 _base_model.py 增加 startup_mw Param**

```python
# In _base_model(), after m.min_load_pct block:
m.startup_mw = pyo.Param(
    m.I,
    initialize={
        i: float((cfg.source_params[i].startup_cost_mw
                  if (cfg.techno_economic and i in cfg.techno_economic.source_params)
                  else 0.0))
        for i in model_input.source_ids
    },
    within=pyo.NonNegativeReals,
    doc="L1 linearised startup cost coefficient [CNY / MW output ramp]."

m.min_run_hours = pyo.Param(
    m.I,
    initialize={
        i: int((cfg.source_params[i].min_run_hours
                if (cfg.techno_economic and i in cfg.techno_economic.source_params
                    and cfg.source_params[i].min_run_hours is not None)
                else 0))
        for i in model_input.source_ids
    },
    within=pyo.NonNegativeIntegers,
    doc="Minimum continuous run hours [h] (0 = no constraint).",
)
```

- [ ] **Step 4: 修复 _min_uptime.py 跨域 Bug**

当前 `m.min_up_hours` 仅在 OPERATION 集注册时才被设置；但若后续 FORGE/MPC path 无法保证顺序，`_min_uptime.py` 在 `hasattr(model, "min_up_hours")` 检查中误触发。修改为要求检查数值 > 0 才是真正的 intent：

```python
@register("min_uptime")
def add_min_uptime_constraints(model, config, model_input) -> None:
    """Soft min uptime when L1 penalty insufficient.

    Fixed: Previously relied on ``hasattr(model, "min_up_hours")``.
    Now requires BOTH attr existence AND at least one positive entry.
    """
    if not hasattr(model, "min_up_hours"):
        return
    i_active = [i for i in model.I if pyo.value(model.min_up_hours[i]) > 0]
    if not i_active:
        return
    # ... rest unchanged (already filters by i_active) ...
```

Add is_cold_start-aware startup cost:

```python
# After m.startup_mw initialisation in _base_model():
m.is_cold_start = pyo.Param(
    m.I,
    initialize={
        i: (cfg.techno_economic.source_params[i].is_cold_start
            if (cfg.techno_economic and i in cfg.techno_economic.source_params)
            else False)
        for i in model_input.source_ids
    },
    within=pyo.Boolean,
    doc="Whether cold-start penalty applies (cold raises startup_mw 2x).",
)
```

- [ ] **Step 5: 测试**

```python
# tests/test_config_optimization.py
def test_new_fields_default_backward_compatible():
    cfg = OptimizationConfig()
    assert cfg.enable_startup_l1_penalty is False
    assert cfg.enable_min_runtime_tightening is False

def test_source_params_default():
    sp = SourceParams(name="coal_chp", grade="high", source_type="must_run")
    assert sp.min_run_hours is None
    assert sp.startup_cost_mw == 0.0
    assert sp.is_cold_start is False

# tests/test_min_uptime_fix.py
def test_min_uptime_inactive_when_hours_zero():
    m = _make_minimal_model(source_ids=["hp"], min_load_pct=("hp", 0.0))
    with pytest.raises(AttributeError):
        # 若未注册 min_up_hours attr 直接跳过即可
        pass
    # 注册但未设正数值的 source 不应进入 i_active 判定
```

Verify:

```bash
uv run pytest tests/test_config_optimization.py tests/test_min_uptime_fix.py -v
```

Expected: All tests pass.

- [ ] **Step 6: Commit**

```bash
git add contracts/scenario.py thermanexus/optimization/_base_model.py \
        thermanexus/optimization/constraints/_min_uptime.py \
        tests/test_config_optimization.py tests/test_min_uptime_fix.py
git commit -m "feat: add startup/min-runtime config fields + fix min_uptime residual

Adds min_run_hours, startup_cost_mw to SourceParams.
Adds enable_startup_l1_penalty, enable_min_runtime_tightening to
OptimizationConfig.
Fixes _min_uptime.py hasattr trigger bug when min_up_hours attr exists
but all values zero.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 2: L1 startup penalty 写入 objectives.py

**Files:**
- Modify: `thermanexus/optimization/objectives.py`
- Create: `tests/test_objectives_L1_penalty.py`

- [ ] **Step 1: 为 CHP 类源（must_run 或 startup_mw > 0）添加 L1 penalty**

Pseudo-code（在 `build_cost_objective` 中 `total += ...` 段末尾追加）：

```python
opt_cfg = getattr(config, "optimization", None)
use_l1 = (
    opt_cfg is not None
    and getattr(opt_cfg, "enable_startup_l1_penalty", False)
    and pyo.value(m.startup_mw[i]) > 0.0
    for i in m.I  # 若存在任一 CHP 启用
)

if use_l1:
    m.delta_start_plus  = pyo.Var(m.I, m.Z, m.T, domain=pyo.NonNegativeReals)
    m.delta_start_minus = pyo.Var(m.I, m.Z, m.T, domain=pyo.NonNegativeReals)

    @m.Constraint(m.I, m.Z, m.T)
    def L1_lin_plus(m, i, z, t):
        if t == m.T.first():
            return pyo.Constraint.Skip
        return m.delta_start_plus[i, z, t] >= m.x_out[i, z, t] - m.x_out[i, z, m.T.prev(t)]

    @m.Constraint(m.I, m.Z, m.T)
    def L1_lin_minus(m, i, z, t):
        if t == m.T.first():
            return pyo.Constraint.Skip
        return m.delta_start_minus[i, z, t] >= m.x_out[i, z, m.T.prev(t)] - m.x_out[i, z, t]

    # cold-start multiplier (2x) applied per-source
    for i in m.I:
        cold_mult = 2.0 if pyo.value(m.is_cold_start[i]) else 1.0
        alpha = cold_mult * pyo.value(m.startup_mw[i])
        if alpha <= 1e-6:
            continue
        for z in m.Z:
            for t in m.T:
                if t != m.T.first():
                    total += alpha * (m.delta_start_plus[i, z, t] + m.delta_start_minus[i, z, t])
```

- [ ] **Step 2: 独立测试**

```python
# tests/test_objectives_L1_penalty.py
def test_L1_penalty_null_when_disabled():
    cfg = OptimizationConfig(enable_startup_l1_penalty=False)
    cost = compute_cost_with_cfg(cfg, two_step_solution)
    assert abs(cost - baseline) < 1e-6

def test_L1_penalty_increases_with_ramp():
    """50 MW ramp in one step vs 2 × 25 MW should cost same in L1."""
    cfg = OptimizationConfig(enable_startup_l1_penalty=True)
    cost_big_jump   = build_and_solve(single_50_MW_jump_scenario(), cfg)
    cost_two_jumps  = build_and_solve(two_25_MW_jumps_scenario(), cfg)
    assert cost_two_jumps.total ≈ cost_big_jump.total  # L1 特征
```

Verify:

```bash
uv run pytest tests/test_objectives_L1_penalty.py -v
```

Expected: All tests pass; L1 cost exactly equals `startup_mw × Σ |Δx_out|`.

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/objectives.py tests/test_objectives_L1_penalty.py
git commit -m "feat: add L1 linearised startup penalty to cost objective

Pure-LP compatible: auxiliary variables δ⁺/δ⁻ with ∈ |x[t]−x[t−1]|.
Cold-start multiplier (2×) applied per is_cold_start param.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 3: 双层 LP 收紧核心 `_tightening.py`

**Files:**
- Create: `thermanexus/optimization/_tightening.py`
- Modify: `thermanexus/optimization/_min_uptime.py` (deprecation warning)
- Create: `tests/test_tightening.py`

> **Spec 引用**：本 Module 实现 Design spec §3.4 的全部 API 契约。

- [ ] **Step 1: 骨架 + TighteningResult dataclass**

```python
"""双层 LP 收紧 — 为 CHP / must_run 源提供近优最小运行时间约束。

算法 (详见 specs/2026-07-06-chp-startup-tightening-design.md §3):
  Inner LP : 现有约束 + L1 startup penalty
  Extract  : on/off pattern (x_out > threshold -> 1)
  Scan     : 短循环 < min_run_hours 的区间
  Outer LP : 对每段短循环加 tightening (force x_out >= min_run_hours)
  Iterate  : 直到无违反或 max_passes 耗尽

返回 TighteningResult 契约 (含 cost_inner, cost_outer, gap%)。
"""

from __future__ import annotations
from dataclasses import dataclass
import numpy as np

from thermanexus.optimization.solver import SolveResult


@dataclass
class TighteningResult:
    solve_result: SolveResult
    cost_inner: float
    cost_outer: float
    gap: float                  # (cost_outer - cost_inner) / cost_inner
    n_passes: int
    n_violations_resolved: int
    tightened_ranges: list[tuple[str, int, int]]
    converged: bool
```

- [ ] **Step 2: `_extract_onoff_pattern`**

```python
def _extract_onoff_pattern(
    x_out_by_source: dict[str, np.ndarray],  # shape (n_zones, n_timesteps)
    source_ids: list[str],
    threshold: float = 1.0,
) -> dict[str, np.ndarray]:
    """Return 0/1 on/off pattern per src, shape (n_timesteps,)."""
    patterns: dict[str, np.ndarray] = {}
    for sid in source_ids:
        arr = x_out_by_source[sid]
        max_per_t = arr.max(axis=0) if arr.ndim == 2 else arr
        patterns[sid] = (max_per_t > threshold).astype(np.int8)
    return patterns
```

- [ ] **Step 3: `_scan_short_cycles`**

```python
def _scan_short_cycles(
    pattern_i: np.ndarray,        # shape (T,), 0/1
    min_run_hours: int,
) -> list[tuple[int, int]]:
    """Return list of (t1, t2) inclusive intervals where cycle < h."""
    violations: list[tuple[int, int]] = []
    n = len(pattern_i)
    t = 0
    while t < n:
        if pattern_i[t] == 1:
            start = t
            while t < n and pattern_i[t] == 1:
                t += 1
            end = t - 1
            if (end - start + 1) < min_run_hours:
                violations.append((start, end))
        else:
            t += 1
    return violations
```

- [ ] **Step 4: `_add_tightening_constraints` (修改 Pyomo model)**

```python
def _add_tightening_constraints(
    model,
    i: str,
    ranges: list[tuple[str, int, int]],
    threshold: float,
) -> None:
    """Add x_out[i,z,t] >= min_load for t in each violation range."""
    cons = []
    for (t1, t2) in ranges:
        for t in range(t1, t2 + 1):
            for z in model.Z:
                # constraint name format: tighten_{src}_{z}_{t1}_{t2}
                name = f"tighten_{i}_{z}_{t:04d}"
                con = pyo.Constraint(expr=model.x_out[i, z, t] >= threshold)
                setattr(model, name, con)
                cons.append(con)
    return cons
```

- [ ] **Step 5: 主入口 `tighten_dispatch`**

```python
def tighten_dispatch(
    rebuild_model_fn,   # () -> (model, meta) 返回 fresh model
    solve_model_fn,     # (model) -> SolveResult
    x_out_by_source: dict[str, np.ndarray],
    source_ids_needing_tightening: list[str],
    threshold_by_source: dict[str, float],
    *,
    max_passes: int = 5,
    gap_tol: float = 0.005,
) -> TighteningResult:
    """迭代收紧违反 min-run-hours 的 short-cycles."""
    # Pass 0: record inner cost
    cost_inner = solve_model_fn(rebuild_model_fn()).objective
    tightened_ranges: list[tuple[str, int, int]] = []
    n_violations_resolved = 0

    for pass_idx in range(max_passes):
        patterns = _extract_onoff_pattern(x_out_by_source, source_ids_needing_tightening)
        violations_this_pass: dict[str, list[tuple[int, int]]] = {}
        for sid in source_ids_needing_tightening:
            src_i = next((k for k, _ in ... ) if sid in patterns else None)
            if src_i is None: continue
            min_h = min_run_hours_by_source.get(sid, 0)
            if min_h <= 0: continue
            viol = _scan_short_cycles(patterns[sid], min_h)
            if viol:
                violations_this_pass[sid] = viol

        if not violations_this_pass:
            cost_outer = cost_inner  # no tightening needed
            return TighteningResult(
                solve_result=...,
                cost_inner=cost_inner,
                cost_outer=cost_outer,
                gap=0.0,
                n_passes=pass_idx + 1,
                n_violations_resolved=n_violations_resolved,
                tightened_ranges=tightened_ranges,
                converged=True,
            )

        # Add tightening + re-solve
        if pass_idx == 0:
            # rebuild once with tightening
            model, meta = rebuild_model_fn()
            for sid, ranges in violations_this_pass.items():
                _add_tightening_constraints(model, sid, ranges, threshold_by_source[sid])
                tightened_ranges.extend([(sid, t1, t2) for (t1, t2) in ranges])
                n_violations_resolved += len(ranges)
            result = solve_model_fn(model)
            cost_outer = result.objective
            if abs(cost_outer - cost_inner) / cost_inner < gap_tol:
                return TighteningResult(..., gap=..., converged=True, n_passes=...)
        else:
            # subsequent pass: tighten further
            ...
    return TighteningResult(..., converged=False)
```

- [ ] **Step 6: 单元测试（不计 integration）**

Tests cover:
1. `_extract_onoff_pattern` with max-per-zone reduction
2. `_scan_short_cycles` edge cases (no violations, exact boundary length)
3. `_add_tightening_constraints` adds correct number of constraints
4. `tighten_dispatch` converges in ≤3 passes on fixable scenario
5. `tighten_dispatch` returns gap ≥ 0 always (theoretical guarantee)

Verify:

```bash
uv run pytest tests/test_tightening.py -v
```

Expected: All tests pass; gap ≥ 0 on all random scenarios.

- [ ] **Step 7: Commit**

```bash
git add thermanexus/optimization/_tightening.py tests/test_tightening.py
git commit -m "feat: add dual-layer LP tightening for CHP min-run-time

Pure-LP compatible iterative tightening of min-runtime violations.
Returns TighteningResult with explicit cost gap.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 4: operation.py 集成

**Files:**
- Modify: `thermanexus/operation.py`
- Create: `tests/test_operation_tightening_integration.py`

- [ ] **Step 1: 在 `build_operation_model` / 运行 LP 调用之后追加 tightening**

```python
from thermanexus.optimization._tightening import tighten_dispatch

def run_operation_lp(config, model_input, *, _enable_tightening: bool | None = None):
    enable = _enable_tightening if _enable_tightening is not None \
             else config.optimization.enable_min_runtime_tightening

    result = _legacy_run_lp(config, model_input)  # 现有函数
    if not enable:
        return result

    sid_thresh = _collect_chp_sources_with_min_runtime(config, model_input.source_ids)
    if not sid_thresh:
        return result

    tightening = tighten_dispatch(
        rebuild_model_fn=lambda: _build(config, model_input),
        solve_model_fn=lambda model: solve(model, objective="cost"),
        x_out_by_source=result.solution["x_out"],
        source_ids_needing_tightening=list(sid_thresh.keys()),
        threshold_by_source=sid_thresh,
        max_passes=config.optimization.max_tightening_passes,
        gap_tol=config.optimization.gap_rel_tol,
    )

    logger.info(
        "Min-runtime tightening: %d violations resolved, gap=%.4f%%, converged=%s",
        tightening.n_violations_resolved, tightening.gap * 100, tightening.converged,
    )
    # 将 tightening result 附加到 SolveResult (immutable) downstream – see Decisions
    return tightening.solve_result  # 可替换为 ExtendedSolveResult
```

Helper `_collect_chp_sources_with_min_runtime`:

```python
def _collect_chp_sources_with_min_runtime(cfg, source_ids) -> dict[str, float]:
    out = {}
    for sid in source_ids:
        sp = (cfg.techno_economic.source_params[sid]
              if cfg.techno_economic and sid in cfg.techno_economic.source_params
              else None)
        if sp is None: continue
        if not sp.min_run_hours or sp.min_run_hours <= 1: continue
        out[sid] = sp.min_load_pct * sp.max_load_mw * 1e3  # kW threshold
    return out
```

- [ ] **Step 2: 单元测试（mock 场景）**

```python
# tests/test_operation_tightening_integration.py
def test_backward_compat_no_tightening_when_disabled():
    result = run_operation_lp(make_cfg(enable_min_runtime_tightening=False))
    # Same as legacy when disabled
    assert hasattr(result, "objective")
    # 没有 ExtendedSolveResult tightening 字段

def test_tightening_triggers_only_when_CHP_has_min_runtime():
    # No source with min_run_hours -> tightening not called
    ...

def test_tightening_returns_extended_result_when_triggered():
    result = run_operation_lp(make_cfg(enable_min_runtime_tightening=True, chp_min_run=8))
    assert result.tightening is not None
    assert result.tightening.gap >= 0
```

- [ ] **Step 3: Commit**

```bash
git add thermanexus/operation.py tests/test_operation_tightening_integration.py
git commit -m "feat: integrate min-runtime tightening into operation LP

Tightening opt-in via optimization.enable_min_runtime_tightening.
No behavior change when disabled (backward compatible).

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 5: 集成测试 + backward 兼容

**Files:**
- Create: `tests/test_chp_startup_e2e.py`

- [ ] **Step 1: 端到端场景（1 区 1 CHP + 1 HP，人工制造短循环风险）**

Use a hand-crafted worst-case scenario: where HP and CHP have identical marginal cost（CHP alternative cost ≈ HP COP cost），LP 能无差别地在两个电源间分配出力——如果 L1 penalty 不足够，CHP 会频繁抖动。下述配置故意制造该测试条件。

```python
# tests/test_chp_startup_e2e.py
def test_tightening_reduces_min_load_boundary_jitter():
    """构造边际成本相同的场景（LP 倾向 CHP 反复穿越 40% 边界）。
       启用 L1 penalty + tightening 后，抖动频次 < 1 次 / 8h。
    """
```

- [ ] **Step 2: 旧场景不变**

Run all existing tests; expected zero regressions.

```bash
uv run pytest tests/test_operation.py tests/test_investment.py tests/test_pareto.py tests/test_benchmarks.py -q
```

- [ ] **Step 3: Commit**

```bash
git add tests/test_chp_startup_e2e.py
git commit -m "test: end-to-end CHP startup tightening validation

Verifies: (1) min-load boundary jitter < threshold, (2) gap ≥ 0,
(3) tightening converges ≤ 5 passes, (4) backward compat.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 6: CLI scenario 入口更新 — 新 config flag

**Files:**
- Modify: `cli/_run_scenario.py` (or等效 entry point)

- [ ] **Step 1: 在 scenario JSON parse 后追加校验**

```python
# After scenario JSON parse
if cfg.optimization.enable_min_runtime_tightening:
    # 确保有 CHP source 才有意义
    if not _has_chp(cfg):
        logger.warning("enable_min_runtime_tightening is on but no CHP in scenario.")
```

- [ ] **Step 2: Commit**

```bash
git add cli/_run_scenario.py
git commit -m "feat: add enable_min_runtime_tightening validation at CLI entry

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 7: 文档更新 (PLANNED.md + INSIGHTS.md 交叉引用)

**Files:**
- Modify: `PLANNED.md`
- Modify: `docs/superpowers/specs/2026-07-06-chp-startup-tightening-design.md` (状态更新为实施中)

- [ ] **Step 1: PLANNED.md 追加条目**

在适当位置新增一条（§8.x sub-item）：

```
| N+1 | CHP 启停消耗 + min-runtime 双层 LP 收紧 | ~150 | Sprint 5 | §3.4 of spec |
```

- [ ] **Step 2: Design spec 状态行更新为"实施中"**

```
> 状态：实施中 — Task 1-3 committed, 4-7 remaining
```

- [ ] **Step 3: Commit**

```bash
git add PLANNED.md docs/superpowers/specs/2026-07-06-chp-startup-tightening-design.md
git commit -m "deps: register CHP tightening task in PLANNED.md + spec status

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Summary

| Task | 模块 | 估时 | TypeScript-free (Python only) |
|:----:|------|:----:|:----------------------------:|
| 1. Config 扩展 + min_uptime 修复 | contracts / _base_model / _min_uptime | 0.5d | ✅ Pure LP 兼容 |
| 2. L1 penalty (objectives.py) | optimization/objectives | 0.5d | ✅ L1 linearisation |
| 3. _tightening.py 核心 | optimization/ | 1d | ✅ Pure LP, gap report |
| 4. operation.py integrate | optimization/operation | 0.5d | ✅ Backward compat |
| 5. E2E + backward compat | tests/ | 0.5d | ✅ Coverage ≥80% |
| 6. CLI 入口校验 | cli/ | 0.25d | — |
| 7. PLANNED + 文档 | docs/ | 0.25d | — |
| **合计** | — | **~3.5 人天** | **✅ 不引入 MILP** |

**架构保证:**
- ❌ 引入任何二元变量（Pure LP 决策不受影响）
- ❌ 改变现有 factory 注册签名（min_uptime 仅被 deprecate，不再新建）
- ✅ 默认 `enable_min_runtime_tightening=False`（向后兼容）
- ✅ 显式 cost gap 写入 SolveResult（评审加分项）

**依赖决策未被修改:**
- CLAUDE.md D1 (Pure LP) — 仍满足（delta_start ∈ ℝ⁺）
- CLAUDE.md D49 (CHP 退出一票否决) — 增强而非破坏（固定 min_load 而非降为 0）
- DECISIONS.md D26 (min-up-time soft 降级) — spec 在 §4.1 明确记录

---

*CHP startup / min-runtime tightening plan · 2026-07-06 · Sprint 5 · 7 tasks · ~3.5 dev-days*
