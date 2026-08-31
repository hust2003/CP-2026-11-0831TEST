# S11 Spec — 系统能流图：确认与补全

> 日期: 2026-08-05 | 总设计: 2026-08-05-network-restructure-design.md 批次 D | 依赖: S1 结果结构后

## 1. 目标

评分标准 3 明示"系统能流图"。v2 改判（P1-5）：现状 SankeyChart **是通用渲染器**，
ComparePanel 中 flows 仅为 routeType→成本/排放**归因图**（ComparePanel.tsx:63-66），
**不是源→网→荷→储→损的系统能流图**——S11 是**构建型**任务（与总设计批次 D 定位一致）：
能流数据契约 + flows 构造层 + 页面接入（渲染器复用）。

## 2. 事实基础（2026-08-05 实证）

- frontend/components/charts/SankeyChart.tsx 存在（flows 驱动，通用可复用）；
  ComparePanel.tsx:6,155 引用（归因用途）；charts/index.ts 导出
- 现有图表全家：Sankey/Heatmap/LoadDuration/Pareto/Cost/Dispatch/TechMix/Storage/
  Capacity/Emission/BenchmarkRadar/Comparison/PipeSizing
- S1 重构后：成本构成新增管径 CAPEX + 泵耗；管网流 q± → 能流数据源
- **能流数据契约不存在（v2 P1-5 前置项）**：源出力（逐时）/管网损失/储充放/泵耗/需求
  的汇总结构在结果输出中尚无定义

## 3. 规格

### 3.1 能流数据契约（前置项，S1/S2 交付接口之一）

- 后端结果结构增 `energy_flow` 汇总：按源类型/管段/储/需求的**供热季总能量**（MWh）
  + 损失（管损/泵耗/换热站损）——由 S1 结果（q±/x_out/x_chg/x_dis）聚合生成
  （analysis/ 纯函数 + API schema + frontend/types 同步）

### 3.2 flows 构造层 + 页面接入

- frontend：`lib/` 或 charts 层构造 flows（源→一级网→zone→需求/储，含损失边）→
  SankeyChart 渲染；结果页独立能流图模块（非 ComparePanel 内嵌）
- 展示增强：多方案能流对比（Pareto 端点）、成本构成叠加（管径 CAPEX 可视化）
- 答辩截图素材

## 4. 验收标准

1. 能流图全环节呈现（源/网/荷/储/损失），S1 后数据源适配
2. 前端页面走查（截图确认）+ tsc/jest 绿
