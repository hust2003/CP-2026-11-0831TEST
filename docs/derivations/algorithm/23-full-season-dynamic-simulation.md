# 23 — 全季节动态仿真统一架构：投资 LP → 运行 LP → thermasim 2R1C → 后处理

> 与推导体系的关系：推导 03 建立两阶段分解框架（投资 LP 典型日 → 运行 LP 全季）；推导 09 建立 MPC 闭环的 thermasim 驱动协议（`SimulatorBackend`）；推导 24 建立跨典型日 SOC 结转。本推导将三者统一为**单一 3648h 闭环轨迹 pipeline**——运行 LP 逐时调度映射为 thermasim 边界条件，2R1C 物理仿真替代 LP 的 1R1C 舒适约束作为"真值"，后处理产出过欠热统计 / 源荷匹配 / 经济指标。
>
> 状态：✅ 设计（2026-08-17）· 实现阶段 Sprint 7–8

## 问题

赛题要求"供暖季逐时供需平衡计算"（~3648 h）。现有两套独立系统：

1. **运行 LP**（`thermanexus/optimization/operation.py`）：全季 ~3648 h 逐时调度 `x_out[t,i,z]`，含 1R1C 舒适约束 C7（`[T_min, T_max]` 硬约束）。LP 的室内温度是**优化变量**（满足约束即可），不是物理响应。
2. **thermasim 引擎**（`thermasim/simulation/engine.py`）：2R1C 瞬态引擎，5 min 步长，Gauss-Seidel 耦合热源/管网/储热/建筑。仅在 MPC 闭环（48h 滚动时域）中使用，**从未全季连续运行**。

二者未统一为单一 3648 h 闭环轨迹。后果：
- LP 调度从未经过物理仿真验证——1R1C 舒适约束的"可行解"在 2R1C 物理下是否真正可行，未知。
- 赛题要求的"逐时供需平衡"只能给出 LP 的 `supply − demand = 0`（约束满足），不能给出真实的室内温度轨迹、过欠热小时数、管网热损。
- 后处理指标（过欠热统计 `oversupply.py`、源荷匹配 `matching.py`）当前消费 LP 输出，无法消费物理仿真轨迹。

**目标**：设计单一入口 → 3648 h 轨迹输出的统一 pipeline，向后兼容现有 LP 与 thermasim 独立运行能力。

---

## 1 符号定义

沿用推导 03 / 09 / 24 的符号体系，并引入 thermasim 物理量。

### 1.1 索引与集合

- $t \in \mathcal{T} = \{0, 1, \ldots, T-1\}$：全季小时索引，$T \approx 3648$（151 天 × 24 h）
- $i \in \mathcal{I}$：热源索引，|I| ∈ {8, …, 14}
- $s \in \mathcal{S}$：储热装置索引，|S| ∈ {2, …, 5}
- $z \in \mathcal{Z}$：热力分区索引，|Z| ∈ {4, …, 6}
- $b \in \mathcal{B}_z$：zone $z$ 内的建筑索引
- $p \in \mathcal{P}$：管段索引

### 1.2 LP 决策变量（运行 LP 输出）

- $P_{i,z}[t]$：热源 $i$ 在 hour $t$ 向 zone $z$ 的出力 [MW]（= `x_out[t,i,z]`）
- $Q_{c,s,z}[t]$、$Q_{d,s,z}[t]$：储热 $s$ 在 zone $z$ 的充/放热率 [MW]
- $\text{SOC}_{s,z}[t]$：储热 $s$ 在 zone $z$ 的储能状态 [MWh]
- $T^{\text{LP}}_{\text{indoor},z}[t]$：LP 室内温度变量 [°C]（C7 约束）

### 1.3 thermasim 物理量

- $\mathbf{u}[t] = (\mathbf{u}^{\text{src}}[t], \mathbf{u}^{\text{sto}}[t])$：`ControlCommand`——热源设定点 + 储热命令
- $\mathbf{y}[t] = (T^{\text{sim}}_{\text{indoor},z}[t], T_{\text{ret},z}[t], Q^{\text{sim}}_z[t], \ldots)$：`Observation`——物理响应
- $\mathbf{x}^{\text{th}}[t]$：引擎内部状态（管壁温度、储热层温度、建筑 RC 节点温度）——跨步持续
- $T^{\text{sim}}_{\text{indoor},z}[t]$：2R1C 物理室内温度 [°C]（**真值**，替代 LP 变量）
- $Q^{\text{sim}}_z[t]$：2R1C 物理热需求 [MW]（含太阳得热、内热、渗透的真实响应）

### 1.4 气象与边界

- $T_{\text{amb}}[t]$：室外温度 [°C]（`WeatherProfile.T_ambient`）
- $\text{GHI}[t]$：全局水平辐照度 [W/m²]
- $\Delta t^{\text{LP}} = 1$ h：LP 时间步长
- $\Delta t^{\text{sim}}$：thermasim 时间步长 [h]（全季模式 = 1 h，与 LP 对齐）

---

## 2 Pipeline 架构

### 2.1 单一入口

```
run_full_season_simulation_pipeline(scenario_id, ..., dt_sim_min=60) -> FullSeasonResult
```

返回 `FullSeasonResult`（TypedDict），包含 3648 h 轨迹 + 统计指标 + 经济指标。

### 2.2 五阶段流水线

```
┌─────────────────────────────────────────────────────────────────────────┐
│  run_full_season_simulation_pipeline(scenario_id)                       │
│                                                                         │
│  ① 投资 LP（典型日, ~288 h）                                          │
│     → capacities, storage_capacities, initial_soc, pipe_diameter_mm     │
│     [现有: solve_investment, 复用 run_operation_pipeline 第 1 步]        │
│                                                                         │
│  ② 运行 LP（全季, 3648 h）                                            │
│     → P_i,z[t], Q_c/d,s,z[t], SOC_s,z[t]                             │
│     [现有: build_operation_model + solve, 复用 run_operation_pipeline]    │
│                                                                         │
│  ③ LP → thermasim 映射                                                  │
│     → ControlCommand 序列 u[0..T-1]                                     │
│     [新增: _map_dispatch_to_control_commands]                             │
│                                                                         │
│  ④ thermasim 全季驱动（3648 步, dt_min=60）                            │
│     → Observation 序列 y[0..T-1] + 引擎状态轨迹                        │
│     [扩展: SimulationEngine.run_batch / 全季连续运行]                      │
│                                                                         │
│  ⑤ 后处理统一输出                                                       │
│     → 3648 h 轨迹 + 过欠热统计 + 源荷匹配 + 经济指标                   │
│     [现有: oversupply.zone_summary, matching.source_load_matching,       │
│           economics.cost_breakdown — 纯函数，零 Pyomo]                    │
└─────────────────────────────────────────────────────────────────────────┘
```

### 2.3 向后兼容保证

- 阶段 ①② 完全复用 `run_operation_pipeline()`——不修改任何现有接口。
- 阶段 ④ thermasim 全季驱动是**新增能力**，不改变现有 `SimulationEngine.step()` 的 MPC 闭环行为。
- 现有 `run_mpc_closed_loop_pipeline()` 的 48h 滚动时域路径**零改动**。

---

## 3 LP → thermasim 接口映射

本节是全 pipeline 的核心。运行 LP 的逐时调度必须映射为 thermasim 的 `ControlCommand` 边界条件。

### 3.1 热源出力映射

LP 变量 $P_{i,z}[t]$ 是 per-source per-zone 的。thermasim 的 `HeatSourceModel` 是 node-level（一个热源位于一个管网节点，不区分 zone）。映射为** zone 聚合**：

$$u^{\text{src}}_i[t] = \sum_{z \in \mathcal{Z}} P_{i,z}[t] \quad \text{[MW]}$$

**物理含义**：LP 的 per-zone 出力是"生产决策"——热源 $i$ 总共生产多少热、分配给哪些 zone。thermasim 的管网模型（`NetworkSimulator`）负责将节点出力水力分配到各 zone。因此 zone 聚合是正确的抽象层级——LP 决定"生产多少"，管网决定"怎么流"。

**定理 1（映射能量守恒）**。若运行 LP 满足 C2 节点热平衡约束（`thermal_balance`），则映射后的热源总出力等于 LP 计划总需求：

$$\sum_{i} u^{\text{src}}_i[t] = \sum_{i,z} P_{i,z}[t] = \sum_{z} D_z[t]$$

其中 $D_z[t]$ 是 LP 的 zone $z$ 热需求（`demand[t,z]`）。

*证明*。C2 约束要求每个 hour 的节点热平衡：$\sum_i P_{i,z}[t] + \text{storage net} + \text{pipe terms} = D_z[t]$。对 zone 求和即得。∎

**工程含义**。映射不引入能量误差——thermasim 的输入热量 = LP 的计划热量。后续的过欠热统计差异完全来自**物理响应与 LP 近似的偏差**（1R1C vs 2R1C、太阳得热随机性、管网热损），而非映射本身。

### 3.2 储热命令映射

LP 储热变量 $Q_{c,s,z}[t]$、$Q_{d,s,z}[t]$ 是 per-zone 的。thermasim 的 `LayeredStorage` 是 node-level。映射为净充放：

$$u^{\text{sto}}_s[t] = \sum_{z \in \mathcal{Z}} \left(Q_{c,s,z}[t] - Q_{d,s,z}[t]\right) \quad \text{[MW]}$$

正值 = 充热，负值 = 放热，与 `ControlCommand.storage_commands` 的符号约定一致（+充 −放）。

**注意**：储热 SOC 的初始化需要特殊处理（见 § 4.3）。

### 3.3 气象边界条件

LP 不逐时读取气象（气象通过 `ModelInput` 的 `T_ambient` 数组静态注入）。thermasim 每步读取 `WeatherProfile`。映射为：

$$T_{\text{amb}}^{\text{sim}}[t] = T_{\text{amb}}^{\text{LP}}[t], \quad \text{GHI}^{\text{sim}}[t] = \text{GHI}^{\text{LP}}[t]$$

即**同源同值**——同一 `WeatherProfile` 对象传入 LP（经 `ModelInput`）和 thermasim（经 `SimulationEngine.__init__`）。

### 3.4 映射的完备性

**命题 1（控制完备性）**。运行 LP 的决策变量集合 $\{P_{i,z}[t], Q_{c,s,z}[t], Q_{d,s,z}[t]\}$ 通过 § 3.1–3.2 的聚合映射，唯一确定 thermasim 的 `ControlCommand` 序列 $\mathbf{u}[0..T-1]$。

*证明*。`ControlCommand` 由 `(source_setpoints, storage_commands, pump_speeds)` 三元组构成。`source_setpoints` 由 § 3.1 确定，`storage_commands` 由 § 3.2 确定。`pump_speeds` 不在 LP 决策中——thermasim 的管网模型根据流量-压力平衡自主决定泵速（`NetworkSimulator` 内部），LP 不控制泵速。∎

**讨论**。泵速不由 LP 决定，这是正确的解耦——LP 假设管网水力可行（C2 节点平衡 + `pipe_flow` 管容约束），thermasim 验证水力可行性并自主调节泵速。若 thermasim 发现 LP 调度下水力不可行（超压/欠压），这是 LP 近似误差的一部分，由后处理诊断捕获。

---

## 4 thermasim 全季节驱动扩展

### 4.1 3648 h 连续运行方案

现有 `SimulationEngine.step()` 是单步推进（`self._timestep += 1`）。全季驱动需要：

**方案 A（推荐）：`run_batch(commands, n_steps)` 包装器**

在 `SimulationEngine` 新增方法：

```python
def run_batch(
    self,
    commands: Sequence[ControlCommand],
) -> list[Observation]:
    """顺序推进多步，每步使用对应的 ControlCommand。

    引擎状态（管壁温度、储热层、建筑 RC）跨步持续传递——
    这是全季连续运行的核心：状态不重置。
    """
    observations = []
    for cmd in commands:
        obs = self.step(cmd)
        observations.append(obs)
    return observations
```

**关键**：`run_batch` **不重置引擎状态**——`self._timestep` 持续递增，`self._last_node_temperatures` / `self._last_storage_soc` 持续传递。这与 MPC 闭环的 `step()` 行为一致（MPC 也是连续 `step` 不重置），只是把"控制器实时出命令"替换为"预先生成的 LP 命令序列"。

**方案 B（备选）：分段运行 + checkpoint**

将 3648 h 分为 $M$ 段（如 $M = 12$，每段 304 h ≈ 12.7 天），每段独立 warm-up 后运行。**不推荐**——分段 warm-up 引入段间 SOC/温度跳变，破坏连续性。

### 4.2 步长选择

| 模式 | dt_min | 步数 | 用途 |
|------|--------|------|------|
| MPC 闭环 | 60 min | 48 | 实时控制 |
| **全季仿真** | **60 min** | **3648** | **本 pipeline** |
| 精细仿真 | 5 min | 43800 | 单日校准 |

**定理 2（步长对齐收敛）**。设 LP 的 1R1C 模型与 thermasim 的 2R1C 模型在相同边界条件下，当 $\Delta t^{\text{sim}} = \Delta t^{\text{LP}} = 1$ h 时，二者的室内温度轨迹差异 $\delta T_z[t] = |T^{\text{LP}}_{\text{indoor},z}[t] - T^{\text{sim}}_{\text{indoor},z}[t]|$ 的上界由 1R1C→2R1C 的模态截断误差决定（推导 A4）：

$$\max_t \delta T_z[t] \leq \epsilon_{\text{RC}} \cdot \frac{\Delta Q_{\max}}{C_{\text{air},z}} \cdot \Delta t^{\text{sim}}$$

其中 $\epsilon_{\text{RC}}$ 是 2R1C 第二特征模态的截断能量比（< 5%，推导 A4），$\Delta Q_{\max}$ 是最大净热流变化，$C_{\text{air},z}$ 是 zone $z$ 的室内空气热容。

**工程含义**。$\Delta t^{\text{sim}} = 1$ h 时，$\delta T_z$ 的典型值 < 0.5–1°C（与推导 A4 的 5–12% 年需求偏差一致）。步长不引入额外误差。

### 4.3 SOC 初始化与跨典型日结转

**SOC 初始化**。运行 LP 的 `initial_soc`（投资 LP 首典型日 SOC，C13 循环闭合）必须注入 thermasim 的 `LayeredStorage`。

当前 `LayeredStorage` 的 SOC 在 `__init__` 中初始化为 0（或默认值）。需要扩展：

```python
# thermasim/simulation/storage.py — 扩展点 ES-1
class LayeredStorage:
    def set_initial_soc(self, soc_mwh: float) -> None:
        """注入初始 SOC [MWh]——全季节 pipeline 的 LP→thermasim 映射用。"""
        self._soc = clamp(soc_mwh, 0.0, self._capacity_mwh)
```

映射：`storage.set_initial_soc(initial_soc[s][z])`——对每个 storage 装置，从运行 LP 的 `x_soc[T.first(), s, z]` 取值注入。

**跨典型日 SOC 结转**。这是全季节 pipeline 相对投资 LP 的**关键优势**：

- 投资 LP 用 C13 约束的离散递推 $\text{SOC}_{s,k+1,0} = \phi_{s,k} \cdot \text{SOC}_{s,k,23}$ 近似跨日结转（推导 24）。
- thermasim 全季连续运行**无需显式跨日结转**——引擎状态（储热层温度分布）跨步持续，SOC 由 `LayeredStorage.step()` 的积分自然推进。

**命题 2（SOC 精度优势）**。thermasim 的全季连续 SOC 轨迹 $\text{SOC}^{\text{sim}}_s[t]$ 比运行 LP 的 $\text{SOC}^{\text{LP}}_s[t]$ 更精确，因为：
1. 连续积分 vs 离散递推：thermasim 在每个 $\Delta t^{\text{sim}}$ 内精确积分自放热衰减 $e^{-\sigma_s \Delta t}$，LP 用小时级离散化近似。
2. 无典型日近似：LP 的 C13 假设每个典型日代表 $w_k \cdot D$ 个连续日历日，thermasim 无此假设。

### 4.4 Warm-up 策略

全季运行前的 warm-up目标：建立合理的初始状态（管壁温度、建筑围护结构温度、储热层温度），避免首步瞬态伪影。

**推荐方案：首日前置 warm-up（24 h）**

```
  warm-up 24h（第 0 日的 LP 命令重复 24 步）
  → 丢弃 warm-up 观测
  → 正式运行 3648 h（引擎状态不重置）
```

**理由**：
- 用 LP 第 0 日的调度作为 warm-up 命令（非零命令），使建筑/管网/储热在真实工况下预热。
- 24 h warm-up 后，管壁温度趋近稳态（推导 C1 的指数衰减时间常数 $\tau = C_{\text{pipe}} / (UA)_{\text{insul}}$，典型值 2–6 h）。
- 引擎状态不重置——warm-up 的终态 = 正式运行的初态。

**备选**：`engine.warm_up(hours=72)` 的零控制自由运行（现有 MPC 路径）。**不推荐**——零控制使建筑漂到室外温度，与 LP 调度下的真实工况不一致，正式运行首步会有大瞬态。

### 4.5 性能估计

**定理 3（全季节运行时间上界）**。设单步 `step()` 耗时 $\tau_{\text{step}}$（含 Gauss-Seidel 收敛迭代），则 3648 h 全季运行耗时：

$$T_{\text{season}} = 3648 \cdot \tau_{\text{step}} + 24 \cdot \tau_{\text{step}} \quad \text{(含 warm-up)}$$

对典型场景（|Z|=6, |B|=1000 栋, |P|=200 管段），$\tau_{\text{step}} \approx 10$–$50$ ms（向量化 2R1C + 管网 Gauss-Seidel），$T_{\text{season}} \approx 40$–$200$ s。

**工程含义**。全季节运行在合理分钟内完成，可集成到 `/optimize` 后处理或独立 `/fullseason` 端点。对 SLURM 批量运行（多场景 × 多气候年）也友好。

---

## 5 后处理统一输出格式

### 5.1 3648 h 轨迹（原始数据）

从 `Observation` 序列 $\mathbf{y}[0..T-1]$ 提取：

| 轨迹键 | 来源 | 单位 | 维度 |
|--------|------|------|------|
| `T_indoor[zone]` | `Observation.zone_indoor_temps` | °C | [T] |
| `T_supply[node]` | `Observation.node_temperatures` | °C | [T] |
| `T_return[zone]` | 引擎 `_last_zone_indoor` / 管网回水 | °C | [T] |
| `Q_zone[zone]` | `BuildingEnsemble.step` 的 `Q_zone` | MW | [T] |
| `Q_demand[zone]` | zone 热需求（含 DHW） | MW | [T] |
| `source_output[source]` | `HeatSourceModel.step` 的 `actual_output` | MW | [T] |
| `storage_soc[storage]` | `Observation.storage_soc` | MWh 或 [0,1] | [T] |
| `pipe_flow[pipe]` | `Observation.pipe_flows` | kg/s | [T] |

### 5.2 过欠热统计

调用现有纯函数 `oversupply.zone_summary`：

```python
from thermanexus.analysis.oversupply import zone_summary

summary = zone_summary(
    zone_temps={z: T_indoor[z] for z in zone_ids},
    t_upper=24.0,  # 后验校验带（非 LP 的 C7 约束带）
    t_lower=18.0,
)
```

**语义区分**（重要）：
- LP 的 C7 舒适约束带 `[T_min, T_max]`（默认 18–22°C）是**优化时硬约束**。
- 后验校验带 `[18, 24]$°C（`oversupply` 默认）是**仿真后验收区间**——允许 22–24°C 的合理过热（如 CHP 余热导致），但标记 > 24°C 为过供热。

### 5.3 源荷匹配度

调用现有纯函数 `matching.source_load_matching`：

```python
from thermanexus.analysis.matching import source_load_matching

matching = source_load_matching(
    dispatch={src: source_output[src] for src in source_ids},  # flat shape
    demand=demand_matrix,  # [T, Z] or [T]
    source_ids=source_ids,
    zone_ids=zone_ids,
)
```

**新增**：可对比 LP 计划出力 vs thermasim 实际出力的偏差 $\Delta P_i[t] = P^{\text{LP}}_i[t] - P^{\text{sim}}_i[t]$，作为"调度执行率"指标。

### 5.4 经济指标

复用现有 `economics.cost_breakdown` + `economics.levelized_cost_of_heat`：

```python
from thermanexus.analysis.economics import cost_breakdown, levelized_cost_of_heat

# 用 thermasim 实际总供热量（非 LP 计划量）
result_for_analysis = {
    "total_cost": lp_objective,  # LP 目标值（年化成本）
    "total_heat_delivered_mwh": sum(sum(Q_zone[z]) for z in zones) * dt,
    "dispatch": source_output,  # thermasim 实际出力
    "capacities": capacities,
}
cb = cost_breakdown(result_for_analysis, config)
lcoh = levelized_cost_of_heat(result_for_analysis, config)
```

### 5.5 统一输出结构

```python
class FullSeasonResult(TypedDict):
    # 标识
    scenario_id: str
    status: str  # "ok" | "infeasible" | "error"
    season_hours: int  # 3648

    # LP 结果（复用 run_operation_pipeline 输出）
    lp_result: dict  # run_operation_pipeline 的完整返回

    # 3648 h 轨迹
    trajectory: dict[str, dict[str, list[float]]]  # 见 § 5.1

    # 后处理统计
    oversupply: dict  # oversupply.zone_summary 输出
    source_load_matching: dict  # matching.source_load_matching 输出
    supply_gap: dict  # supply_gap.over_under_supply_mwh 输出

    # 经济指标
    cost_breakdown: dict | None
    lcoh_cny_per_mwh: float | None

    # 性能
    lp_solver_time_s: float
    sim_wall_time_s: float  # thermasim 全季运行实测耗时
```

---

## 6 与 orchestration/core/flows/ 的集成点

### 6.1 新增模块/函数

| 扩展点 | 位置 | 类型 | 说明 |
|--------|------|------|------|
| **EP-1** | `orchestration/core/flows/simulation.py` | 新增 `run_full_season_simulation_pipeline()` | 单一入口，五阶段编排 |
| **EP-2** | `orchestration/core/flows/simulation.py` | 新增 `_map_dispatch_to_control_commands()` | LP → ControlCommand 序列映射 |
| **EP-3** | `orchestration/api/routes/fullseason.py` | 新增路由 | `POST /fullseason` 端点 |
| **EP-4** | `orchestration/api/schemas.py` | 新增 `FullSeasonResult` schema | camelCase 响应模型 |

### 6.2 thermasim 扩展点

| 扩展点 | 位置 | 类型 | 说明 |
|--------|------|------|------|
| **ES-1** | `thermasim/simulation/storage.py` | `LayeredStorage.set_initial_soc()` | 注入 LP 初始 SOC |
| **ES-2** | `thermasim/simulation/engine.py` | `SimulationEngine.run_batch()` | 批量连续运行包装器 |
| **ES-3** | `thermasim/simulation/engine.py` | `SimulationEngine.trajectory_arrays()` | 从 Observation 序列提取轨迹矩阵 |

### 6.3 向后兼容机制

- `run_full_season_simulation_pipeline()` **内部调用** `run_operation_pipeline()` 完成阶段 ①②——不复制代码。
- `SimulationEngine.run_batch()` 是 `step()` 的纯包装——不修改 `step()` 的任何行为。
- 现有 `run_mpc_closed_loop_pipeline()` 的 48h 路径**零改动**——MPC 仍调用 `backend.step()` 单步推进。
- 新增 API 路由 `/fullseason` 是**附加端点**，不修改 `/optimize` `/operation` `/mpc/run`。

### 6.4 数据流总图

```
scenario.json
    │
    ▼
run_operation_pipeline(scenario_id)          ← 现有，复用
    │
    ├─ capacities, storage_capacities, initial_soc, pipe_diameter_mm
    ├─ LP dispatch P_i,z[t], Q_c/d,s,z[t], SOC_s,z[t]
    └─ hourly_balance, demand_matrix, ...
    │
    ▼
_map_dispatch_to_control_commands(...)       ← 新增 EP-2
    │
    └─ ControlCommand 序列 u[0..T-1]
    │
    ▼
SimulationEngine.run_batch(commands)         ← 新增 ES-2
    │
    └─ Observation 序列 y[0..T-1]
    │
    ▼
后处理（纯函数，零 Pyomo）                    ← 现有，复用
    │
    ├─ oversupply.zone_summary(T_indoor)
    ├─ matching.source_load_matching(dispatch, demand)
    ├─ supply_gap.over_under_supply_mwh(supply, demand)
    └─ economics.cost_breakdown / levelized_cost_of_heat
    │
    ▼
FullSeasonResult
```

---

## 7 可扩展性

### 7.1 小规模验证场景（2 zone × 24 h）

**目标**：验证 LP → thermasim 映射的正确性（非性能）。

```python
# tests/test_fullseason_pipeline.py
def test_2zone_24h_energy_conservation():
    """2 zone × 24 h 场景：thermasim 总供热量 = LP 计划总需求。"""
    result = run_full_season_simulation_pipeline(
        scenario_id="test-2zone-24h",
        dt_sim_min=60,
    )
    # 定理 1 验证：总供热量 = 总需求
    total_supply = sum(result["trajectory"]["source_output"][s][t]
                     for s in source_ids for t in range(24))
    total_demand = sum(result["lp_result"]["demand"][z][t]
                    for z in range(24) for t in range(24))
    assert abs(total_supply - total_demand) < 1e-3  # MWh
```

### 7.2 分段运行 + Checkpoint（未来）

对超大规模场景（|Z| > 20, |B| > 10000），3648 步可能内存溢出（Observation 序列 ~3648 × 每步 ~1 KB = 3.6 MB，可接受）。若需分段：

- 每 $N_{\text{seg}}$ 步保存引擎状态快照（`pickle` 或 `numpy` 存档）。
- 下一段从快照恢复（需 `SimulationEngine` 支持状态序列化——**当前不支持**，未来扩展）。

### 7.3 并行化（未来）

- **多场景并行**：不同 scenario_id 的全季节运行相互独立，可 SLURM 数组作业并行。
- **单场景内并行**：3648 步是串行依赖（状态跨步传递），不可并行。但建筑集群的 2R1C 步进已是向量化（`BuildingEnsemble` 内部）。

---

## 8 工程建议

### 8.1 实现顺序

1. **Sprint 7a**：`LayeredStorage.set_initial_soc()`（ES-1）+ `SimulationEngine.run_batch()`（ES-2）+ 2 zone × 24 h 验证测试。
2. **Sprint 7b**：`_map_dispatch_to_control_commands()`（EP-2）+ `run_full_season_simulation_pipeline()`（EP-1）+ 全场景集成。
3. **Sprint 8**：`/fullseason` API 路由（EP-3/EP-4）+ 前端轨迹可视化 + SLURM 批量运行脚本。

### 8.2 风险与缓解

| 风险 | 影响 | 缓解 |
|------|------|------|
| LP 调度在 2R1C 下不可行（过压/欠热） | 全季运行中断 | 后处理诊断：标记不可小时，回退到 LP 的 `slack_report` |
| 储热 SOC 漂移（LP vs thermasim 参数不一致） | SOC 轨迹分歧 | 统一参数源：thermasim 从 `StorageParams` 读取，与 LP 同源 |
| 全季运行超时（> 5 min） | 用户体验差 | dt_min=60 保证 < 200 s；超大规模场景走 SLURM |
| warm-up 首步瞬态伪影 | 首 1–2 h 数据不可信 | 丢弃 warm-up 观测；正式运行从第 25 h 开始 |

### 8.3 与现有 MPC 闭环的关系

本 pipeline 是**开环验证**（LP 调度 → 物理响应），MPC 闭环是**闭环控制**（观测回喂 → 重优化）。二者互补：

- 开环验证回答："LP 调度在物理下是否可行？"（赛题核心问题）
- MPC 闭环回答："有扰动时如何在线调整？"（先进控制展示）

MPC 闭环可复用本 pipeline 的 `run_batch` 和映射逻辑——MPC 的每步 `ControlCommand` 就是 LP 的逐时调度（只是 MPC 在线重算，本 pipeline 离线预生成）。

---

## 9 总结

本推导建立了全季节动态仿真的统一架构：

1. **单一入口** `run_full_season_simulation_pipeline()` 编排五阶段流水线。
2. **LP → thermasim 映射**（§ 3）：zone 聚合保持能量守恒（定理 1），控制完备（命题 1）。
3. **全季连续驱动**（§ 4）：`run_batch` 包装器 + dt_min=60 步长对齐 + 首日前置 warm-up + SOC 初始化注入。
4. **后处理统一输出**（§ 5）：3648 h 轨迹 + 过欠热统计 + 源荷匹配 + 经济指标，全部基于现有纯函数（零 Pyomo）。
5. **向后兼容**（§ 6）：复用 `run_operation_pipeline()` + 不修改 `step()` 的 MPC 行为。

**核心数学结论**：映射不引入能量误差（定理 1），步长对齐不引入额外误差（定理 2），thermasim 的连续 SOC 轨迹比 LP 离散递推更精确（命题 2），全季节运行在分钟级完成（定理 3）。
