# 54-zone capacity 族修复实现计划（批次 0.1.39，第一任务）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复 54-zone op LP infeasible 的 capacity 族根因——投资 LP 容量约束按品位分级（高品位源容量 ≥ 高温级需求峰值 × margin）。

**Architecture:** 投资 LP 的 peak_demand 约束（`_peak_demand.py`，现 `Σ x_cap ≥ peak_demand_mw × 1.05`）扩展为**品位分级**：新增高温级容量约束 `Σ_{high_grade sources} x_cap ≥ peak_demand_high × margin`。高温级峰值从 `demand_high_grade`（pipeline 已注入，= high_temp_demand_fraction × demand）取全季 max。

**Tech Stack:** Python 3.14, Pyomo, HiGHS, pytest。

**Spec:** `docs/superpowers/specs/2026-08-08-operation-lp-two-stage-root-fix-design.md` §2.6（54-zone capacity 族修复方向）。

---

## 背景证据（54-zone 实测，2026-08-08）

- xian-54-001（K5）：投资 LP optimal 371.8 亿，0 管超限（I-1 vel_cap 前提成立）
- op 全季 infeasible——逐族停用扫描：仅 `capacity_limit` 停用 → kOptimal
- 根因：zone 19 coal_chp 310 MW < 0.2×峰值 1857 MW = 371.4 MW 高温需求（157 小时缺额，最大 61.4 MW）——K5 典型日切片漏全季高温级峰值 → 总容量够（87.5 vs 83.3 GW）但**高温级按源容量不足**
- 机制：`demand_high_grade = high_temp_demand_fraction(0.2) × demand`（pipeline.py:227）；C14 cascade（`_cascade.py`）要求高温需求由 T_max≥90°C 高品位源承担——投资容量约束未按品位分级

---

## 文件结构

| 文件 | 职责 | 动作 |
|---|---|---|
| `thermanexus/optimization/constraints/_peak_demand.py` | 高温级容量分级约束 | Modify |
| `contracts/model_input.py` | peak_demand_high_mw 字段（可选注入） | Modify（按需） |
| `thermanexus/data/pipeline.py` | 高温级峰值注入 ModelInput | Modify（按需） |
| `tests/test_constraints/test_peak_capacity.py` | 分级约束测试 | Modify |
| `pyproject.toml` + `uv.lock` + `frontend/package.json` + `frontend/package-lock.json` | 版本 0.1.38 → 0.1.39 | Modify |
| `docs/demo/s6-seasonal-storage.md` | 54-zone 修复注记 | Modify |

---

## Task 1: 高温级容量分级约束（核心）

**Files:**
- Modify: `thermanexus/optimization/constraints/_peak_demand.py`
- Modify: `contracts/model_input.py` + `thermanexus/data/pipeline.py`（peak_demand_high_mw 注入）
- Test: `tests/test_constraints/test_peak_capacity.py`

- [ ] **Step 1: 读现状** — 读 `_peak_demand.py` 全文（现有 `add_peak_demand_constraints`：`Σ x_cap ≥ peak_demand_mw[z] × margin`）；读 `contracts/model_input.py` 的 peak_demand_mw 字段与校验；读 `data/pipeline.py` 的 peak_demand_mw 注入（约 517-528 行——demand_dict 全季 max）；读 `_cascade.py` 的高品位判定（T_max ≥ 90°C 门槛）。

- [ ] **Step 2: 写失败测试** — 追加到 tests/test_constraints/test_peak_capacity.py：

```python
def test_peak_demand_high_grade_capacity() -> None:
    """投资 LP：高品位源容量 ≥ 高温级峰值 × margin（品位分级）。"""
    # 构造投资模型：high_grade 源（coal_chp，T_max≥90）+ low_grade 源
    # （air_source_hp，T_max<90）；peak_demand_high_mw[z] = 371.4
    # 断言：仅 low_grade 容量够（Σ x_cap ≥ 总峰值）但 high_grade 容量不足
    # → infeasible；补 high_grade 容量 → optimal
    ...


def test_peak_demand_high_grade_absent_noop() -> None:
    """peak_demand_high_mw 未注入 → 约束不激活（向后兼容）。"""
    ...
```

- [ ] **Step 3: 跑测试验证失败** — `uv run pytest tests/test_constraints/test_peak_capacity.py -k high_grade -v --no-cov`，期望 FAIL（现状无分级约束，仅 low_grade 也 optimal）。

- [ ] **Step 4: 实现** —

1. `contracts/model_input.py`：`peak_demand_high_mw: np.ndarray | None = None`（[Z]，高温级全季峰值）+ 校验（与 peak_demand_mw 同 shape）+ slice 透传（`model_input.py:240` 附近，若切片逻辑需要）。

2. `data/pipeline.py`：peak_demand_high_mw 计算（复用 demand_high_grade 或按 high_temp_demand_fraction 重算）：

```python
    # 高温级全季峰值（C14 cascade 品位分级——54-zone capacity 族修复）
    peak_demand_high_mw = np.array(
        [
            max(
                (demand_dict.get((t, z.id), 0.0) * getattr(z, "high_temp_demand_fraction", 0.2)
                 for t in range(full_n_t)),
                default=0.0,
            )
            / 1000.0
            for z in config.spatial.zones
        ],
        dtype=float,
    )
```

（**注意**：与 demand_high_grade 同源——若 pipeline 已有 demand_high_grade 计算（约 227 行），直接复用其全季 max；实现时以实际为准。）

3. `_peak_demand.py` 扩展：

```python
    # 高温级容量分级（2026-08-09，54-zone capacity 族修复）：
    # C14 cascade 要求高温需求由高品位源（T_max ≥ 90°C）承担——投资容量
    # 约束按品位分级，否则总容量够但高品位源不足 → op 全季 infeasible。
    if hasattr(model, "peak_demand_high_mw"):
        high_sources = [
            i for i in model.I
            if pyo.value(getattr(model, "source_t_max", {}).get(i, 90.0)) >= 90.0
        ]
        if high_sources:
            def _high_rule(m: pyo.ConcreteModel, z: object) -> object:
                return (
                    sum(m.x_cap[i, z] for i in high_sources)
                    >= m.peak_demand_high_mw[z] * margin
                )
            model.peak_demand_high_grade = pyo.Constraint(
                model.Z, rule=_high_rule
            )
```

（**注意**：`source_t_max` 的实际访问方式——读 `_cascade.py` 如何取 T_max（`pyo.value(model.source_t_max[i])` 或从 config 取）；`x_cap` vs `x_new`（投资 LP 用 x_new 重建后 peak_demand 工厂如何引用——读 _peak_demand.py 现有 _capacity_var 模式）；实现时以实际为准。）

- [ ] **Step 5: 跑测试验证通过** — `uv run pytest tests/test_constraints/test_peak_capacity.py -k high_grade -v --no-cov`，期望 PASS。

- [ ] **Step 6: 回归** — `uv run pytest tests/test_investment.py tests/test_operation.py tests/test_solver.py -x -q --no-cov`，期望全绿（无 peak_demand_high_mw 注入的场景零变化——向后兼容）。

- [ ] **Step 7: Commit**

```bash
git add thermanexus/optimization/constraints/_peak_demand.py contracts/model_input.py thermanexus/data/pipeline.py tests/test_constraints/test_peak_capacity.py
git commit -m "feat(optimization): 投资 LP 高温级容量分级约束——peak_demand_high ≥ 高温峰值×margin（54-zone capacity 族修复）"
```

---

## Task 2: 联动验证 + 版本 + 文档

- [ ] **Step 1: 场景级验证（virtual-small + 构造高品位场景）** — 构造/复用含 high_temp_demand_fraction 的场景，验证投资 LP 高温级约束生效（缺高品位源 → infeasible；补足 → optimal）。

- [ ] **Step 2: 54-zone 验证（xian-54-001，SLURM）** — 投资 LP（K5）+ op 全季——验证 op 不再因 capacity 族 infeasible。走 sbatch（参考 scripts/sbatch_operation_lp.sh，`export PYTHONPATH=.`）；报告 jobid 与结果。

- [ ] **Step 3: 版本 0.1.39** — 四处 bump + `uv lock --check`。

- [ ] **Step 4: 文档** — `docs/demo/s6-seasonal-storage.md` §6 追加 54-zone capacity 族修复注记。

- [ ] **Step 5: 全量回归** — `uv run pytest tests/ orchestration/tests/ -q --no-cov --ignore=tests/test_optimization/test_pipe_cost_objective.py 2>&1 | tail -3`，期望全绿或仅已知 flake。

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock frontend/package.json frontend/package-lock.json docs/demo/s6-seasonal-storage.md
git commit -m "chore: 版本 0.1.39 + 54-zone capacity 族修复注记（批次收口）"
```

---

## Self-Review 记录

**Spec 覆盖**：§2.6 修复方向（按品位分级 peak_demand）→ Task 1 实现 + Task 2 验证。**占位符**：Task 1 的 source_t_max/x_cap 访问方式以实际代码为准（已注记 _cascade.py/_peak_demand.py 参照）。**类型一致**：`peak_demand_high_mw: np.ndarray | None`（contracts → pipeline 注入 → _peak_demand 消费一致）。
