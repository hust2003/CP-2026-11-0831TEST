# B2 报告——do-nothing 基线重建（S10 增量口径）

> 对齐：HANDOFF 2026-08-07 backlog B2 + S10 经济深度报告 §3 警示 / §6.1 待办。
> 用户决策（2026-08-07）：**既有优先 + 最小补缺**口径（严格禁新建在 xian
> 数据下不可行——既有源仅覆盖 27% 峰值）。
> 数据来源：`scripts/rebuild_legacy_baseline.py`（场景重建）+ `scripts/
> b2_legacy_baseline_verify.py`（投资 LP ×2，run_scenario_pipeline 规范装配）。
> 记录日期：2026-08-07。
>
> 图表（生成 2026-08-08，见 `docs/deliverables/figures/README.md`）：
> ![改造 vs do-nothing 增量财务](../deliverables/figures/b2-incremental-finance.png)

## 1. 问题（S10 §3 警示复述）

旧 `xian-legacy-001` 是 **1 区聚合 + 无既有源**（`existing_sources: {}`）——
do-nothing 在 LP 中被迫从零建源（CAPEX 与改造方案同量级），增量口径退化为
"改造占优"（CF0 > 0 → 回收期 0、IRR 无符号变化），改造 IRR/回收期不可得。

## 2. 数据事实（B2 前置核查）

| 量 | 值 | 来源 |
|----|-----|------|
| xian 13 区峰值需求 | **83,085.6 MW** | 1R1C 需求管线（ERA5 气象，与 S2/S10 同源） |
| 峰值 × 1.05 裕度（C1b） | 87,239.9 MW | 峰值容量约束口径 |
| 既有源总量（existing_sources） | **22,263.8 MW**（27% 覆盖） | composer legacy_meta |
| 既有中可建模源（coal_chp 12,245.2 + gas_boiler 5,565.9） | **17,811.1 MW** | 技术目录启用集 |
| 既有中未建模源（coal_boiler） | 4,452.7 MW（无目录参数） | 技术目录边界 |

**结论：严格"禁新建"（x_new 钉死既有）必然 infeasible**——既有源连峰值需求
都覆盖不了，do-nothing 基线在标准管线（投资 → 运行 LP）中无法运行。改造
不是可选项而是刚性需求；增量口径必须允许"最小补缺"。

## 3. 实现（用户钦定：既有优先 + 最小补缺）

| 文件 | 改动 |
|------|------|
| `contracts/scenario.py` | `OptimizationConfig.existing_first: bool = False`——do-nothing 基线口径标志 |
| `thermanexus/optimization/investment.py` | 标志置位时：`x_new[i,z] ≥ zone.existing_sources[i]`（既有保留下限，LP 保留既有源只建缺额）；`x_new_storage[s,z]` 固定 0（do-nothing 不投储热） |
| `thermanexus/optimization/solver.py` | 财务列：标志置位时 `capex_source_CNY` 抵扣既有容量（沉没成本零 CAPEX，报告 = 最小补缺新建）；OPEX 提取用全额年化（objective 同口径，沉没常数不影响 argmin） |
| `scripts/rebuild_legacy_baseline.py` | xian-legacy-001 重建：13 区 + legacy（existing_sources/管网/换热站逐区）+ `existing_first: true` |
| `scripts/b2_legacy_baseline_verify.py` | 验收：改造 vs 基线投资 LP → 增量 CF0/IRR/回收期 |

既有源中 `coal_boiler`（4,452.7 MW）无技术目录参数（未建模边界，S2 启用集
不含）——基线只保留可建模既有源（17,811.1 MW），口径记录于此。

## 4. 验收（增量口径实测，2026-08-07）

`scripts/b2_legacy_baseline_verify.py`（投资 LP ×2，run_scenario_pipeline 规范
装配；增量按平台 /analysis/financials 口径 capex_CNY = 源+管径+储热）：

| 指标 | xian-001（改造） | xian-legacy-001（do-nothing） |
|------|----------------|-----------------------------|
| 投资 LP 状态 | optimal | optimal |
| objective | 481.15 亿 CNY | 529.75 亿 CNY |
| 未年化 CAPEX（capex_CNY） | 976.63 亿 CNY | 834.60 亿 CNY |
| 分年 OPEX | 403.72 亿 CNY/年 | 426.48 亿 CNY/年 |
| 总装机 | 87.24 GW | 92.38 GW（= 既有 17.8 GW + 最小补缺 ~74.6 GW） |

增量现金流：**CF0 = −142.04 亿 CNY**（<0 ✓ 改造增量投资）；年省 =
+22.76 亿 CNY/年（✓ do-nothing 每年多花 22.76 亿）；**IRR = 15.83%**；
**静态回收期 = 6.24 年**。

**验收判据"增量 IRR/回收期有意义（CF0<0）"达成**。与 S10 旧数字（CAPEX
1,858.7 亿等）不可直接对比——旧表基于 2026-08-06 场景状态（S6 储热/
S7 风电/S4 网格演进前），本节数字以本报告为准。

基线总装机 92.38 GW = 既有保留下限 17.81 GW（沉没零 CAPEX）+ LP 最小成本
补缺 74.57 GW——超过峰值×1.05 所需 87.24 GW，LP 以廉价边际装机替代高运行
成本既有源（既有源保留但非全出力）。改造方案 87.24 GW 全额新建（既有源
不约束改造 LP——自由决策，利旧由 reuse 评分表达）。

## 5. 测试与质量

- 单测（TDD）：`test_finance_columns_existing_first_offsets_sunk_capex` /
  `test_finance_columns_existing_first_without_flag_full_capex`（solver 抵扣 +
  回归）/ `test_existing_first_floor_bounds_x_new_and_storage`（investment 下界 +
  储热禁新建 + 无标志回归）
- ruff + mypy --strict 干净；test_solver + test_investment + test_base_model 36 过

## 6. 遗留

- 既有 `coal_boiler` 未建模（目录缺参数）——基线保留容量低估 ~5.6 GW。
- 管网扩展成本（`_network_extension_cost`）对既有源仍全额计（目标函数同
  口径，沉没偏移未抵扣）——二阶精度项，不影响增量符号结构。
- S4 收口 xian-001 升级 54 zone 后，本基线需随 xian-001 同粒度重生成复测。
