# op LP 两阶段前提根治 + 水力后验根治实现计划（批次 0.1.38）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 根治 I-1 两阶段峰值可行性前提——投资侧 P_new 硬管容 + 容量补齐 + /validate 禁止静默回退 + medoid 周窗口；水力后验阈值同源 + 联动验收（批次 0.1.38）。

**Architecture:** `_pipe_flow.py` 投资 LP 的 hard_pipes 扩展 P_new（显式 DN1600 最大档硬限）+ M1 链交互注记；`validate.py` 禁止回退（op infeasible 报错 + baseline 字段）+ 窗口移到冬季 medoid 周；`hydraulic.py` 阈值与 LP vel_cap 同源（v_max_dual_index）；验收联动重跑 54/13-zone。

**Tech Stack:** Python 3.14, Pyomo, HiGHS, pytest。

**Specs:** `docs/superpowers/specs/2026-08-08-operation-lp-two-stage-root-fix-design.md` + `2026-08-08-hydraulic-backcheck-root-fix-design.md`（均含 subagent 审查 F1-F15 修正）。

---

## 文件结构

| 文件 | 职责 | 动作 |
|---|---|---|
| `thermanexus/optimization/constraints/_pipe_flow.py` | 投资 LP P_new 硬管容（DN1600 最大档显式） | Modify |
| `thermanexus/optimization/solver.py` | M1 链交互注记（docstring） | Modify |
| `orchestration/api/routes/validate.py` | 禁止回退 + baseline 字段 + medoid 周窗口 | Modify |
| `orchestration/api/schemas.py` | validate 响应加 baseline 字段 | Modify |
| `frontend/types/scenario.ts` | 同步 baseline 字段（cross-stack） | Modify |
| `orchestration/api/routes/hydraulic.py` | 阈值默认改 v_max_dual_index 同源 | Modify |
| `orchestration/api/routes/operation.py` | 窗口起点（如需——medoid 周装配） | Modify（按需） |
| `tests/test_constraints/test_pipe_flow.py` | 硬管容测试（P_new 超限 infeasible / 不超 optimal / P_old 不变） | Modify |
| `tests/test_solver.py` | M1 链交互测试（迭代 0 infeasible 直出） | Modify |
| `orchestration/tests/test_api_validate.py` | 禁止回退 + baseline 测试 | Modify |
| `orchestration/tests/test_api_hydraulic.py` | 阈值同源测试 | Modify |
| `pyproject.toml` + `uv.lock` + `frontend/package.json` + `frontend/package-lock.json` | 版本 0.1.37 → 0.1.38 | Modify |
| `docs/demo/b3-summer-periods.md` + `s6-seasonal-storage.md` | 修复注记 | Modify |

---

## Task 1: 投资侧 P_new 硬管容

**Files:**
- Modify: `thermanexus/optimization/constraints/_pipe_flow.py`（约 140-175 行）
- Test: `tests/test_constraints/test_pipe_flow.py`

- [ ] **Step 1: 写失败测试** — 先看 tests/test_constraints/test_pipe_flow.py 现有测试模式（如何构造投资模型 + P_old/P_new），追加：

```python
def test_investment_p_new_hard_capacity_cap() -> None:
    """投资 LP：P_new 硬限最大档（DN1600）——超限流量 → infeasible。"""
    # 构造投资模型（含 P_new 管段 + peak_demand 标记——复用现有 fixture）
    # 断言：让某 P_new 管流量超过 DN1600 vel_cap → solve 返回 infeasible
    ...


def test_investment_p_new_within_cap_optimal() -> None:
    """投资 LP：P_new 流量在最大档内 → optimal（现状行为保持）。"""
    ...


def test_investment_p_old_uses_scenario_diameter() -> None:
    """投资 LP：P_old 硬限用场景管径（非 DN1600 最大档）。"""
    ...
```

（**实现时以现有 fixture 为准**——若 test_pipe_flow.py 有构造投资模型的 helper 直接复用；无则参考 tests/test_investment.py 的模式构造最小投资模型。）

- [ ] **Step 2: 跑测试验证失败** — `uv run pytest tests/test_constraints/test_pipe_flow.py -k "p_new or p_old" -v --no-cov`，期望 FAIL（P_new 超限仍 optimal——软约束现状）。

- [ ] **Step 3: 实现** — `_pipe_flow.py` 投资分支改为：

```python
    # 2) 容量硬约束（P1-4）：投资 LP 仅 P_old；运行 LP 全管。
    if _is_investment_model(model):
        hard_pipes = list(model.P)
    else:
        hard_pipes = list(model.P)
    if not hard_pipes:
        return  # 投资 LP 且无 P_old：P_new 软（T4 SOS2 表接管）

    delta_t = _design_delta_t(config)
    # P2-15（T5）：投资定径回填（内存传递）优先——P_new 按投资层定径后的
    # 管径；无回填（独立运行 LP）用场景管径（现状行为保持）。
    diams_mm = getattr(model, "_pipe_diameter_mm", None)
    vel_cap: dict[int, float] = {}
    for p in hard_pipes:
        if _is_investment_model(model) and not model._pipe_defs[p].is_existing:
            # 投资 LP 的 P_new：显式最大档（DN1600）硬限——不得落场景
            # def 管径（forge pipe_sizing 组成值；P2-15 回填只发生在下游
            # 运行侧，投资构建时无 _pipe_diameter_mm）。超限 → infeasible
            # （I-1 两阶段前提根治，2026-08-08 spec F5）。
            d_mm = 1600.0
        else:
            d_mm = diams_mm.get(p) if diams_mm is not None else None
            d_mm = (
                d_mm if (d_mm is not None and d_mm > 0.0) else model._pipe_defs[p].diameter_mm
            )
        d_m = d_mm / 1000.0
        vel_cap[p] = vel_cap_mw(
            d_m, v_max_dual_index(d_m), delta_t=delta_t
        )
```

（投资分支注释同步更新：P_old 场景管径 + P_new 最大档——审查 F5。）

- [ ] **Step 4: 跑测试验证通过** — `uv run pytest tests/test_constraints/test_pipe_flow.py -k "p_new or p_old" -v --no-cov`，期望 PASS。

- [ ] **Step 5: 回归投资模型测试** — `uv run pytest tests/test_investment.py -x -q --no-cov`，期望 PASS（现有投资 LP 场景若 P_new 超最大档会 infeasible——**注意**：若现有测试因硬管容变 infeasible，说明该 fixture 本就超限（真问题），需分析是测试 fixture 问题还是场景问题，报告而非绕过）。

- [ ] **Step 6: Commit**

```bash
git add thermanexus/optimization/constraints/_pipe_flow.py tests/test_constraints/test_pipe_flow.py
git commit -m "feat(optimization): 投资 LP P_new 硬管容——显式 DN1600 最大档硬限（I-1 前提根治）"
```

---

## Task 2: M1 回退链交互注记 + 测试

**Files:**
- Modify: `thermanexus/optimization/solver.py`（_solve_pipe_cost_fixed_point docstring）
- Test: `tests/test_solver.py`

- [ ] **Step 1: 写失败测试**（迭代 0 infeasible 直出——M1 不误判）：

```python
def test_fixed_point_iter0_infeasible_returns_directly() -> None:
    """硬管容下迭代 0（松弛）即 infeasible → 直出，不触发 M1 回退链。"""
    # 构造含 SOS2 管件且 P_new 流量必然超最大档的模型
    # 断言：solve 返回 status=infeasible（非 optimal/error）
    ...
```

（实现时以 tests/test_solver.py 现有 SOS2 测试 fixture 构造——若有含 _pipe_sos2 的 fixture 直接复用。）

- [ ] **Step 2: 跑测试验证失败** — `uv run pytest tests/test_solver.py -k iter0_infeasible -v --no-cov`，期望 FAIL（现状可能走 M1 链或报 error）。

- [ ] **Step 3: 实现** — `solver.py::_solve_pipe_cost_fixed_point` docstring 追加（M1 链交互注记——审查 F6）：

```python
    **M1 回退链（2026-08-06 审阅加固）**：z 固定后 infeasible 的最坏失败
    形态是固定容量不足（上轮峰值流位于段顶、再优化后流量增长超容）——
    此时不能直接报 infeasible（模型实际可行）。依次：1) 相邻高一档段重试
    （容量放宽一档；z 固定使管成本更贵、峰值流只会降——低概率但需兜底）；
    2) 仍失败 → 回退最近一次可行的 z 固定段（重解）；3) 兜底 → 松弛重解
    （z 连续、非积分定径，但证明模型可行——绝不让实际可行的模型误报
    infeasible）。

    **管容硬限交互（2026-08-08）**：投资 LP 的 P_new 管容硬约束（最大档
    DN1600）使超限模型在**迭代 0（松弛）即 infeasible**——M1 链对其
    无效（管容违例不是定径段选择问题），直出 infeasible 语义正确。
```

（若代码行为已正确——迭代 0 infeasible 本就直出——测试直接通过，无需改逻辑，只补注记。）

- [ ] **Step 4: 跑测试验证通过** — `uv run pytest tests/test_solver.py -k iter0_infeasible -v --no-cov`，期望 PASS。

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/solver.py tests/test_solver.py
git commit -m "docs+test(optimization): M1 回退链与管容硬限交互注记——迭代 0 infeasible 直出"
```

---

## Task 3: /validate 禁止回退 + baseline 字段

**Files:**
- Modify: `orchestration/api/routes/validate.py`（约 515-526 行 use_operation 分支 + 返回结构）
- Modify: `orchestration/api/schemas.py`（validate 响应加 baseline）
- Modify: `frontend/types/scenario.ts`（同步 baseline——cross-stack）
- Test: `orchestration/tests/test_api_validate.py`

- [ ] **Step 1: 写失败测试** — 看 orchestration/tests/test_api_validate.py 现有模式（如何 mock op LP infeasible），追加：

```python
def test_validate_operation_infeasible_returns_error_no_fallback() -> None:
    """op LP infeasible → 返回 status=infeasible + diagnosis + baseline=None，
    不再回退投资典型日调度。"""
    # mock run_operation_pipeline 返回 status=infeasible
    # 断言：响应 status=infeasible、无 hourly 数据（或空壳）、baseline=None
    ...


def test_validate_operation_optimal_baseline_operation() -> None:
    """op LP optimal → baseline="operation"。"""
    ...
```

- [ ] **Step 2: 跑测试验证失败** — `uv run pytest orchestration/tests/test_api_validate.py -k "baseline or fallback" -v --no-cov`，期望 FAIL（现状回退）。

- [ ] **Step 3: 实现** — validate.py use_operation 分支改为（审查 F8：失败 baseline=None）：

```python
    # Decide the LP baseline source.  Preferred: operation LP (full season).
    # I-1 两阶段前提根治后（2026-08-08）op LP 应可行——infeasible 时
    # **禁止静默回退**投资典型日调度（B3 诊断根因：回退掩盖了两阶段
    # 前提破裂）；直接报错 + 空壳键 + diagnosis。
    use_operation = op_result.status in ("ok", "optimal")

    if not use_operation:
        return {
            "scenario_id": scenario_id,
            "status": op_result.status,
            "objective": op_result.objective,
            "solver_time_s": op_result.solver_time_s,
            "slack_report": op_result.slack_report,
            "diagnosis": asdict(diagnose_infeasible(
                stage="operation",
                conflict_hints=_infer_conflict_hints(op_result.slack_report),
                detail="I-1 two-stage peak feasibility premise violated — "
                       "operation LP infeasible (no fallback)",
            )),
            "baseline": None,
            "hourly": [],
            "comfort": {"in_band_hours": 0, "total_hours": 0,
                        "in_band_rate": 0.0, "T_out_range": [0.0, 0.0],
                        "T_indoor_stats": {"mean": 0.0, "min": 0.0, "max": 0.0},
                        "violations": []},
            "stress_test_result": None,
        }
```

（成功路径返回结构加 `"baseline": "operation"`。）

schemas.py：validate 响应模型加字段（若响应是 dict 透传则只需 TS 同步；查 schemas.py 的 ValidationResult 结构后按现有模式加）：

```python
    baseline: str | None = None  # "operation" | None（禁止回退后恒 operation）
```

frontend/types/scenario.ts：同步 baseline（查 validate 响应类型所在处）。

- [ ] **Step 4: 跑测试验证通过** — `uv run pytest orchestration/tests/test_api_validate.py -k "baseline or fallback" -v --no-cov`，期望 PASS。

- [ ] **Step 5: 回归** — `uv run pytest orchestration/tests/test_api_validate.py -x -q --no-cov` + `uv run npx tsc --noEmit`（frontend 目录），期望全绿。

- [ ] **Step 6: Commit**

```bash
git add orchestration/api/routes/validate.py orchestration/api/schemas.py frontend/types/scenario.ts orchestration/tests/test_api_validate.py
git commit -m "feat(api): /validate 禁止静默回退——op infeasible 报错 + baseline 字段（B3 诊断修复）"
```

---

## Task 4: medoid 周窗口

**Files:**
- Modify: `orchestration/api/routes/validate.py`（窗口起点装配）或 `orchestration/core/planning.py`/`core/assemble.py`（按实际位置）
- Test: `orchestration/tests/test_api_validate.py` 或 `orchestration/tests/test_assemble.py`

- [ ] **Step 1: 读现状** — 确认 validate 闭环窗口起点在哪装配（`shifted_weather_profile` 前置段取季末 72h + 窗口段取季初——assemble.py:140-171）。读 `assemble_closed_loop_inputs` 与 validate 的调用链，确定窗口起点位置。

- [ ] **Step 2: 写失败测试** — 断言窗口起点落在冬季 medoid 周（非季初）：

```python
def test_validate_window_starts_at_medoid_week() -> None:
    """窗口起点 = 冬季 medoid 周（非供暖季开头过渡季）。"""
    # 断言装配的窗口 timestamps 起点 ∈ 冬季代表日区间
    ...
```

- [ ] **Step 3: 实现** — 窗口起点从季初移到 medoid 周：

```python
    # medoid 周窗口（2026-08-08）：窗口起点从季初（Nov 1 过渡季白昼需求
    # ≈0）移到冬季 medoid 日——测量代表时段带内率（审查 F7：时长 168h
    # 不变，仅位置）。
    medoid_day = _select_medoid_week_start(weather, config)  # 冬季代表日起点
    window_start = medoid_day
```

（实现时按实际装配位置——若窗口起点在 `shifted_weather_profile`（assemble.py）或 validate 内计算，按代码现状改；`select_typical_days` 的 medoid 日需从 pipeline 聚类结果传入或重算。）

- [ ] **Step 4: 跑测试验证通过** — `uv run pytest orchestration/tests/test_api_validate.py -k medoid -v --no-cov`，期望 PASS。

- [ ] **Step 5: 回归** — `uv run pytest orchestration/tests/test_api_validate.py orchestration/tests/test_assemble.py -q --no-cov`，期望全绿。

- [ ] **Step 6: Commit**

```bash
git add orchestration/api/routes/validate.py orchestration/core/assemble.py orchestration/tests/
git commit -m "feat(api): /validate 窗口移到冬季 medoid 周——代表时段带内率测量"
```

---

## Task 5: 水力后验阈值同源（前置联动验收）

**Files:**
- Modify: `orchestration/api/routes/hydraulic.py`（约 148 行 velocity_limit_m_s 默认）
- Test: `orchestration/tests/test_api_hydraulic.py`

- [ ] **Step 1: 写失败测试**：

```python
def test_hydraulic_velocity_limit_matches_lp_vmax() -> None:
    """后验流速阈值与 LP vel_cap 同源（v_max_dual_index，DN≥400→3.5）。"""
    from contracts import v_max_dual_index

    # 断言默认阈值 = v_max_dual_index 逻辑（DN1600 → 3.5）
    ...
```

- [ ] **Step 2: 跑测试验证失败** — `uv run pytest orchestration/tests/test_api_hydraulic.py -k velocity_limit -v --no-cov`，期望 FAIL（现状 3.0 硬编码）。

- [ ] **Step 3: 实现** — hydraulic.py 默认值改为：

```python
    velocity_limit_m_s: float | None = None,
    ...
    # 流速阈值与 LP vel_cap 同源（审查 F9，2026-08-08）：默认 None →
    # 按管道口径用 v_max_dual_index（DN≥400 → 3.5 m/s），不再硬编码 3.0。
    if velocity_limit_m_s is None:
        # 逐管口径（与 vel_cap_mw 一致）或统一最大档口径——按实际实现
        velocity_limit_m_s = v_max_dual_index(1.6)  # DN1600 → 3.5
```

（实现时以 hydraulic.py 的实际阈值应用位置为准——若逐管判断则按各管 d_m 计算。）

- [ ] **Step 4: 跑测试验证通过** — `uv run pytest orchestration/tests/test_api_hydraulic.py -k velocity_limit -v --no-cov`，期望 PASS。

- [ ] **Step 5: 回归** — `uv run pytest orchestration/tests/test_api_hydraulic.py -q --no-cov`，期望全绿。

- [ ] **Step 6: Commit**

```bash
git add orchestration/api/routes/hydraulic.py orchestration/tests/test_api_hydraulic.py
git commit -m "fix(api): 水力后验流速阈值与 LP vel_cap 同源（v_max_dual_index，审查 F9）"
```

---

## Task 6: 版本 + 文档注记

**Files:**
- Modify: `pyproject.toml`、`uv.lock`、`frontend/package.json`、`frontend/package-lock.json`（0.1.37 → 0.1.38）
- Modify: `docs/demo/b3-summer-periods.md` + `docs/demo/s6-seasonal-storage.md`

- [ ] **Step 1: 版本 bump**（0.1.37 → 0.1.38 四处，`uv lock --check` 通过）

- [ ] **Step 2: 文档注记**：

`docs/demo/b3-summer-periods.md` 追加：

```markdown
## op LP 两阶段前提根治注记（2026-08-08，批次 0.1.38）

- 投资 LP 的 P_new 管径改硬约束（显式 DN1600 最大档硬限）——超限 infeasible，
  逼投资在加粗管/重新分配流量/加源容量间真权衡（I-1 前提根治）
- /validate 禁止静默回退——op LP infeasible 直接报错 + baseline 字段
  （B3 诊断建议①落地；"过供热"根因链闭环）
- /validate 窗口移到冬季 medoid 周——代表时段带内率测量
```

`docs/demo/s6-seasonal-storage.md` §6 遗留更新：13-zone 证据标记为已修复（待联动验收确认）。

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml uv.lock frontend/package.json frontend/package-lock.json docs/demo/b3-summer-periods.md docs/demo/s6-seasonal-storage.md
git commit -m "chore: 版本 0.1.38 + op LP 根治/水力阈值注记（批次收口）"
```

---

## Task 7: 联动验收（54/13-zone + 全量回归）

- [ ] **Step 1: 全量回归** — `uv run pytest tests/ orchestration/tests/ -q --no-cov --ignore=tests/test_optimization/test_pipe_cost_objective.py 2>&1 | tail -3`，期望全绿或仅已知负载 flake（--lf 复跑确认）。

- [ ] **Step 2: 联动验收（13-zone 快速）** — xian-legacy-001（13-zone 已重建）：投资 LP + op 全季 LP 均 optimal；/hydraulic 后验通过（阈值同源后）。记录结果。

- [ ] **Step 3: 联动验收（54-zone，SLURM）** — xian-001（54-zone）：投资 LP + op LP（供热季全时序）走 sbatch（`scripts/sbatch_profile.sbatch` 或 operation 脚本），记录 status/耗时；/hydraulic 后验结果。

- [ ] **Step 4: 验收报告** — 与 spec §5 逐条对照：硬管容测试、/validate 不回退、medoid 周、阈值同源、54/13-zone op optimal、版本 0.1.38。

---

## Self-Review 记录

**Spec 覆盖**：
- op LP spec：§2.1 硬管容 → Task 1（F5 管径来源规则显式 DN1600）；§2.1 M1 交互 → Task 2（F6）；§2.3 禁止回退 + baseline → Task 3（F8 baseline=None + schema/TS）；§2.4 medoid 周 → Task 4（F7 位置修正）；§3 测试 → 各 Task；§4 版本 → Task 6；§5 验收 → Task 7
- 水力 spec：§2.1 阈值同源前置 → Task 5（F9 第 0 步）；联动验收 → Task 7；§2.2 口径修复（负压/残差/违规）→ 验收时按需（F10/F11 已注记根因——op 根治后流量回落预期自愈）
- 容量补齐（spec §2.2）：peak_demand_mw × 1.05 保留（无代码改动）+ C17 口径复核 → 验收时观察（若 54-zone 硬管容后仍 infeasible 再诊断）

**占位符检查**：Task 1/2/3/4 的测试以现有 fixture 为准（已注记两种构造路径）；Task 4 窗口装配位置以代码现状为准（已注记 assemble.py/validate.py 两处可能）。其余步骤完整代码。

**类型一致性**：`baseline: str | None`（Task 3 schemas + TS 一致）；`velocity_limit_m_s: float | None`（Task 5）；`window_start`（Task 4）。
