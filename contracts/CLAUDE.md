# CLAUDE.md — contracts/

共享数据契约 + 共享基础设施——thermanexus、thermasim 和 composer 的公共类型语言与无依赖工具。本文件是 agent 开发 contracts/ 模块时的唯一上下文入口。

## 依赖规则

```
contracts/ 只依赖:
  - Pydantic v2      (BaseModel, Field, ConfigDict)
  - NumPy             (ModelInput 数值数组)
  - Python 标准库      (fingerprint.py: hashlib)

contracts/ 禁止:
  - import thermanexus/  (任何子包)
  - import thermasim/    (任何子包)
  - import fastapi       (数据契约独立于传输层)
```

contracts/ 是项目依赖图的根节点——thermanexus、thermasim 和 composer 均从 contracts/ import，contracts/ 不从任何项目包 import。`fingerprint.py` 提供 stdlib 级散列原语，供全项目派生缓存键（composer 跳过已生成城市、thermanexus 持久化缓存均基于此）。

## 模块清单

| 模块 | 职责 | 行数 |
|------|------|------|
| `scenario.py` | ScenarioModel 等场景配置 Pydantic 模型 + `scenario_to_config()` + BuildingStats（zone 聚合静态热指标，优化层预备） | ~1330 |
| `boundary.py` | WeatherProfile, DemandProfile, ElectricityPriceCurve | ~50 |
| `weather.py` | 气象预报契约——WeatherForecast（未来窗口 + source 标注，TAmbient/GHI 显式 alias；与 boundary.WeatherProfile 已知全量形态区分） | ~40 |
| `mpc.py` | ControlCommand, Observation, NoiseFlags — MPC 协议 | ~70 |
| `physical.py` | BuildingRecord, Demographics, EnergyPriceProfile — 物理世界数据（composer → forge） | ~360 |
| `archetypes.py` | ARCHETYPES, ARCHETYPES_ZONE_AGGREGATED — 权威建筑原型目录 | ~220 |
| `model_input.py` | ModelInput dataclass — 纯数据注入接口（NumPy；`cooling_mask` [T] 制冷段掩码 1=制冷，0.1.41；`slice_time()` 传播掩码段切片，0.1.42） | ~110 |
| `fingerprint.py` | `stable_hash()` — 无依赖确定性散列，用于派生缓存键 | ~60 |
| `schedule.py` | 时变需求曲线纯函数——occupancy_curve / dhw_hourly_factor（Σ=24）/ quality_adjust_curve / parse_design_temps + WEEKEND_FACTOR；seed 确定性重建，composer 生成 + thermasim 加载共享 | ~300 |
| `sim_spec.py` | 仿真物理契约——BuildingSpec（25 项逐栋热工字段，tn_C 等 11 字段 None 回退语义——含蓄冷 4 字段）+ envelope_to_rc（2R1C 参数，逐栋优先回退查表）+ SimSpec/DerivedDesign | ~810 |
| `pipe_physics.py` | 管道物理基座——DN 表 + 物性常数 + 水力公式 + `pipe_cost_cny_per_m`（幂律 `1.9829·D^1.2`，行业基准拟合 R²=0.997） | ~150 |

## 公开接口

contracts/ 对外暴露的全部符号见 `__init__.py` 的 `__all__`。thermanexus 和 thermasim 应从 contracts/ 顶层 import（`from contracts import ScenarioModel`），不直接从子模块 import。

schedule.py 的时变曲线函数从 contracts 顶层 import：`from contracts import occupancy_curve, dhw_hourly_factor, WEEKEND_FACTOR`（composer 的 building_factory 与 thermasim 的 BuildingEnsemble 均如此消费——纯函数模块，seed=None 返回未扰动基准曲线）。

## 历史说明

本包由原 `thermanexus/config/` 与 `contracts/` 合并而成（2026-07-17）。原 `thermanexus/config/models.py` 的 re-export 层已删除；原 `thermanexus/config/model_input.py` 移入本包；原 `config/schema.py` 的 ARCHETYPES 移入 `archetypes.py`。

## 上下文引用

- 全局约定 → [../CLAUDE.md](../CLAUDE.md)
- thermanexus → [../CLAUDE.md](../CLAUDE.md)
- thermasim → [../thermasim/CLAUDE.md](../thermasim/CLAUDE.md)
