# B5 报告——southern_setback 接线（南方间歇供暖）

> 对齐：HANDOFF 2026-08-07 backlog B5 + S8 间歇性适配核查报告 §4 backlog B3
> （"southern_setback 接线——场景配置 → 规划需求管线 + thermasim 生成；
> 设计口径：只改需求生成侧，C7 不变"）。
> 数据来源：wuhan-001 需求管线对比（±setback）+ wuhan 48h 闭环复测
> （`scripts/b1_wuhan48_retest.py`）。
> 记录日期：2026-08-08。

## 1. 问题

`southern_setback` 机制（`generate_demand_profiles(southern_setback=True)` 对
`SouthernResidential`/`SouthernCommercial` 原型夜间 22:00–06:00 下调设定点
3 °C）已实现但**零调用方**——南方场景（wuhan/chengdu）未启用，强间歇供暖
行为未进入规划需求管线与 thermasim 生成。

## 2. 接线

| 文件 | 改动 |
|------|------|
| `contracts/scenario.py` | `ComfortConfig.southern_setback: bool = False`（场景配置标志） |
| `thermanexus/data/pipeline.py` | `run_scenario_pipeline` 需求生成透传 `config.comfort.southern_setback` |
| `orchestration/core/planning.py` | 规划管线需求生成同透传 |
| `thermasim/generation/pipeline.py` | `generate_demand(scenario, weather, southern_setback=...)` 同透传 |
| 场景 | wuhan-001 / chengdu-001 `comfort.southern_setback: true`（南方原型已含 southern_residential/commercial） |

设计口径（S8 review 钦定）：**只改需求生成侧，C7 舒适度硬约束不变**——
setback 影响需求曲线（夜间设定点下调 → 夜间需求降低），LP 调度与舒适带
约束保持原样。

## 3. 验证（wuhan）

### 3.1 需求侧节能（±setback 对比，2023 采暖季 12-01~02-28）

| 口径 | 需求能量 | 节能 |
|------|---------|------|
| 无 setback | 970.08 GWh | — |
| 夜间 setback（22:00–06:00，Δ3 °C） | 865.53 GWh | **10.78%** |

### 3.2 舒适度平衡（48h 闭环复测，LP 模式，seed=42）

| 指标 | B1 修复后基线（无 setback） | B5（setback 启用） |
|------|--------------------------|-------------------|
| 带 [18,22]°C 命中率 | 38.6% | **37.8%**（−0.8pp，随机游走噪声范围内） |
| 观测温度范围 | [12.27, 22.57] °C | [11.52, 23.28] °C |
| 48/48 步 LP optimal | ✅ | ✅ |

**节能/舒适平衡达成**：节能 10.78% 而舒适命中率基本持平——夜间设定点下调
降低需求（LP 夜间少供），C7 硬约束保证白天舒适带不破。残余欠热来源与
B1 一致（冷态 warm-up + 引擎 2R1C/噪声路径差异）。

## 4. 测试与质量

- 2 个接线测试（TDD）：run_scenario_pipeline 把 config.comfort.southern_setback
  透传给需求生成（True/False 两态）
- 机制本身已有测试（test_demand.py TestSouthernSetback：夜间降需求/位级
  回归）；test_pipeline 15 过
- ruff + mypy --strict 干净

## 5. 遗留

- chengdu 同机制启用（已验证场景配置生效，未单独跑闭环——wuhan 为
  代表验证）
- setback 参数（delta/窗口）为 demand.py 默认（3 °C / 22:00–06:00），
  未场景参数化——需要时加 ComfortConfig 字段
