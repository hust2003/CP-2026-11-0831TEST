# S10 经济性深度分析——回收期 / IRR / NPV 基线记录

> 对齐：spec v2（`docs/superpowers/specs/2026-08-05-s10-economic-depth-spec.md`）+
> 实施计划（`docs/superpowers/plans/2026-08-05-s10-economic-depth.md`）。
> 数据来源：分支实测（T1–T3，IPM 投资 LP；`/tmp/s10_verify_*.py` 验证脚本产物）。
> 记录日期：2026-08-07（S10 T3）。
>
> 图表（生成 2026-08-08，见 `docs/deliverables/figures/README.md`）：
> ![S10 敏感性 tornado + NPV 响应线](../deliverables/figures/s10-sensitivity-npv.png)

## 1. 财务指标口径（spec v2 钉死）

| 维度 | 口径 |
|---|---|
| 改造场景（xian） | **增量现金流 = 改造方案 − do-nothing**（`xian-legacy-001` 基线） |
| 新建场景（武汉/成都） | **全量 NPV 口径**（不作增量——无改造基线） |
| 多年期外推 | **30 年重复 + 残值 0 + 场景折现率**（spec v2 P2 声明） |
| 现金流符号 | 投入为负、收益为正（增量口径"收益"= 年省费用） |

实现层：

- `SolveResult`（solver.py，T1）新增未年化 CAPEX / 分年 OPEX 现金流字段：
  `capex_source_CNY` / `capex_pipe_CNY` / `capex_storage_CNY` / `capex_CNY` /
  `opex_annual_CNY` + `crf_source` / `crf_pipe` / `crf_storage`（CRF 反算年化）。
  反算一致性（构造性恒等，virtual-small 实测 **residual = 0.0000**）：
  `objective = opex_annual + crf_source×capex_source + 管网扩展年化 + (管径+泵耗年化)`。
- `analysis/economics.py`（T2）扩展纯函数：`npv` / `irr`（牛顿+二分自实现，
  numpy-financial 不在依赖集）/ `payback_period` / `discounted_payback_period` /
  `build_cashflow_stream` / `incremental_cashflow_stream` / `full_financial_metrics`
  / `retrofit_financial_metrics`——全部手工数值验证（§4）。
- API（T3）：`POST /optimize` 结果增 `capex_cny` / `opex_annual_cny` / `financials`
  （全量口径）；`POST /sensitivity` 逐点增 `financials`（敏感性表）；
  新增 **`POST /analysis/financials`**（深度财务分析——显式基线或自动解析
  `{city}-legacy-001` 兄弟场景，改造增量 / 新建全量自动选口径）。
- 前端（T3）：`FinancialMetricsPanel`（优化页"财务指标"区 + 深度分析按钮）。

## 2. virtual-small-001 实测（全量口径，IPM 29.2s）

| 指标 | 值 | 说明 |
|---|---|---|
| 未年化 CAPEX 总投入 | **59.8 亿 CNY**（5,984,745,032） | 源 56.3 亿 + 储热 3.4 亿 + 管径 0.19 亿 |
| 分年 OPEX | **8.92 亿 CNY/年**（891,830,960） | objective − 年化 CAPEX 项 |
| NPV（30 年 @5%，残值 0） | **−196.9 亿 CNY** | 手算：−59.85 − 8.92×15.3725 = −196.9 亿 ✓ |
| IRR / 回收期 | —（None） | 纯成本流无符号变化——全量口径常态，报告 NPV 与 LCOH |

> 全量口径无收益侧 → IRR/回收期按定义不可用（`None`），NPV 为负成本口径——
> 评分 3 的"投资回报"故事线由改造增量口径承载（§3）。

## 3. xian-001 改造增量口径实测（IPM 271.7s：改造 + 基线两个 LP）

| 指标 | xian-001（改造） | xian-legacy-001（do-nothing） |
|---|---|---|
| 未年化 CAPEX | 1,858.7 亿 CNY | 1,861.4 亿 CNY |
| 分年 OPEX | 294.5 亿 CNY/年 | 315.1 亿 CNY/年 |

增量现金流：CF0 = −(1858.7 − 1861.4) = **+2.67 亿 CNY**；年省费用 =
315.1 − 294.5 = **+20.6 亿 CNY/年** → NPV(30y@5%) = **+319.6 亿 CNY**。

**⚠️ 数据口径警示（2026-08-07 实测发现，B2 已修复）**：旧 `xian-legacy-001`
是 **1 区聚合且无既有源容量**（`existing_sources: {}`）的场景——"do-nothing"
在 LP 中被迫从零建源（CAPEX 与改造方案同量级），增量口径退化为"改造占优"
（CF0 为正 → 回收期 0、IRR 无符号变化）。本表数字作废。

**修复（B2，2026-08-07）**：xian-legacy-001 重建为 13 区 + 既有源
（22,263.8 MW）+ `existing_first`（既有优先 + 最小补缺——严格禁新建不可行：
既有源仅覆盖 27% 峰值 83 GW，见 `b2-legacy-baseline.md`）。修复后增量口径：
CF0 = **−142.04 亿 CNY**、年省 = **+22.76 亿 CNY/年**、IRR = **15.83%**、
静态回收期 = **6.24 年**（平台 capex_CNY 口径，`scripts/b2_legacy_baseline_verify.py`）。

## 4. 财务指标函数手工数值验证（单测锚点）

| 输入现金流 | 指标 | 期望（手算） | 实测 |
|---|---|---|---|
| [-1000, 550, 605] | IRR | 0.1（605x²+550x−1000=0 → x=0.90909） | **0.1**（精确） |
| [-1000, 550, 605] | NPV @5% | −1000+523.8095+548.7528 = 72.5624 | **72.5624** |
| [-1000, 550, 605] | 静态回收期 | 1 + 450/605 = 1.7438 年 | **1.7438** |
| [-1000, 550, 605] | 动态回收期 @10% | 折现 [-1000, 500, 500] → 2.0 年 | **2.0** |
| [-50, 10×30] | IRR | PVIFA(r,30) = 5 → r ∈ (0.19, 0.20) | **0.199139** |
| [-50, 10×30] | NPV @5% | −50 + 10×15.372451 = 103.7245 | **103.7245** |
| [-50, 10×30] | 静态回收期 | 5.0 年 | **5.0** |

## 5. 敏感性表（±20%，virtual-small-001，全量口径，9 个投资 LP 实测）

> 复用 `analysis/sensitivity.parametric_sweep`（经 `run_sensitivity_sweep`）；
> 逐点含全量口径财务指标（S10 T3 直通）。基准值来自场景配置：折现率 0.05、
> 天然气 356 CNY/MWh、电价 650 CNY/MWh。IRR/回收期全为 None（全量口径
> 纯成本流，无符号变化——符合定义）。

| 参数 | 值（±20%） | 年化成本 [万元]（×10000 历史口径） | NPV 30y @r [亿 CNY] |
|---|---|---|---|
| 折现率 | 0.04 / 0.05 / 0.06 | 1,263,031 / 1,302,211 / 1,342,657 | −214.0 / −196.9 / −182.6 |
| 天然气价 | 284.8 / 356.0 / 427.2 | 1,281,705 / 1,302,211 / 1,314,099 | −194.0 / −196.9 / −198.8 |
| 电价 | 520 / 650 / 780 | 1,301,243 / 1,302,211 / 1,302,802 | −196.8 / −196.9 / −196.9 |

读数：**折现率最敏感**（±20% → NPV 变动 ±8%——折现机理）；天然气价
次之（+20% → 年化成本 +0.9%）；电价几乎不敏感（virtual-small 电热源
占比低）。敏感性方向与机理一致，可作答辩素材。

## 6. 遗留与风险

1. ~~**do-nothing 基线口径**（§3 警示）~~：**已修复（B2，2026-08-07）**——
   xian-legacy-001 重建为 13 区 + 既有源 + `existing_first`（既有优先 + 最小
   补缺），改造 IRR 15.83% / 回收期 6.24 年，见 `b2-legacy-baseline.md`。
   遗留精度项：既有 coal_boiler（4,452.7 MW）无目录参数未建模；S4 收口
   xian-001 升级 54 zone 后需同粒度重生成复测。
2. **全量口径无 IRR**：新建场景"投资回报"以 NPV（负成本）呈现，答辩需
   配合 LCOH/热价盈亏平衡（`analysis.capture` 碳盈亏平衡为同类叙事）。
3. **objective 单位遗留**：planning 结果 dict 的 `total_cost`/`cost_cny`
   沿用 ×10000（历史 万元 换算），S10 财务字段自 SolveResult 直通（CNY
   精确）——两套并存，未改历史行为。
4. **敏感性逐点重跑全管线**：3 参数 × 3 值 × 双场景 = 18 个投资 LP
   （xian 分钟级×18）——深度分析端点非高频路径，S4 SLURM 标定时可缓存。
