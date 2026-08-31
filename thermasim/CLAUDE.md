# CLAUDE.md — thermasim/

数据生成与仿真响应**纯库**（零 HTTP）——由 orchestration 进程内驱动，与 thermanexus 零交叉依赖。本文件是 agent 开发 thermasim/ 模块时的唯一上下文入口。

## 依赖规则

```
thermasim/ 只依赖:
  - contracts/       (共享 Pydantic schemas + ModelInput)
  - NumPy            (数值计算)
  - SciPy            (物理模型求解)

thermasim/ 禁止:
  - import thermanexus/  (任何子包——零例外)
  - import orchestration/ (组合只发生在 orchestration 内部)
  - import Pyomo         (仿真不用 LP)
  - import PyTorch       (当前阶段不用 NN)
```

thermasim 与 thermanexus 互不 import——组合由 orchestration 完成（`orchestration/backends/thermasim.py` 直接驱动 `SimulationEngine`，零 HTTP）。

无独立启动命令（纯库）——原 HTTP 端点（`/scenario/generate`、`/simulate/*`）已并入 orchestration/api（:8002，见 `orchestration/CLAUDE.md`）。

## 模块清单

| 模块 | 职责 | 状态 |
|------|------|------|
| `models/rc_network.py` | 2R1C 建筑热模型 | ✅ |
| `models/hydraulics.py` | 非线性管网水力学 | ✅ |
| `simulation/building.py` | 建筑热动态仿真（per-archetype 聚合路径） | ✅ |
| `simulation/building_ensemble.py` | 向量化 2R1C——每栋独立 RC 批量步进 + occupancy 时变内热（`step(occupancy)`）+ DHW 小时负荷（`dhw_hourly_load_mw`，惰性缓存） | ✅ |
| `simulation/engine.py` | 仿真引擎主循环（occupancy/DHW 接线：season 由 T_amb 判定、DHW 仅诊断口径 total_demand） | ✅ |
| `simulation/network.py` | 管网流量/压力仿真 | ✅ |
| `simulation/noise.py` | 传感器噪声模型 | ✅ |
| `simulation/source.py` | 热源出力仿真 | ✅ |
| `simulation/storage.py` | 储热充放仿真 | ✅ |
| `generation/demand.py` | 热负荷数据生成 | ✅ |
| `generation/pipeline.py` | 数据生成编排 | ✅ |
| `generation/scenario.py` | 场景 JSON 生成 | ✅ |
| `generation/weather.py` | 气象数据生成 | ✅ |
| `data/composer_bridge.py` | gpkg buildings 层 → BuildingSpec（21 项逐栋热工列映射；tn_C 等 None 语义字段**不得进 _DEFAULTS**） | ✅ |

## 公共导入

所有 thermasim 模块从 contracts/ 顶层 import（如 `from contracts import ScenarioModel, ARCHETYPES`），不再从 `config.schema` 导入。

## 双功能面

1. **数据生成**（离线）——产出 scenario JSON + demand/weather/price 数组
2. **MPC 仿真响应**（在线）——接收 thermanexus MPC 的 `ControlCommand`，推进系统状态，返回 `Observation`；由 orchestration 进程内驱动（in-process，零 HTTP）

## 场景加载

场景 JSON 文件存储在 `data/derived/{scenario_id}/scenario.json`（新约定），由 `orchestration.api.routes._paths.scenario_path()`（re-export 自 `thermanexus.data.paths`）定位。

旧路径 `data/composed/{scenario_id}.json` 已不再使用（迁移脚本：`scripts/migrate_scenarios.py`）。

## 与 thermanexus 的异构性

thermasim 的物理模型有意不同于 thermanexus 内部模型：
- thermanexus: 1R1C 建筑 + 分段线性化管网
- thermasim: 2R1C 建筑 + 非线性管网水力学

参数独立标定、互不依赖。此异构性是 MPC 鲁棒性验证的基础。

## 逐栋热工参数消费（2026-08-10 spec）

- `composer_bridge.py` 映射 gpkg 新列（U_roof/SHGC/ACH 真实值替换默认 0.5/0.5/0.5；building_type/era/climate_zone 修复列）；**tn_C/thermal_mass/internal_gains/persons/dhw_unit/schedule_seed/design_flow 缺列保持 None**（None → envelope_to_rc 查表回退）
- `BuildingEnsemble` 按 (season, weekday) 惰性缓存 occupancy 矩阵与 DHW 向量（`contracts.schedule` 确定性重建；seed=None 无扰动）
- **DHW 仅诊断口径**：并入 `total_demand`，不参与源侧出力与 GS 迭代（v1 裁剪；二期需回水混合/换热器物理通道）
- 保持异构：`envelope_area` 标定不改，只换 U 值为 composer 真实逐栋值

## 上下文引用

- 全局约定 → [../CLAUDE.md](../CLAUDE.md)
- contracts → [../contracts/CLAUDE.md](../contracts/CLAUDE.md)
- thermanexus → [../CLAUDE.md](../CLAUDE.md) (无依赖关系，仅参考)
