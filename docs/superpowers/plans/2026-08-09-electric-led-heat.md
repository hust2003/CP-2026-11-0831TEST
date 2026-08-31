# 以电定热耦合实现计划（批次 0.1.40）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 供热系统作为电力系统柔性资源——调峰收益进目标 + 储热充电避峰软约束 + 弃电时段电价覆盖（以电定热，讲座差异化叙事）。

**Architecture:** 场景新增 `peak_shaving_compensation_CNY_per_MWh`（调峰补偿单价）+ `curtailment_windows`/`curtailment_price_CNY_per_MWh`（弃电时段）；objectives.py 加调峰收益项（高峰窗口 × 储热放电）；_storage.py 加充电避峰软约束（弃电豁免）；electricity_price_profile 弃电时段覆盖。

**Tech Stack:** Python 3.14, Pyomo, HiGHS, pytest。

**Spec:** `docs/superpowers/specs/2026-08-08-electric-led-heat-coupling-design.md`（含审查 F1/F12/F13 修正——弃电部分依赖层 2 全季时域，**本批只做调峰部分**；弃电随层 2 落地后补）。

---

## 背景（审查结论）

- F1：弃电蓄热依赖层 2 供暖年时域（夏午弃电窗口不在供热季）——**本批只做 §2.1 调峰收益**（冬季高峰窗口在供热季内可行）；弃电部分（§2.2）标注"随层 2" 
- F12：幻影削峰风险——调峰补偿只对**电驱动储热**（电锅炉充电）的放电计收益，CHP 热驱动储热不计（需区分充电源）；软约束惩罚权重来源需定义
- F13：弃电电价**覆盖**常态（非叠加）——防双重计数
- 现有：TOU 电价链（`electricity_price_profile`，C&I 3:1）、`electric_balance` C11 电网交换、S6 日套利 33.6 亿

---

## 文件结构

| 文件 | 职责 | 动作 |
|---|---|---|
| `contracts/scenario.py` | EconomicConfig 加调峰/弃电字段 | Modify |
| `thermanexus/optimization/objectives.py` | 调峰收益项（高峰窗口 × 储热放电） | Modify |
| `thermanexus/optimization/constraints/_storage.py` | 充电避峰软约束（弃电豁免） | Modify |
| `orchestration/api/schemas.py` | Pareto/优化响应加调峰指标 | Modify（按需） |
| `tests/test_objectives.py` + `tests/test_constraints/test_storage.py` + `tests/test_config.py` | 测试 | Modify |
| `pyproject.toml` + `uv.lock` + `frontend/package.json` + `frontend/package-lock.json` | 版本 0.1.40 | Modify |

---

## Task 1: contracts 字段 + 测试

**Files:**
- Modify: `contracts/scenario.py`（EconomicConfig，约 320 行附近）
- Test: `tests/test_config.py`

- [ ] **Step 1: 写失败测试**：

```python
def test_economic_peak_shaving_defaults() -> None:
    from contracts import EconomicConfig

    cfg = EconomicConfig()
    assert cfg.peak_shaving_compensation_CNY_per_MWh == 0.0
    assert cfg.curtailment_windows is None
    assert cfg.curtailment_price_CNY_per_MWh is None


def test_economic_peak_shaving_roundtrip() -> None:
    from contracts import EconomicConfig

    cfg = EconomicConfig.model_validate_json(
        '{"peak_shaving_compensation_CNY_per_MWh": 200.0,'
        ' "curtailment_windows": [[0, 24]], "curtailment_price_CNY_per_MWh": 50.0}'
    )
    assert cfg.peak_shaving_compensation_CNY_per_MWh == 200.0
```

- [ ] **Step 2: 跑测试验证失败** — 期望 FAIL（AttributeError）。

- [ ] **Step 3: 实现** — EconomicConfig 追加：

```python
    # 以电定热（2026-08-09，讲座差异化叙事）：供热系统作为电力系统柔性
    # 资源——储热/电锅炉在电力高峰放电获调峰补偿（冬季高峰窗口，供热季
    # 内可行——审查 F1 限定调峰先行、弃电随层 2）；弃电时段电价覆盖常态
    # （防双重计数，审查 F13）。
    peak_shaving_compensation_CNY_per_MWh: float = 0.0
    curtailment_windows: list[list[int]] | None = None  # [[start_h, end_h], ...]（弃电随层 2 启用）
    curtailment_price_CNY_per_MWh: float | None = None
```

- [ ] **Step 4: 跑测试验证通过** — 期望 PASS。

- [ ] **Step 5: Commit**

```bash
git add contracts/scenario.py tests/test_config.py
git commit -m "feat(contracts): EconomicConfig 调峰补偿/弃电字段（以电定热——调峰先行）"
```

---

## Task 2: 调峰收益进目标（objectives.py）

**Files:**
- Modify: `thermanexus/optimization/objectives.py`（cost objective）
- Test: `tests/test_objectives.py`

- [ ] **Step 1: 写失败测试**：

```python
def test_peak_shaving_revenue_in_objective() -> None:
    """调峰补偿计入成本目标（负项——收益）。"""
    # 构造模型：储热放电 x_discharge[t] 在高峰窗口 > 0
    # 断言：objective 含 -compensation × discharge_peak（收益减成本）
    ...
```

- [ ] **Step 2: 跑测试验证失败** — 期望 FAIL（无调峰项）。

- [ ] **Step 3: 实现** — objectives.py 的 cost 表达式追加：

```python
    # 以电定热调峰收益（2026-08-09）：高峰窗口 × 电驱动储热放电 × 补偿单价
    # ——只对电锅炉充电的储热计收益（审查 F12：CHP 热驱动储热不计，避免
    # 幻影削峰）。高峰窗口 = TOU 高价时段（electricity_price 高于均值）
    # 或场景显式 peak_shaving_windows（本批用电价派生——TOU 高价即高峰）。
    comp = getattr(config.economic, "peak_shaving_compensation_CNY_per_MWh", 0.0)
    if comp > 0.0 and hasattr(model, "x_discharge"):
        price = <electricity_price 数组>
        peak_mask = [p > price.mean() for p in price]  # TOU 高价 = 高峰窗口
        peak_shaving_expr = sum(
            comp * peak_mask[t] * model.x_discharge[t, s, z]
            for t in model.T for s in model.S for z in model.Z
        )
        cost_expr -= peak_shaving_expr  # 收益减成本
```

（**实现时核对**：x_discharge 变量名（读 _storage.py——可能 x_discharge 或 x_out 语义）、储热充电源区分（电锅炉充电的储热 vs CHP——若模型无充电源标记，本批简化：调峰收益对全部储热放电计，注记 F12 近似；或按电锅炉存在性限制）。**以实际代码为准，注记取舍**。）

- [ ] **Step 4: 跑测试验证通过** — 期望 PASS。

- [ ] **Step 5: 回归** — `uv run pytest tests/test_objectives.py -x -q --no-cov` + `uv run pytest tests/test_investment.py tests/test_operation.py -x -q --no-cov`，期望全绿（comp=0 默认零变化）。

- [ ] **Step 6: Commit**

```bash
git add thermanexus/optimization/objectives.py tests/test_objectives.py
git commit -m "feat(optimization): 调峰收益进成本目标——高峰窗口×储热放电×补偿（以电定热）"
```

---

## Task 3: 储热充电避峰软约束（_storage.py）

**Files:**
- Modify: `thermanexus/optimization/constraints/_storage.py`
- Test: `tests/test_constraints/test_storage.py`

- [ ] **Step 1: 写失败测试**：

```python
def test_storage_charge_avoids_peak_window() -> None:
    """储热充电避开高峰窗口（软约束）——高峰充电有惩罚。"""
    # 构造：高峰窗口 + 储热 → 充电应倾向非高峰（或高峰充电受罚）
    ...
```

- [ ] **Step 2: 跑测试验证失败** — 期望 FAIL。

- [ ] **Step 3: 实现** — _storage.py 追加软约束（惩罚权重来源注记）：

```python
    # 储热充电避峰软约束（2026-08-09，以电定热）：高峰窗口充电受罚——
    # 物理上储热高峰充电 = 削峰的反面（电驱动储热）。软约束（惩罚项进
    # 目标）而非硬约束——TOU 已驱动低谷充/高峰放，此约束强化语义。
    # 惩罚权重：取调峰补偿单价（充电避峰的机会成本对称性——审查 F12
    # 权重来源注记）。弃电豁免：弃电窗口可充电（随层 2 启用）。
```

（实现时以 _storage.py 的 x_charge 结构为准；若模型无 x_charge 独立变量（储热用 x_out 语义），适配。）

- [ ] **Step 4: 跑测试验证通过** — 期望 PASS。

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/constraints/_storage.py tests/test_constraints/test_storage.py
git commit -m "feat(optimization): 储热充电避峰软约束——高峰充电受罚（弃电豁免随层 2）"
```

---

## Task 4: 验证 + 版本 + 文档

- [ ] **Step 1: 场景级验证** — virtual-small + 调峰配置：投资 LP optimal，调峰收益正；无配置零变化
- [ ] **Step 2: 版本 0.1.40**（四处）
- [ ] **Step 3: 文档** — `docs/demo/s6-seasonal-storage.md` 注记：日套利 vs 调峰收益区分（S6 33.6 亿日套利 + 调峰补偿增量）
- [ ] **Step 4: 全量回归** + 验收报告

---

## Self-Review 记录

**Spec 覆盖**：§2.1 调峰收益 → Task 2；§2.2 弃电（F1 依赖层 2）→ Task 1 字段预留 + Task 3 豁免注记（随层 2）；F12 幻影削峰 → Task 2 充电源区分注记；F13 覆盖语义 → Task 1 字段注释。**占位符**：Task 2/3 的变量名以 _storage.py/_objectives.py 实际为准（已注记）。**类型一致**：`peak_shaving_compensation_CNY_per_MWh`/`curtailment_windows`/`curtailment_price_CNY_per_MWh`（contracts → objectives/_storage 消费一致）。
