# 层 2 第一批：运行 LP 时间范围扩展实现计划（批次 0.1.39，第二任务）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 运行 LP 时间范围从供热季（3648h）扩展到供暖年（8760h，含制冷段）——制冷需求进入 C2 热平衡，南方场景冷热联供闭环成立。

**Architecture:** `build_operation_model` 时间范围由 `model_input`（T 集）决定——层 2 时间扩展 = run_operation_pipeline 用供暖年气象（`load_weather(full_year=True)`，层 1 已交付 `_hy` 序列）+ 全年 ModelInput（`generate_annual_demand`，层 1 已交付）。制冷段需求进 C2（负向——溴化锂机组供冷），C7 舒适冷却模式。**溴化锂容量投资是 0.1.40（本批不含）**——本批只让运行 LP 在全季上可行（制冷需求由现有源出力满足？需验证物理语义）。

**Tech Stack:** Python 3.14, Pyomo, HiGHS, pytest。

**Spec:** `docs/superpowers/specs/2026-08-08-layer2-southern-cooling-model-design.md`（层 2 spec——本批实现 §2.1 时间范围扩展；§2.2 溴化锂容量留 0.1.40）。

---

## 背景与依赖（已交付）

- 层 1（0.1.37）：`generate_annual_demand`（供暖年序列掩码双指针）+ `load_weather(full_year=True)` 读 `_hy.parquet`（8760h）+ `cooling_demand` 场景标志 + 集中供冷口径（仅公共建筑）
- 0.1.38：op LP 两阶段前提根治（投资硬管容）——13-zone 投资+op 全季 optimal（**前提成立**）
- 54-zone capacity 族修复进行中（0.1.39 第一任务）——op 全季 infeasible 的容量维度
- **本批**：运行 LP 时间范围扩展——`run_operation_pipeline` 从供热季切片切到供暖年

## 关键语义决策（实现前对齐）

1. **制冷段需求进 C2 热平衡的符号**：制冷需求（网络侧正数，kW）→ C2 中作为"负向热需求"（热平衡右侧减制冷需求）还是"供冷需求"（新增需求项）？——溴化锂机组供冷 = 热源输入 → 制冷输出（COP 折算）。**层 1 已把制冷折算为网络侧热需求**（`cooling_load / absorption_cop`）——C2 中制冷需求作为**需求项**（源侧溴化锂出力满足），与供暖对称。实现时按 C2 实际结构（`_thermal_balance.py`）确认。
2. **C7 舒适冷却模式**：制冷段 T 约束用 `cooling_setpoint_c`（26°C）而非 `T_max`（22°C）——C7 需按时段区分模式。
3. **C14 cascade 制冷品位**：制冷需求是否分品位？——溴化锂由高品位热源驱动（余热），低温热源不能直接供冷——层 2 spec §2.2 溴化锂耦合留 0.1.40；本批制冷需求先按简单项处理（验证可行）。

---

## 文件结构

| 文件 | 职责 | 动作 |
|---|---|---|
| `orchestration/core/planning.py::run_operation_pipeline` | 供暖年气象/需求装配 | Modify |
| `thermanexus/optimization/constraints/_thermal_balance.py` | 制冷需求项（按语义决策） | Modify（按需） |
| `thermanexus/optimization/constraints/_comfort.py` | 制冷段冷却模式 | Modify（按需） |
| `orchestration/tests/` | 全季运行 LP 测试 | Modify |
| `docs/demo/s8-three-scenario-coverage.md` | wuhan/chengdu 全季口径注记 | Modify |

---

## Task 1: run_operation_pipeline 供暖年装配

**Files:**
- Modify: `orchestration/core/planning.py::run_operation_pipeline`（约 530-560 行：weather/demand 加载）
- Test: `orchestration/tests/test_api_operation.py` 或新建

- [ ] **Step 1: 读现状** — 读 `run_operation_pipeline`（约 468-560 行）：weather 加载（`load_weather` 供热季切片）、demand 生成（`generate_demand_profiles`）、demand_mat 构建（`n_timesteps = len(weather.T_out)`）。读 `generate_annual_demand` 签名（层 1）。

- [ ] **Step 2: 写失败测试**：

```python
def test_operation_pipeline_cooling_demand_full_year() -> None:
    """cooling_demand=true 场景：运行 LP 全季（供暖年）——含制冷段。"""
    # 构造 cooling_demand=true 微型场景（wuhan 窗口 12-01→02-28 或 11-01→03-31）
    # 断言：run_operation_pipeline 返回 status 非 infeasible（至少不因
    # 时域错位失败）；season_hours ≈ 8760（供暖年）
    ...
```

- [ ] **Step 3: 跑测试验证失败** — 期望 FAIL（现状供热季 3648h）。

- [ ] **Step 4: 实现** — `run_operation_pipeline` 的 weather/demand 装配分支（按 `config.optimization.cooling_demand`）：

```python
    # --- Full-season weather + demand (all timesteps) ---
    if getattr(config.optimization, "cooling_demand", False):
        # 层 2 时间扩展（2026-08-09）：供暖年序列（_hy.parquet，8760h）——
        # 供热段 + 制冷段物理小时自洽（层 1 数据架构）
        from thermanexus.data.demand import generate_annual_demand

        weather = load_weather(
            lat=lat, lon=lon, year=year,
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
            full_year=True,
        )
        demand_dict = generate_annual_demand(
            zones=config.spatial.zones,
            T_out=weather.T_out,
            I_solar=weather.GHI,
            T_indoor=config.comfort.T_max,
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
            timestamps=weather.timestamps,
            cooling_setpoint_c=getattr(config.optimization, "cooling_setpoint_c", 26.0),
            absorption_cop=getattr(config.optimization, "absorption_cop", 1.0),
            southern_setback=config.comfort.southern_setback,
        )
    else:
        weather = load_weather(
            lat=lat, lon=lon, year=year,
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
        )
        demand_dict = generate_demand_profiles(
            zones=config.spatial.zones,
            T_out=weather.T_out,
            I_solar=weather.GHI,
            T_indoor=config.comfort.T_max,
            southern_setback=config.comfort.southern_setback,
        )
```

（`n_timesteps`/`demand_mat` 用 `len(weather.T_out)` 自动对齐——拼接索引约定保证。）

- [ ] **Step 5: 跑测试验证通过** — 期望 PASS。

- [ ] **Step 6: 回归** — `uv run pytest orchestration/tests/test_api_operation.py -x -q --no-cov` + `uv run pytest tests/test_operation.py -x -q --no-cov`，期望全绿（默认 false 路径零变化）。

- [ ] **Step 7: Commit**

```bash
git add orchestration/core/planning.py orchestration/tests/
git commit -m "feat(planning): run_operation_pipeline 供暖年装配——cooling_demand 全季含制冷段（层 2 时间扩展）"
```

---

## Task 2: 制冷段模型语义（C2/C7 按需）

**Files:**
- Modify: `thermanexus/optimization/constraints/_thermal_balance.py`（按需）
- Modify: `thermanexus/optimization/constraints/_comfort.py`（按需）
- Test: `orchestration/tests/` 或 `tests/test_constraints/`

- [ ] **Step 1: 诊断** — 跑 wuhan-001（cooling_demand=true）微型场景全季 op——**若 optimal**：制冷段语义已自洽（现有源出力满足制冷需求——需验证物理合理性：制冷段源出力 vs 制冷需求平衡），记录并收口。
- [ ] **Step 2: 若 infeasible/不合理** — 分析约束族（复用 54-zone 的逐族停用方法）：
  - C2 热平衡：制冷需求符号/项（需求项 vs 负向）
  - C7 舒适：制冷段 T 约束模式（cooling_setpoint_c）
  - 按分析结果修改对应约束 + 测试
- [ ] **Step 3: Commit**（按实际改动）

---

## Task 3: 验证 + 版本 + 文档

- [ ] **Step 1: wuhan-001 全季 op 验证**（SLURM 或小窗口）——供暖年 8760h 运行 LP：status、耗时（~6h 量级，SLURM 走）、供热段/制冷段平衡
- [ ] **Step 2: 版本 0.1.39**（四处，与 capacity 批次同版本）——若 capacity 批次已 bump 则跳过
- [ ] **Step 3: 文档** — `docs/demo/s8-three-scenario-coverage.md` 注记：wuhan/chengdu 全季口径（供暖年含制冷段）
- [ ] **Step 4: 全量回归** + 验收报告

---

## Self-Review 记录

**Spec 覆盖**：层 2 spec §2.1（时间范围扩展）→ Task 1（装配）+ Task 2（模型语义）；§2.2 溴化锂容量 → 0.1.40（明确排除）。**占位符**：Task 2 是诊断驱动（先跑后改）——按结果分支。**类型一致**：`generate_annual_demand` 签名与层 1 一致（zones/T_out/I_solar/T_indoor/season/timestamps/cooling_setpoint_c/absorption_cop/southern_setback）。
