# 22 —— 第四代供热（4GDH）低温网 + 双向流架构设计

> 与推导 A3 的关系：A3 从建筑侧证明了移除 $\max(\cdot,0)$ clamp 后 $Q_{\mathrm{net}}(t)$ 可取负值（产消者模式），且负需求不破坏 LP 凸性；本推导从**网络侧**完成 4GDH 的闭环——在 LP 中引入低温二次网拓扑、产消者反向注入变量、低温旁通判定，并证明其与现有 C2/C6/C14/C18 约束工厂的集成不破坏凸性。
>
> 交叉引用：A3（产消者指标 $\Pi(t)$ 与反向流 LP 凸性）；C2（节点流平衡——产消者注入的接入点）；C6（供温可行性矩阵 `feasible[i,t]$ 与低温旁通规则）；C14（温度梯级利用——高/低温需求拆分）；C18（换热站容量——一、二次网耦合接口）；C8（二次管网树——低温网拓扑载体）；推导 07（㶲级联——低温网的㶲收益量化）。

## 1. 动机与定位

### 1.1 问题背景

现有 ThermaNexus 的 LP 架构以**高温一次网**（设计供水 75°C / 回水 45°C，`NetworkParams.supply_temp_C/return_temp_C`）为单一网拓扑，建筑为纯热汇（`demand[t,z] ≥ 0`）。这一架构对齐北方大型改造场景（xian，热源 ≥ 90°C，散热器末端），但存在三重缺口，直接制约冲一等奖：

1. **无低温网设计选项**：赛题"能质匹配"要求高品位热源梯级利用。胡景童讲座明确指出第四代供热（4GDH，Lund et al. 2014）是方向——**60–65°C 低温网 + 双向流 + 产消者**。现有 LP 只有高温网，无法规划低温二次网（60/35°C，地板辐射末端），而低温网是 4GDH 的核心物理载体。
2. **无双向流变量**：A3 已证明建筑可在冬季日间转为热源（$\Pi > 1$），但 LP 层面缺少产消者反向注入变量——`demand[t,z]` 恒非负，建筑无法向管网回注热量。
3. **无产消者反向注入**：现有 C2 节点平衡 `Σ x_out + ... = demand[t,z]` 的右端恒非负，缺少产消者注入项。

### 1.2 4GDH 在 ThermaNexus 推导体系中的位置

本推导是 A3（建筑产消者）的**网络侧对偶**——A3 解决"建筑能否成为热源"，本推导解决"网络如何接纳产消者"。两者合拢即完成 3GDH→4GDH 的闭环：

| 维度 | A3（建筑侧） | 本推导（网络侧） |
|------|-------------|-----------------|
| 核心操作 | 移除 $\max(\cdot,0)$ clamp → $Q_{\mathrm{net}} ∈ ℝ$ | 引入低温网拓扑 + 产消者注入变量 |
| LP 影响 | RHS 参数可取负（凸性不变） | LHS 新增注入项（凸性不变） |
| 集成点 | `physics/building.py` `net_demand()` | `optimization/constraints/_low_temp_network.py`（C19） |

### 1.3 设计目标

1. 定义**双温网拓扑**：高温一次网（110/70°C）+ 低温二次网（60/35°C），通过换热站（C18 已有）耦合；
2. 引入**产消者反向注入变量** `x_prosumer_inject[t,z]`，接入 C2 节点平衡；
3. 定义**低温旁通判定逻辑**：热源 T_max < 45°C 时旁通一次网、直供低温二次网；
4. 证明与现有 investment.py / operation.py / constraints 工厂的**集成不破坏 LP 凸性**；
5. 明确 **contracts / physics / optimization 三层扩展清单**，保持向后兼容（config 开关激活，零改动既有高温网逻辑）。

## 2. 双温网拓扑定义

### 2.1 拓扑结构

```
       ┌──────────────────── 高温一次网（Primary）────────────────────┐
       │  供水 110°C  ──────────────────────────────────→           │
       │  回水  70°C  ←──────────────────────────────────           │
       │                                                               │
       │   Source_i ──→ ──→ ──→  ◎ zone_z ──→ 换热站(HX) ──→ ──→    │
       │   (x_out)      (q± 管段流)   │  (C2 节点平衡)  (Q_hx)        │
       │                            │                                 │
       └────────────────────────────┼─────────────────────────────────┘
                                    │
                                    ▼
       ┌──────────────────── 低温二次网（Secondary）───────────────────┐
       │  供水  60°C  ────────────────────────→                      │
       │  回水  35°C  ←────────────────────────                      │
       │                                                               │
       │   建筑 A (消费者) ←── ── ── ──                                │
       │   建筑 B (产消者) ──→ ── ── ──  x_producer_inject            │
       │   建筑 C (消费者) ←── ── ── ──                                │
       │                                                               │
       │   C19 二次网平衡: Q_hx + x_producer + x_bypass = D_low       │
       └───────────────────────────────────────────────────────────────┘
```

**双温网耦合接口**：换热站（Substation，C18 已有）是一次侧（高温）↔ 二次侧（低温）的热量交换节点。一次网到达 zone 的热量 `Σ q±_in`（C2 到达项）分为两路：
- **直供高温需求** `D_high`（工业工艺、高温散热器，≥ 90°C）；
- **经换热站** `Q_hx` 降温至 60°C 后送入低温二次网，供给低温需求 `D_low`（地板辐射、热泵供暖，≤ 60°C）。

### 2.2 温度参数

| 参数 | 高温一次网 | 低温二次网 | 来源 |
|------|-----------|-----------|------|
| 供水温度 | 110 °C | 60 °C | 胡景童讲座 4GDH 参数；Lund 2014 |
| 回水温度 | 70 °C | 35 °C | 同上 |
| 换热站端差 | — | 5 °C | CJJ/T 34-2022 §5.3 |
| 末端类型 | 高温散热器 / 工业 | 地板辐射 / 风机盘管 | `emission_type` 已有 |

> **向后兼容**：现有 `NetworkParams.supply_temp_C=75, return_temp_C=45` 保持为高温一次网默认值。低温二次网参数由新增的 `LowTempNetworkConfig` 块独立配置，不覆盖既有字段。低温网**关闭**时（`enabled=False`），整个 `LowTempNetworkConfig` 不注入，LP 行为与现状逐位一致。

### 2.3 需求拆分

Zone 级总需求 `demand[t,z]` 按 `ZoneConfig.high_temp_demand_fraction`（已有字段，默认 0.2）拆分为：

$$\boxed{D_{\mathrm{high}}[t,z] = \mathrm{demand}[t,z] \cdot f_{\mathrm{high}}[z]} \tag{1}$$

$$\boxed{D_{\mathrm{low}}[t,z] = \mathrm{demand}[t,z] \cdot (1 - f_{\mathrm{high}}[z])} \tag{2}$$

其中 $f_{\mathrm{high}}[z]$ 即 `ZoneConfig.high_temp_demand_fraction`。此拆分**不改变** `demand[t,z]` 的物理含义（仍为 1R1C 五量热平衡输出），仅在 LP 约束层面引入 `D_high / D_low` 两个预计算 Param。

> **与 C14 的关系**：C14 的 `demand_high_grade / demand_low_grade` 按**热源品位**（T_max ≥ 90°C）拆分，服务于温度梯级利用；本推导的 `D_high / D_low` 按**管网温度**（≥ 60°C vs ≤ 60°C）拆分，服务于双温网拓扑。两者正交：高温需求由高品位热源 + 高温网输送，低温需求由中/低品位热源 + 低温网输送。当 C14 与本推导同时激活时，`D_high` 进一步受 C14 高温平衡约束。

## 3. 变量定义

### 3.1 核心新增变量

| 变量 | 域 | 含义 | 单位 |
|------|-----|------|------|
| `x_prosumer_inject[t,z]` | $[0, P_{\mathrm{prosumer}}[t,z]$ | 产消者向低温二次网注入的热量（zone 级聚合） | MW |
| `x_bypass_low[t,i,z]` | $[0, x_{\mathrm{out}}[t,i,z]]$ | 热源 i 旁通一次网、直供低温二次网的出力份额 | MW |

> **zone 级聚合依据**：A3 §2.5 已证明产消者效应在 zone 级聚合处理（层 2a/2b 方案）不破坏二次网树的流向确定性（C4 定理 1），且区内输运成本（热损 + 压降）占传递热量 < 1%，zone 级聚合是良好近似。`x_prosumer_inject[t,z]` 即 A3 式 (9) 的 $Q_{\mathrm{zone,net}}(t)$ 负部聚合值。

### 3.2 产消者注入上界

产消者注入受建筑物理极值约束——不能注入超过建筑实际过剩热量的热量：

$$\boxed{P_{\mathrm{prosumer}}[t,z] = \sum_{l \in L_z} \max\big(-Q_{\mathrm{net},l}(t),\; 0\big)} \tag{3}$$

其中 $Q_{\mathrm{net},l}(t)$ 为 A3 式 (2) 的**无 clamp** 净热需求（可取负值），求和取负部（产消者盈余）。$P_{\mathrm{prosumer}}[t,z]$ 由 data pipeline 在 `assemble_model_input` 阶段预计算为 `ModelInput.prosumer_potential[t,z]` 数组（与 `peak_demand_mw` 同注入模式）。

### 3.3 低温旁通判定

热源 $i$ 允许旁通一次网的判据（**低温旁通判定逻辑**）：

$$\boxed{\mathrm{eligible}_i = \begin{cases} 1 & \text{if } T_{\max,i} < T_{\mathrm{bypass}} \\ 0 & \text{otherwise} \end{cases}} \tag{4}$$

其中 $T_{\mathrm{bypass}} = 45$°C（默认值，`LowTempNetworkConfig.bypass_threshold_C` 可覆盖）。物理含义：当热源最高供水温度 **< 45°C**（空气源热泵、太阳能、低温余热），其输出温度不足以供高温一次网（≥ 70°C 回水），但**足以供低温二次网**（60/35°C）→ 旁通一次网，直供低温网，避免经换热站降温的㶲损失。

> **与 C6 的关系**：C6 的 `feasible[i,t]` 矩阵已编码"热源 T_max ≥ 小时所需供温"的可行性。低温旁通是 C6 的**反向应用**——当 `feasible[i,t]` 对高温网为 False（T_max 不足），对低温网为 True（T_max ≥ 60°C 低温供水）→ 旁通。C7 推导（`C7-supply-temperature-feasibility-matrix.md`）已预见此规则："地板供暖 ≤ 45°C 可 bypass 一次网"。

## 4. 约束公式

### 4.1 C19a — 低温二次网能量平衡（核心约束）

$$\boxed{Q_{\mathrm{hx}}[t,z] + x_{\mathrm{producer\_inject}}[t,z] + \sum_{i \in I} x_{\mathrm{bypass\_low}}[t,i,z] = D_{\mathrm{low}}[t,z]} \tag{5}$$

**物理含义**：低温二次网的需求 `D_low` 由三路供给——
- $Q_{\mathrm{hx}}$：经换热站从高温一次网转入的热量；
- $x_{\mathrm{producer\_inject}}$：产消者建筑反向注入；
- $x_{\mathrm{bypass\_low}}$：热源旁通一次网、直供低温网的出力。

**变量 $Q_{\mathrm{hx}}$ 的处理**：$Q_{\mathrm{hx}}$ 不是独立变量——它是高温一次网到达 zone 后"经换热站去低温网"的热量，已隐含在 C2 节点平衡的到达项中。具体地，高温一次网到达 zone 的总热量（C2 到达项）= 直供 $D_{\mathrm{high}}$ + $Q_{\mathrm{hx}}$。因此 $Q_{\mathrm{hx}}$ 由 C2 与 C19a 联立消去，**不新增独立变量**。实现层面，C19a 重写为：

$$\sum_{i} x_{\mathrm{out}}^{\mathrm{to\_secondary}}[t,i,z] + x_{\mathrm{producer\_inject}}[t,z] + \sum_{i} x_{\mathrm{bypass\_low}}[t,i,z] = D_{\mathrm{low}}[t,z]$$

其中 $x_{\mathrm{out}}^{\mathrm{to\_secondary}}$ 为热源输出中经换热站去低温网的部分（详见 §4.4 实现方案）。

### 4.2 C19b — 产消者注入容量

$$\boxed{x_{\mathrm{prosumer\_inject}}[t,z] \le P_{\mathrm{prosumer}}[t,z]} \tag{6}$$

产消者注入不超过建筑物理可产生的过剩热量（式 3）。

### 4.3 C19c — 旁通容量 + 旁通资格

$$\boxed{x_{\mathrm{bypass\_low}}[t,i,z] \le \mathrm{eligible}_i \cdot x_{\mathrm{out}}[t,i,z]} \tag{7}$$

- 当 $\mathrm{eligible}_i = 0$（$T_{\max,i} ≥ 45$°C）→ $x_{\mathrm{bypass\_low}} = 0$（固定为 0，不允许旁通）；
- 当 $\mathrm{eligible}_i = 1$（$T_{\max,i} < 45$°C）→ $x_{\mathrm{bypass\_low}} \le x_{\mathrm{out}}$（旁通量不超过热源出力）。

### 4.4 C2' — 高温一次网节点平衡（修正）

现有 C2（`_thermal_balance.py`）：

$$\sum_i x_{\mathrm{out}}[t,i,z] + \Sigma_s (x_{\mathrm{dis}} - x_{\mathrm{chg}}) + q_{\mathrm{net}}^{\pm} = \mathrm{demand}[t,z]$$

**修正方案**：产消者注入减少高温一次网的净负荷（A3 已证明负需求等价于注入）。C2' 在 LHS 添加产消者注入项：

$$\boxed{\sum_i x_{\mathrm{out}}[t,i,z] + \Sigma_s (x_{\mathrm{dis}} - x_{\mathrm{chg}}) + q_{\mathrm{net}}^{\pm} + x_{\mathrm{prosumer\_inject}}[t,z] = \mathrm{demand}[t,z]} \tag{8}$$

**等价形式**（RHS 视角）：`Σ x_out + ... = demand[t,z] - x_producer_inject[t,z]`，即产消者注入降低净需求。两种形式数学等价，但 LHS 形式**不修改 C2 的 RHS 结构**，仅在 LHS 添加一项，与 C2 现有的碳捕集项（`capture_heat`）、建筑动力学项（`building_UA`）同模式（`hasattr` 门控）。

> **实现层面**：C2 修正不直接修改 `_thermal_balance.py` 的 `_balance_rule`，而是在 `_low_temp_network.py` 工厂中通过 `hasattr(model, "x_prosumer_inject")` 门控注入——保持 C2 工厂零改动，符合 D29 约束工厂解耦原则。

### 4.5 C18' — 换热站容量（扩展）

现有 C18（`_substation.py`）约束一次侧到达量 ≤ 换热站容量：

$$\sum_{p: \to z} q^{\pm} \cdot (1 - s_l) \le \mathrm{substation\_capacity}[z]$$

**扩展**：换热站容量同时限制"直供高温 + 经 HX 去低温"的总一次侧到达量。由于 C18 已约束总一次侧到达量，**无需修改 C18 公式**——双温网模式下，`substation_capacity[z]` 的物理含义自然扩展为"换热站总换热能力（直供 + 经 HX）"。

### 4.6 目标函数影响

产消者注入 `x_prosumer_inject` 在 C2' 的 LHS 与 `x_out` 同系数，但**无燃料成本**（建筑过剩热量，边际成本 = 0）。因此目标函数中：
- `x_prosumer_inject` **不进入** `build_cost_objective` 的燃料成本求和（与 `x_out` 不同）；
- 产消者注入降低 `x_out` 需求 → 降低燃料成本 + 容量投资 → 目标值下降。

> **经济解释**：对偶变量 $y_{z,t}$（zone $z$ 时段 $t$ 的热边际价格）下，产消者注入的边际价值 = $y_{z,t}$（注入 1 MW 热量减少系统成本 $y_{z,t}$）。与 A3 定理 2 的对偶理论一致——产消者以价格 $y_{z,t}$ 向系统"售热"。

## 5. LP 凸性证明

**定理 4**（低温网约束的凸性）：约束 (5)–(8) 定义的可行集为凸集，且与现有 C2/C6/C14/C18 约束集的可行集交集仍为凸集。

*证明*：
1. **变量域**：`x_producer_inject[t,z]` 为有界非负连续变量（$[0, P_{\mathrm{producer}}]$），`x_bypass_low[t,i,z]` 为有界非负连续变量（$[0, x_{\mathrm{out}}]$）。有界非负连续变量定义凸集（超矩形）。
2. **约束 (5)**：线性等式约束 `LHS = D_low`。LHS 为变量的线性组合（系数 0 或 1），等式约束定义仿射子空间 → 凸集。
3. **约束 (6)**：线性不等式 `x_producer_inject ≤ P_producer` → 闭半空间 → 凸集。
4. **约束 (7)**：线性不等式 `x_bypass_low ≤ eligible · x_out`。`eligible` 为预计算参数（0 或 1），`x_out` 为变量 → 线性不等式 → 凸集。
5. **约束 (8)**：C2 的 LHS 添加 `x_prosumer_inject`（线性项），RHS 不变（`demand[t,z]` 为参数）→ 仍为线性等式 → 凸集。
6. **交集**：多个凸集的交集仍为凸集。现有约束（C2/C6/C14/C18）已定义凸集，新增约束 (5)–(8) 定义凸集，交集凸。∎

**推论**（LP 求解器无感知）：新增约束全为线性等式/不等式，不引入二元变量、SOS2、或非线性项。HiGHS 求解路径与现有 LP 完全相同（纯 LP + IPM），**不触发** `_pipe_cost.py` 的 SOS2 定径不动点路径。

## 6. 与现有 investment.py / operation.py 的集成点

### 6.1 约束注册

新增 `_low_temp_network.py` 工厂注册到 CONSTRAINT_REGISTRY，并加入约束名称列表：

```python
# constraints/__init__.py
import thermanexus.optimization.constraints._low_temp_network  # noqa: F401  C19

# 激活约束名称列表（investment.py / operation.py 共用）
INVESTMENT_CONSTRAINTS = [
    "capacity", "thermal_balance", "storage_dynamics",
    "ramp", "supply_temp", "tree",
    "siting", "electric_balance", "high_grade",
    "seasonal_storage", "low_temp_network",   # ← 新增 C19
]
OPERATION_CONSTRAINTS = [
    "capacity", "thermal_balance", "storage_dynamics",
    "ramp", "supply_temp", "comfort", "tree",
    "siting", "electric_balance", "high_grade",
    "low_temp_network",   # ← 新增 C19
]
```

### 6.2 _base_model.py 注入

在 `_build_base_model` 中注入低温网激活标志 + 预计算 Param（与 `_legacy_network_temp` / `_substation_capacity` 同模式）：

```python
# _base_model.py — 低温网激活标志 + 参数
_low_temp_cfg = getattr(config, "low_temp_network", None)
if _low_temp_cfg is not None and _low_temp_cfg.enabled:
    m._low_temp_network_active = pyo.Param(initialize=1)  # 标志位（hasattr 门控）
    # 低温需求 [MW]（式 2）
    m._low_temp_demand = pyo.Param(
        model.T, model.Z,
        initialize=_low_temp_demand_array,  # data pipeline 预计算
    )
    # 产消者注入上界 [MW]（式 3）
    m._prosumer_potential = pyo.Param(
        model.T, model.Z,
        initialize=_prosumer_potential_array,  # data pipeline 预计算
    )
    # 热源旁通资格 {0,1}（式 4）
    m._source_bypass_eligible = pyo.Param(
        model.I,
        initialize={i: float(eligible_i) for i in model.I},
    )
```

### 6.3 investment.py 集成

`build_investment_model` 调用 `_build_base_model(config, model_input, names)` 后，`add_investment_variables` 重建 `capacity_limit` 等约束到 `x_new`。低温网变量 `x_producer_inject / x_bypass_low` 为**运行层变量**（不进入投资决策），但约束 (6)–(7) 的参数（`P_prosumer, eligible`）在构建期注入。

**投资 LP 影响**：产消者注入降低净需求 → C1b 峰值容量约束 `peak_demand_mw` 可相应降低（若按净需求计）。**保守兼容**：`peak_demand_mw` 仍按总需求 `demand[t,z]` 注入（不扣减产消者），产消者注入仅在运行 LP 生效 → 投资 LP 不低估容量需求。

### 6.4 operation.py 集成

`build_operation_model` 调用 `_build_base_model(config, model_input, OPERATION_CONSTRAINTS)` → `dispatch` 自动激活 `"low_temp_network"` 工厂 → 约束 (5)–(8) 注入。运行 LP 是全时序（3648h），产消者注入的时变特性（冬季日间高）在运行 LP 中完整表达。

### 6.5 向后兼容门控

所有新增约束通过 `hasattr(model, "_low_temp_network_active")` 门控：
- `config.low_temp_network = None`（默认）→ `_low_temp_network_active` 不注入 → 所有 C19 约束 **no-op** → LP 与现状逐位一致；
- `config.low_temp_network.enabled = True` → 注入 → 低温网激活。

## 7. contracts 扩展需求

### 7.1 新增 `LowTempNetworkConfig` 块

```python
# contracts/scenario.py — 新增低温网配置块（与 LegacyNetworkConfig 同模式）
class LowTempNetworkConfig(BaseModel):
    """4GDH 低温二次网配置——双温网拓扑参数。

    Attributes
    ----------
    enabled : bool
        激活低温二次网（默认 False = 高温网单网，与现状一致）。
    supply_temp_C : float
        低温二次网供水温度 [°C]（默认 60.0）。
    return_temp_C : float
        低温二次网回水温度 [°C]（默认 35.0）。
    bypass_threshold_C : float
        旁通判定阈值 [°C]（默认 45.0）。热源 T_max < 此值 → 旁通一次网。
    heat_exchanger_efficiency : float
        换热站效率（默认 0.97）——一次网→二次网的换热损失。
    """
    enabled: bool = False
    supply_temp_C: float = 60.0
    return_temp_C: float = 35.0
    bypass_threshold_C: float = 45.0
    heat_exchanger_efficiency: float = 0.97

    model_config = ConfigDict(extra="ignore")
```

### 7.2 `Config` 扩展

```python
# contracts/scenario.py — Config 类新增字段
class Config(BaseModel):
    ...
    low_temp_network: LowTempNetworkConfig | None = None
    # ^ 4GDH 低温网配置；None = 不激活（默认，向后兼容）
```

### 7.3 `NetworkParams` 扩展（可选）

现有 `NetworkParams` 已有 `supply_temp_C / return_temp_C / emission_type / heating_curve`，均为**高温一次网**参数。低温二次网参数**不混入** `NetworkParams`（避免语义混淆），由 `LowTempNetworkConfig` 独立承载。

### 7.4 `ZoneConfig` 复用

`ZoneConfig.high_temp_demand_fraction`（已有，默认 0.2）直接复用为式 (1) 的 $f_{\mathrm{high}}[z]$。**无需新增字段**。

### 7.5 `ModelInput` 扩展

新增两个预计算数组（data pipeline 在 `assemble_model_input` 阶段填充）：

```python
# contracts/model_input.py — ModelInput dataclass 新增字段
prosumer_potential: np.ndarray | None = None   # [T, Z] 产消者注入上界 [MW]（式 3）
low_temp_demand: np.ndarray | None = None      # [T, Z] 低温需求 [MW]（式 2）
```

### 7.6 `scenario_to_config` 扩展

```python
# contracts/scenario.py — scenario_to_config() 新增
return Config(
    ...
    low_temp_network=scenario.low_temp_network,
)
```

### 7.7 扩展清单

| 模块 | 新增/修改 | 字段/符号 | 向后兼容 |
|------|---------|----------|---------|
| `contracts/scenario.py` | 新增 `LowTempNetworkConfig` 类 | 6 字段 | ✅ 新类，不影响既有 |
| `contracts/scenario.py` | `Config` 新增字段 | `low_temp_network: LowTempNetworkConfig \| None` | ✅ None 默认 |
| `contracts/model_input.py` | `ModelInput` 新增字段 | `prosumer_potential`, `low_temp_demand` | ✅ None 默认 |
| `contracts/scenario.py` | `scenario_to_config` 新增传参 | `low_temp_network=...` | ✅ |

## 8. physics/distribution.py 扩展需求

### 8.1 `SecondaryNetwork` 扩展

现有 `SecondaryNetwork`（`physics/distribution.py`）仅支持**枝状单向流**（`is_branched` → `parent_child_order()` BFS）。4GDH 要求低温二次网支持**双向流**（产消者注入 → 流向反转）。

```python
# physics/distribution.py — SecondaryNetwork 扩展
class SecondaryNetwork:
    def __init__(self, ..., bidirectional: bool = False) -> None:
        ...
        self.bidirectional = bidirectional  # 4GDH 双向流模式

    def signed_flow_balance(self) -> dict[str, list[tuple[str, bool]]]:
        """双向流模式的节点流入/流出边列表。

        返回 dict 映射 node_id -> list of (pipe_key, is_inflow) 元组。
        is_inflow=True 表示流入节点，False 表示流出。
        用于 optimization 构建节点级有符号流守恒约束。
        """
```

### 8.2 产消者潜力计算

新增 `prosumer_potential` 聚合方法（供 data pipeline 调用）：

```python
# physics/distribution.py — 新增方法
def aggregate_prosumer_potential(
    self,
    building_net_demand: dict[str, list[float]],  # {building_id: [T] 无 clamp 净需求}
) -> np.ndarray:
    """Zone 级产消者注入上界 [T]（式 3 的数值实现）。

    对无 clamp 净需求取负部求和 → zone 级可注入热量上限。
    """
```

### 8.3 扩展清单

| 模块 | 新增/修改 | 字段/方法 | 向后兼容 |
|------|---------|----------|---------|
| `physics/distribution.py` | `SecondaryNetwork.__init__` 新增参数 | `bidirectional: bool = False` | ✅ False 默认 |
| `physics/distribution.py` | 新增方法 | `signed_flow_balance()` | ✅ 新方法 |
| `physics/distribution.py` | 新增方法 | `aggregate_prosumer_potential()` | ✅ 新方法 |

## 9. 新约束工厂 `_low_temp_network.py` 职责定义

### 9.1 注册与签名

```python
# thermanexus/optimization/constraints/_low_temp_network.py
"""C19——4GDH 低温二次网约束（产消者注入 + 低温旁通）。

激活条件：hasattr(model, "_low_temp_network_active")。
向后兼容：未激活时全部 no-op，LP 与现状一致。
"""

import pyomo.environ as pyo
from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register

@register("low_temp_network")
def add_low_temp_network_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
```

### 9.2 职责清单

| 职责 | 实现 | 约束 |
|------|------|------|
| 创建产消者注入变量 | `model.x_prosumer_inject = Var(T, Z, domain=NonNegativeReals)` | — |
| 创建旁通变量 | `model.x_bypass_low = Var(T, I, Z, domain=NonNegativeReals)` | — |
| 低温二次网能量平衡 | `_low_temp_balance_rule` | C19a (5) |
| 产消者注入容量 | `_prosumer_cap_rule` | C19b (6) |
| 旁通容量 + 资格 | `_bypass_cap_rule` | C19c (7) |
| C2 修正（产消者注入项） | `_patch_thermal_balance` → 向 C2 LHS 添加 `x_producer_inject` | C2' (8) |

### 9.3 C2 修正实现

不直接修改 `_thermal_balance.py`，而是在 C19 工厂中向 C2 的 LHS 追加项：

```python
def _add_prosumer_to_thermal_balance(m, t, z):
    """向 C2 节点平衡添加产消者注入项（C2' 式 8）。

    通过 Pyomo 约束的 `expr` 替换实现：重建 C2 约束，LHS 添加 x_producer_inject。
    仅当 x_producer_inject 非平凡时注入（hasattr 门控）。
    """
    # 方案：新增等式约束等价于 C2 LHS + x_producer_inject = demand
    # （不修改 C2 约束本身，保持 C2 工厂零改动）
    return (
        sum(m.x_out[t, i, z] for i in m.I)
        + (m.x_discharge[t,s,z] - m.x_charge[t,s,z] for s in m.S)
        + m.x_prosumer_inject[t, z]
        == m.demand[t, z]
    )
```

> **注意**：上述方案**替换** C2 约束（`model.del_component("thermal_balance")` + 重建），与 investment.py 中 `capacity_limit` 重建同模式。需在 `_low_temp_network.py` 中检测 C2 约束存在后重建，**仅**在 `_low_temp_network_active` 时触发。

### 9.4 激活条件

```python
@register("low_temp_network")
def add_low_temp_network_constraints(model, config, model_input):
    if not hasattr(model, "_low_temp_network_active"):
        return  # 低温网未激活 → no-op（向后兼容）
    ...  # 注入 C19a–c + C2'
```

## 10. 数据管线（data/）扩展

### 10.1 `prosumer_potential` 计算

在 `data/pipeline.py` 的 `assemble_model_input` 阶段，调用 `physics.building` 的无 clamp 净需求计算：

```python
# data/pipeline.py — assemble_model_input 新增
from thermanexus.physics.building import net_demand_uncamped  # A3 无 clamp 版本

if config.low_temp_network is not None and config.low_temp_network.enabled:
    prosumer_potential = np.zeros((n_timesteps, n_zones))
    for zi, z in enumerate(zone_ids):
        for building in zone_buildings[z]:
            q_net_uncamped = net_demand_uncamped(building, weather, t)
            prosumer_potential[:, zi] += np.maximum(-q_net_uncamped, 0.0)
    model_input.prosumer_potential = prosumer_potential
    model_input.low_temp_demand = demand * (1 - high_temp_demand_fraction)
```

### 10.2 低温需求 `low_temp_demand`

`low_temp_demand[t,z] = demand[t,z] * (1 - f_high[z])`（式 2），由 `high_temp_demand_fraction`（ZoneConfig 已有）预计算。

## 11. 求解规模影响

| 指标 | 现有 | 4GDH 增量 | 合计（估算） |
|------|------|----------|-------------|
| 变量数 | ~165k（xian） | +2 × \|T\| × \|Z\|（x_producer_inject + x_bypass_low ≈ 2×3648×6 ≈ 44k） | ~209k |
| 约束数 | ~200k | +3 × \|T\| × \|Z\|（C19a/b/c）≈ 65k | ~265k |
| 求解时间 | 248s（xian 投资 LP） | +10–20%（线性增长） | ~300s |

> 变量/约束增长为线性（O(|T|·|Z|)），LP 复杂度不变（纯 LP + HiGHS IPM）。旁通变量 `x_bypass_low` 对非资格源固定为 0（稀疏），实际活跃变量 ≈ |T|·|Z|（仅 x_producer_inject + 资格源旁通）。

## 12. 验收标准

### 12.1 功能验收

| # | 验收项 | 判定标准 |
|---|--------|---------|
| A1 | 低温网关闭 | `config.low_temp_network = None` → LP 结果与现状逐位一致（目标值差异 < 1e-6） |
| A2 | 产消者注入激活 | 启用后 `x_prosumer_inject[t,z] > 0` 的时段 = 建筑 $\Pi > 1$ 的时段（冬季日间） |
| A3 | 产消者注入 ≤ 上界 | ∀t,z: `x_producer_inject[t,z] ≤ P_prosumer[t,z]`（式 6 紧） |
| A4 | 旁通资格 | T_max ≥ 45°C 的源 → `x_bypass_low = 0`（固定） |
| A5 | 旁通容量 | T_max < 45°C 的源 → `x_bypass_low ≤ x_out`（式 7 紧） |
| A6 | 低温平衡 | ∀t,z: `Q_hx + x_producer_inject + x_bypass_low = D_low[t,z]`（式 5 紧） |
| A7 | 高温平衡 | ∀t,z: C2' 等式 (8) 残差 < 1e-6 |
| A8 | LP 凸性 | HiGHS 返回 optimal（不触发 SOS2 定径路径） |
| A9 | 目标值改善 | 启用低温网后目标值 ≤ 启用前（产消者注入降低系统成本） |

### 12.2 性能验收

| # | 验收项 | 判定标准 |
|---|--------|---------|
| B1 | 投资 LP 求解时间 | 启用低温网后 ≤ 360s（xian 场景，+45% 以内） |
| B2 | 运行 LP 求解时间 | 启用低温网后 ≤ 150s（全季 3648h） |
| B3 | 内存占用 | 增量 ≤ 200 MB |

### 12.3 回归验收

| # | 验收项 | 判定标准 |
|---|--------|---------|
| C1 | 现有测试通过 | `pytest thermanexus/ -q` 全绿（低温网关闭路径） |
| C2 | 约束工厂单测 | `test_constraints/test_low_temp_network.py` 覆盖 ≥ 90% |
| C3 | 集成测试 | xian-001 场景低温网关闭 → 目标值与现状一致 |

## 13. 实施顺序

```
Step 1 (contracts):   LowTempNetworkConfig 类 + Config/ModelInput 字段 + scenario_to_config
Step 2 (physics):    SecondaryNetwork.bidirectional + signed_flow_balance + aggregate_prosumer_potential
Step 3 (data):      assemble_model_input 填充 prosumer_potential + low_temp_demand
Step 4 (optimization): _low_temp_network.py 工厂（C19a–c）+ C2' 修正 + 注册
Step 5 (tests):      test_low_temp_network.py + 回归验证
Step 6 (scenarios):  南方新建场景（wuhan/chengdu）配置低温网 → 4GDH 实证
```

## 14. 简化假设与有效范围

| 假设 | 适用条件 | 违反后果 |
|------|---------|---------|
| zone 级产消者聚合 | 区内输运成本 < 1%（服务半径 500–800m） | 高密度产消者（> 40%）→ 区内流向反转显著 → 需建筑级模型 |
| 换热站效率恒定 | η_hx = 0.97 恒定 | 大负荷波动 → 端差变化 → 需变效率模型 |
| 旁通阈值恒定 | T_bypass = 45°C 恒定 | 热源 T_max 接近 45°C → 旁通/非旁通切换频繁 |
| 低温需求分数恒定 | f_high[z] 场景级常数 | 时段级需求比例变化 → 需动态 f_high(t) |
| 产消者注入零成本 | 建筑过剩热量边际成本 = 0 | 产消者维护成本 → 需注入成本项 |

**有效范围**：南方新建场景（wuhan/chengdu，`city_type = "southern_new"`）——低能耗建筑密集、冬季日间 $\Pi > 1$ 频率高（A3 §3：10–20% 时段）、地板辐射末端（低温网适配）。北方改造场景（xian）产消者行为少（老旧建筑 $U_{\mathrm{wall}} > 1.0$，$Q_{\mathrm{net}}$ 恒正），低温网收益小，但换热站耦合 + 低温旁通（热泵/太阳能）仍有㶲收益。

## 15. 支撑的声称

1. "ThermaNexus 的 LP 架构通过 LHS 添加产消者注入项（C2'）即可接纳 4GDH 双向流，**不修改** C2 的 RHS 结构、不引入二元变量、不触发 SOS2 定径路径——LP 凸性严格保持（定理 4）。"
   ——支撑评分项「模型架构构建」中的 4GDH 兼容性声称。

2. "产消者注入变量 `x_prosumer_inject` 的上界 $P_{\mathrm{prosumer}}[t,z]$ 由 A3 的无 clamp 1R1C 模型严格预计算——物理可行、LP 兼容、无近似假设。"
   ——支撑「源-网-荷-储全链条」中的产消者反向注入声称。

3. "低温旁通判定（T_max < 45°C → 旁通一次网）是 C6 供温可行性矩阵的反向应用——已有 `feasible[i,t]` 基础设施复用，**不新增**物理模型。"
   ——支撑「能质匹配」中的高品位热源梯级利用 + 低温网直供声称。

4. "双温网拓扑通过 config 开关激活，关闭时 LP 与现状逐位一致——**零回归风险**。"
   ——支撑「代码架构的简洁性」——新功能不破坏既有逻辑。

## 16. 参考文献

1. **Lund, H., Werner, S., Wiltshire, R., et al. (2014).** 4th Generation District Heating (4GDH): Integrating smart thermal grids into future sustainable energy systems. *Energy*, 68, 1–11. DOI: 10.1016/j.energy.2014.02.089.（4GDH 定义文献——低温网、双向流、产消者）
2. **推导 A3** — 建筑热产消者：反向流与 clamp 移除. `docs/derivations/physics/A3-building-prosumer-reverse-flow.md`.（产消者指标 $\Pi(t)$、zone 级聚合方案、LP 凸性证明）
3. **推导 C7** — 供温可行性矩阵与低温旁通规则. `docs/derivations/physics/C7-supply-temperature-feasibility-matrix.md`.（`feasible[i,t]` 构造、≤ 45°C bypass 规则）
4. **推导 07** — 㶲级联与梯级利用涌现性. `docs/derivations/algorithm/07-exergy-grade-dynamics.md`.（低温网㶲收益量化）
5. **Li, H. & Svendsen, S. (2012).** Energy and exergy analysis of low temperature district heating network. *Energy*, 45(1), 237–246.（低温网㶲分析——回水温度区间回注品位验证）
6. **Brand, L., Calven, A., Englund, J., Landersjo, H., & Lauenburg, P. (2014).** Smart district heating networks — A simulation study of prosumers' impact on technical parameters in distribution networks. *Applied Energy*, 129, 39–48.（产消者密度 ≤ 40% 限值依据）
7. **GB 50736-2012**. 《民用建筑供暖通风与空气调节设计规范》。（换热站端差、低温网温度参数）
8. **CJJ/T 34-2022**. 《城镇供热管网设计规范》。（换热站设计参数、旁通管设置）

---

*本推导用于竞赛报告附录，支撑 §"4GDH 低温网 + 双向流架构"的声称。本推导与 A3 合拢完成 3GDH→4GDH 的闭环：A3 证明建筑可成为热源，本证明网络可接纳产消者——两者均不破坏 LP 凸性，均通过 config 开关向后兼容。*
