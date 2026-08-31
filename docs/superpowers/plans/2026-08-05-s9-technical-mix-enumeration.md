# S9 方案组合自动遍历 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 源组合枚举器（过滤规则钉死 → 计数 ~20-30）+ SLURM 批量求解 + 组合排名表（S9 spec v2）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s9-technical-mix-enumeration-spec.md（v2）。依赖：A 批稳定（求解效率）。实证：场景 JSON 键 = `technologies.sources`（非 enabled_sources）；pareto.py 默认 20 点 ε 网格。

**Tech Stack:** Python / SLURM sbatch / pytest / ruff / mypy --strict

---

### Task 1: 枚举器 + 过滤规则

**Files:** Create: `scripts/enumerate_mixes.py`（纯函数枚举 + 过滤）；Test: `tests/test_scripts/test_enumerate_mixes.py`（或纯函数模块放 analysis/）

- [ ] **Step 1: Write failing test** — 规则钉死（spec v2 P1-3）：

```python
def test_mix_filter_rules():
    # 源全集 6：{coal_chp, gas_boiler, air_source_hp, solar_thermal, biomass_boiler, electric_boiler}
    # 基荷={coal_chp, gas_boiler, biomass_boiler}；清洁=其余
    # 规则：① 含≥1 基荷 ② 含≥1 清洁 ③ 源数∈[2,4] ④ 排除纯电组合
    mixes = enumerate_mixes()
    for m in mixes:
        assert any(s in BASE_LOAD for s in m)       # ①
        assert any(s not in BASE_LOAD for s in m)   # ②
        assert 2 <= len(m) <= 4                      # ③
        assert not m <= {"electric_boiler", "air_source_hp"}  # ④
    assert 20 <= len(mixes) <= 30  # 计数收敛可测（spec v2）
```

- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — 枚举 + 过滤 + 实际计数输出记录
- [ ] **Step 4: Run to verify pass**
- [ ] **Step 5: Commit** — `feat(scripts): technical mix enumerator with pinned filter rules (S9 T1)`

---

### Task 2: SLURM 批量 + 排名表

**Files:** Create: `scripts/mix_batch.sbatch`、`scripts/mix_batch.py`；Output: `docs/demo/s9-mix-ranking.md`

- [ ] **Step 1: 批量编排** — 组合 × ε 网格（默认 7 点，参数化覆盖 pareto.py 20 点）批量 SLURM 提交（~25 组合 × 7 点，声明并发与总预算；超时格记录不重跑）
- [ ] **Step 2: 排名表** — 全生命周期成本 + 排放双目标非支配排序 → 组合排名表（含成本构成单列：管径 CAPEX/泵耗——S1 单列字段）
- [ ] **Step 3: 报告** — docs/demo/ 寻优广度段（"64 组合 → 工程过滤 → 双目标筛选"叙事）
- [ ] **Step 4: Commit** — `docs(demo): S9 mix ranking report (S9 T2)`
