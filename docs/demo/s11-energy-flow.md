# S11 系统能流图——能流数据契约 + 页面接入基线记录

> 对齐：spec v2（`docs/superpowers/specs/2026-08-05-s11-energy-flow-diagram-spec.md`）+
> 实施计划（`docs/superpowers/plans/2026-08-05-s11-energy-flow-diagram.md`）。
> 数据来源：分支实测（virtual-small-001 全季操作 LP，IPM，82.4s，3625h）。
> 记录日期：2026-08-07（S11 T3）。

## 1. 能流数据契约（S11 T1）

**挂载点**：`POST /operation` 结果增 `energyFlow`（全季操作 LP 解聚合——供热季
总能量 [MWh]，按源/管段/储/需求分节 + 三类损失）。

```
energyFlow: {
  sources: {sourceId: {zoneId: MWh}},   // Σ_t x_out[t,i,z]
  demand:  {zoneId: MWh},               // Σ_t demand[t,z] + C7 建筑热动态修正
  pipes:   {pipeIdx: {from, to, plusMwh, minusMwh, lossMwh, pumpElecMwh}},
  substationLoss: {zoneId: MWh},        // sl_z × 毛到达_z
  storage: {storageId: {zoneId: 净放 MWh}},   // 充放净
  totals:  {sourceMwh, demandMwh, pipeLossMwh, substationLossMwh,
            storageNetMwh, storageChargeMwh, storageDischargeMwh,
            pumpElecMwh, residualMwh},
  conservation: {balanced, residualMwh},
}
```

**守恒公式**（C2 节点流平衡季节总合，`optimization/constraints/_thermal_balance.py`
语义——管损单扣 src 端、换热站损到达端折 (1−sl_z)）：

```
Σ源出力 = Σ需求送达 + Σ管损 + Σ换热站损 + Σ储净充
```

需求送达含 C7 建筑热动态修正（UA + 热惯性）；泵耗电为电侧输入（`电网泵电 → 泵耗`
边），不参与热守恒。

实现层：

- `analysis/energy_flow.py`（纯函数，零 Pyomo）：`EnergyFlowInput` →
  `aggregate_energy_flow`（分节汇总 + totals + 守恒报告）→ `energy_flow_metrics`
  （输配效率/系统效率/管损率/换热站损率/泵耗电热比/储循环能量）。
- `solver.extract_energy_flow`（模型侧逐时求和：q±/x_out/x_charge/x_discharge/
  demand/pipe_loss/_substation_loss/泵耗闭式系数 `pipe_pump_coefs_mw_per_mw`）。
- `orchestration/core/planning.run_operation_pipeline` 挂载 `energy_flow`
  （asdict 直通）+ `pipe_capex_cny` / `pump_cost_cny`（投资 LP 同管线求解，
  成本构成叠加用，零额外求解）。
- `orchestration/api/schemas.py`：`EnergyFlowSummarySchema` + `OperationResult.
  energy_flow`（`PipeFlowSummarySchema` 用显式 `alias="from"/"to"`——嵌套校验
  别名即 wire 形式，`populate_by_name` 同时接受 core dict 的 from_zone 键）。
- `frontend/types/scenario.ts` 同步（`EnergyFlowSummary` / `OperationResult.
  energyFlow` / `pipeCapexCny` / `pumpCostCny`）。

## 2. flows 构造层 + 页面接入（S11 T2）

- `frontend/lib/energy-flow.ts`：`buildEnergyFlowFlows(summary)` → 分层 Sankey
  边集（**源→zone→一级网→zone→需求/储 + 管损/换热站损/泵耗损失边**）。净进出
  约定（zone 净出口 → 一级网；净进口 ← 一级网）保证 **DAG + 每节点精确守恒**；
  换热站损从一级网侧出边（一级网出入平衡 = 0）。
- `SankeyChart` 升级**多层布局**（最长路径分层 + 层内按值堆叠 + 节点类型着色）——
  通用渲染器，ComparePanel 归因图（2 层）与系统能流图（5 层）共用。
- `app/energy-flow` 页面（**独立模块，非 ComparePanel 内嵌**，TabNav 新 tab
  "系统能流图"）：场景选择 → 全季操作 LP → 能流图 + 总量/效率统计 + 守恒徽章
  + 管段明细表（输送/管损/泵耗）+ **成本构成叠加**（管径 CAPEX/泵耗年成本）
  + **多方案对比**（Pareto 端点/基线场景——对比表 + 双 Sankey）。
- `lib/api.ts` `runOperation`（DIRECT_API 直连——全季操作 LP 超 Next 代理 30s）。
- 测试：jest 59 全绿（flows 构造守恒边集/损失边/无孤立节点/DAG + SankeyChart
  多层 + runOperation wire）+ tsc --noEmit 零错误。

## 3. virtual-small-001 实测（全季操作 LP，IPM 82.4s，3625h）

| 能流项 | 值 | 说明 |
|---|---|---|
| 源出力（供热季总） | **413.43 万 MWh**（4,134,327） | coal_chp 400.49 万 + gas_boiler 12.94 万；air_source_hp/solar/biomass/electric 空 |
| 需求送达 | **406.36 万 MWh**（4,063,639） | 含 C7 建筑热动态修正 |
| 管损 | **1,743 MWh** | 6 管合计，占源出力 0.042% |
| 换热站损 | 0 | virtual-small 无换热站配置 |
| 储充 / 储放 | 38.49 万 / 31.59 万 MWh | pit_storage + water_tank 四区 |
| 储净 | **净充 6.89 万 MWh**（−68,945） | 储循环能量 31.59 万 MWh |
| 泵耗电 | **2,303 MWh** | 电侧输入（电网泵电 → 泵耗） |
| 守恒残差 | **−5.9e-9 MWh**（balanced ✓） | C2 季节总合精确成立 |

**效率指标**（analysis 同口径）：

| 指标 | 值 |
|---|---|
| 输配效率 1 − (管损+换热站损)/源出力 | **99.96%** |
| 系统效率 需求/源出力 | **98.29%** |
| 泵耗电热比 | **0.056%** |

**管段能流**（6 管环状一级网）：

| 管段 | 方向 | 输送 [MWh] | 管损 [MWh] | 泵耗 [MWh] |
|---|---|---|---|---|
| p0 | 0→1 | 98,800 | 152.3 | 241.8 |
| p1 | 1→2 | 118,281 | 179.1 | 412.5 |
| p2 | 0→3 | 8,430 | 349.7 | 92.3 |
| p3 | 2→3 | 1,321 | 496.4 | 20.5 |
| p4 | 0→2 | 629 | 247.6 | 4.9 |
| p5 | 1→3 | 247,373 | 317.8 | 1,531.4 |

**成本构成叠加**（投资 LP 同管线，S1 T5 口径）：

| 项 | 值 | 说明 |
|---|---|---|
| pipe_capex_CNY（年化管径 CAPEX） | **126.3 万元**（1,263,228） | 占目标 0.097% |
| pump_cost_CNY（泵耗年成本） | **376.9 万元**（3,768,534） | 占目标 0.29% |

## 4. 答辩截图素材清单

1. `/energy-flow` 页面主图：全季能流 Sankey（源→一级网→zone→需求/储 +
   管损/换热站损/泵耗损失边）+ 守恒徽章（残差 −5.9e-9 MWh）——评分标准 3
   "系统能流图"直接证据。
2. 总量/效率统计卡：源出力 413.43 万 MWh、输配效率 99.96%、系统效率 98.29%。
3. 成本构成叠加卡：管径 CAPEX 126.3 万 + 泵耗年成本 376.9 万（管网成本可视化）。
4. 管段明细表：6 管输送/管损/泵耗（环状一级网逐管能流）。
5. 多方案对比表：Pareto 端点/基线场景并排（源出力、需求、管损率、输配/系统
   效率、泵耗）。

> 截图环境：`npm run dev` + orchestration :8002；xian 全季操作 LP ~28min——
> 演示/截图用 virtual-small-001（82.4s）。next build 在 worktree 因
> node_modules 符号链接跨根被 Turbopack 拒绝（构建环境限制，webpack 通道可用）。
