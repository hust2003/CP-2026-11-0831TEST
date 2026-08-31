# CLAUDE.md — thermanexus/

核心计算库——**纯库（零 HTTP，无 api/ 目录）**。依赖 contracts/，被
orchestration/ 进程内组合调用（唯一后端服务 :8002 在其上层）。本文件是 agent
开发 thermanexus/ 模块时的唯一上下文入口。

## 依赖规则

```
thermanexus/ 只依赖:
  - contracts/       (共享 Pydantic schemas——config/ 为其 re-export)
  - Pyomo + HiGHS    (LP + SOS2，无 MILP)
  - PyTorch / ONNX Runtime (control/ NN 推理与训练)
  - NumPy / SciPy / pandas 等第三方数值库

thermanexus/ 禁止:
  - import thermasim/    (零交叉——由 orchestration 进程内组合)
  - import orchestration/ (规则 8：组合只发生在 orchestration 内部)
  - import frontend/
  - import fastapi/uvicorn/httpx   (零 web 依赖——M4 重构后实证)
```

## 子包依赖图（权威）

```
config/       ← re-exports from contracts.scenario
physics/      ← depends only on config/
data/         ← depends on physics/ + config/
forge/        ← depends on config/ + physics/ + data/ (no import from optimization/)
optimization/ ← depends on config/ + physics/ (no import from data/ or forge/)
control/      ← depends on optimization/ + physics/
analysis/     ← depends on config/ (pure post-processing)
visualization/← depends on analysis/ (matplotlib only, NOT used by app)
```

## 模块清单

| 子包 | 职责 | 本地 CLAUDE.md |
|------|------|---------------|
| `physics/` | 物理模型（热源/管网/储热/分段线性化） | [physics/CLAUDE.md](physics/CLAUDE.md) |
| `data/` | 数据管线（weather/demand/聚类/ModelInput 装配/路径） | [data/CLAUDE.md](data/CLAUDE.md) |
| `forge/` | 场景构建与 derived 写盘 | [forge/CLAUDE.md](forge/CLAUDE.md) |
| `optimization/` | 连续优化引擎（投资/运行/MPC LP + 约束工厂） | [optimization/CLAUDE.md](optimization/CLAUDE.md) |
| `control/` | MPC 控制器 + NN 推理 | [control/CLAUDE.md](control/CLAUDE.md) |
| `analysis/` | 纯后处理（经济/排放/指标） | [analysis/CLAUDE.md](analysis/CLAUDE.md) |
| `visualization/` | matplotlib 出图（不进生产链路） | [visualization/CLAUDE.md](visualization/CLAUDE.md) |
| `competition/` | 赛题提交包（场景运行入口 + 研究报告 + 数据表） | — |
| `data_export/` | 赛题综合数据报表导出（31 张 CSV） | — |

## 与 orchestration 的关系

- orchestration/ 直接 import thermanexus 子包的 public API（optimization.solver、control.mpc、
  data.*、forge.derived_writer 等）——**本包不反向感知编排层**
- 流程编排（多阶段 pipeline、无解诊断、闭环）在 orchestration/core/，thermanexus 只提供单步能力
- 原 thermanexus/api/（HTTP 层）已于 M4 重构删除，路由迁至 orchestration/api/

## 超图三层分解（algorithm/12 + algorithm/21，2026-08-17）

与现有 investment/operation 两阶段分解**并行存在**的新路径——
城市级/区域级/用户级多尺度耦合优化：

| 模块 | 职责 | 关键推导 |
|------|------|---------|
| `optimization/hypergraph.py` | 三层子模型构建 + 耦合变量（`build_hypergraph_model`, `HypergraphModel`） | algorithm/12 |
| `optimization/coupling.py` | 块坐标下降 + ADMM 对偶更新（`solve_bcd`, `BCDConfig/BCDResult`） | algorithm/21 |
| `optimization/warmstart_mlp.py` | 纯 NumPy MLP 预测 BCD 初始解（`SimpleMLP`, `train_warmstart_mlp`） | algorithm/05 |

- **定位**：适用于需要多尺度耦合分析的场景；现有投资/运行 LP 接口零改动
- **与 _base_model 的关系**：不经过 `_build_base_model` + constraints/ 工厂——各层独立构建 Pyomo 模型（约束结构差异显著）
- **向后兼容**：完全向后兼容，现有调用路径不受影响
- **使用流程**：`build_hypergraph_model` → 可选 `train_warmstart_mlp` + `apply_warmstart_to_hypergraph` → `solve_bcd`
- **集成点**：投资 LP 的 `x_new` 注入城市级容量；运行 LP 的 `x_out` 校验用户级可行性（详见 `docs/derivations/algorithm/21-hypergraph-bcd-integration.md`）

## 关键约定（跨子包）

- **纯库纪律**：所有模块零 web 依赖；LP 构建/求解只经 `optimization/`
- **ModelInput 数据流**：`data/pipeline.assemble_model_input(config, weather, demand_dict, cluster_result)`
  ——四参齐备（仅传 config 会报 missing 2 required positional arguments）
- **SolveResult 访问**：dataclass 属性访问（`result.status`/`result.objective`），不可下标
- **典型日切片**：投资 LP 只用聚类典型日（~288h），运行 LP 用全时序（~3648h）——
  切分在调用方（orchestration/core/planning.py）完成
- **单位约定**：LP 域 = MW（2026-08-05 实证）——derived 物化不做 ×1000 换算
- **building_stats 装配**（2026-08-10）：forge `scenario_builder._map_building_stats` 读 composer meta.json → ScenarioModel.building_stats（zone 聚合设计热负荷/DHW/kr）——**LP 不消费，优化层预备**；空块/缺块 → None

## 环境变量

| 变量 | 默认 | 用途 |
|------|------|------|
| `THERMANEXUS_CONFIG_DIR` | `data/derived` | 场景根目录（测试隔离用） |
| `THERMANEXUS_MODEL_DIR` | `./models/` | ONNX 模型目录（control/ 推理） |

## 上下文引用

- 全局约定 → [CLAUDE.md](../CLAUDE.md)（根）
- 编排消费方 → [orchestration/CLAUDE.md](../orchestration/CLAUDE.md)
- 各子包开发约定 → 上表本地 CLAUDE.md
