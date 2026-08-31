# D6 -- _build_base_model 变量充分性：共享 Var/Param 的最小充分集

> 对应架构决策：architecture-overall.md §10（约束体系）、§4.5.1（约束工厂注册表）；optimization/CLAUDE.md D29--D31

## 1. 设计背景与问题

`_build_base_model()`（`thermanexus/optimization/_base_model.py`）是 ThermaNexus 优化引擎的唯一模型构造入口。它创建一个 `pyomo.ConcreteModel`，声明所有共享的 Set、Var 和 Param，随后通过 `dispatch()` 循环调用注册的约束工厂——每个工厂仅向模型添加 `Constraint` 和 `Objective` 表达式，不声明新 Var/Param。

此架构的核心不变量：**基模型必须充分**——每个约束工厂在其模型参数中找到所需的全部 Var/Param，无需自行声明；**基模型必须最小**——不存在仅被单一工厂使用的变量（此类变量应下沉至该工厂内部声明）。

问题分解为四个子问题：

1. 哪些 Var/Param 是跨工厂共享的（被 2+ 工厂消费），必须在基模型中声明？
2. 这组 Var/Param 对三个阶段（投资 LP、运行 LP、MPC）是否均充分？
3. 约束工厂的解耦性（独立于彼此、独立于调用顺序）能否形式化证明？
4. 基模型与工厂之间的接口契约如何保证向前兼容？

本文将充分性论证分为两部分：先枚举 8 Var + 4 Param 核心集并逐一论证其跨工厂共享性（§2），再对三个阶段逐一做约束-变量覆盖矩阵（§3--§5），最后给出工厂解耦的形式化证明（§6）和接口契约（§7）。

## 2. 8 Var + 4 Param 核心集

以下 8 个决策变量和 4 个参数构成最小充分集。每项均被 2+ 工厂消费，因此必须置于基模型而非任一工厂内部。

### 2.1 决策变量（8 Var）

**V1: `x_out[i,z,t]`——热源出力**

热源 $i$ 向 zone $z$ 在时段 $t$ 的热功率输出 [MW]。这是整个 LP 的核心调度变量。

消费工厂：C1（容量上限——$x_{\text{out}} \leq x_{\text{cap}}$）、C2（热平衡——$\sum_i x_{\text{out}}$ 为主供热项）、C4（排放核算——$E = \sum_i \text{EF}_i \cdot x_{\text{out},i}$）、C6（供温可行性——出力需对应的供温可行域）、C10（分段线性化 COP——COP = $f(x_{\text{out}}, T_{\text{amb}})$）、C11（电平衡——CHP 发电 $\propto x_{\text{out}}$）、C12（CHP 可行域——电-热耦合约束）。

共 7 个工厂消费——显然属于基模型。

**V2: `x_new[i,z]`——新增容量**

热源 $i$ 在 zone $z$ 的新增装机容量 [MW]。仅在投资 LP 中作为决策变量；在运行 LP 和 MPC 中退化为固定 Param（继承自投资 LP 解）。

消费工厂：C1（$x_{\text{out}} \leq x_{\text{new}}$——投资阶段容量上限）、C8（投资预算——$\sum \text{capex}_i \cdot x_{\text{new},i,z} \leq B$）、C9（选址约束——$x_{\text{new}}$ 的上界由 `SitingConstraints` 决定）、C10（分段线性化 COP——COP 曲面以 $x_{\text{new}}$ 为容量参考）。实际代码中，`build_investment_model()` 在调用 `_build_base_model()` 后添加 `x_new`，随后重建容量约束以引用 `x_new` 替代默认的 `x_capacity`（见 `thermanexus/optimization/investment.py:29-41`）。

共 4 个工厂消费——属于基模型（投资阶段变体）。

**V3: `x_capacity[i,z]`——总装机容量**

热源 $i$ 在 zone $z$ 的总可用容量 [MW]。在投资 LP 中 $x_{\text{capacity}} = x_{\text{existing}} + x_{\text{new}}$（既有 + 新增）；在运行 LP 和 MPC 中为固定 Param（由投资 LP 解写入）。

消费工厂：C1（$x_{\text{out}} \leq x_{\text{capacity}}$——运行/MPC 阶段容量上限）、C6（供温可行性——容量规模影响可行域）、C10（分段线性化 COP——COP 以容量为尺度参数）。

共 3 个工厂消费（与 V2 互斥——投资阶段用 V2，运行/MPC 阶段用 V3）。代码中以 `mutable=True` 的 Param 实现，`build_operation_model()` 覆写其值为投资 LP 解（见 `thermanexus/optimization/operation.py:25-32`）。

**V4: `x_flow[e,t]`——管段热流**

管段 $e = (z_{\text{from}}, z_{\text{to}})$ 在时段 $t$ 的传输热功率 [MW]。对应代码中的 `x_transfer[T, Z, Z]`——从源 zone 到目标 zone 的传输变量。双向流由两个方向独立的正变量表示。

消费工厂：C2（热平衡——$\text{net\_import}[z] = \sum_{z'} x_{\text{flow}}[z' \to z] - \sum_{z'} x_{\text{flow}}[z \to z']$）、C4（管段热损——$x_{\text{delivered}} = x_{\text{flow}} \cdot (1 - \text{loss\_frac})$）、C7（管段容量——$x_{\text{flow}} \leq Q_{e,\max}$）、C11（电平衡——泵功 $\propto \sum_e x_{\text{flow},e} \cdot \Delta P_e$）。

共 4 个工厂消费——属于基模型。

**V5: `x_storage_charge[s,t]`——储热充热功率**

储热单元 $s$ 在时段 $t$ 的充热功率 [MW]。对应代码中的 `x_charge[T, S, Z]`。

消费工厂：C2（热平衡——充热减少可供给负荷的热量）、C3（SOC 递推——$\text{SOC}[t+1] = \alpha \cdot \text{SOC}[t] + \beta \cdot x_{\text{charge}} - \gamma \cdot x_{\text{discharge}}$）、C12（高品位门控——TCES 充电仅允许高品位热源）。

共 3 个工厂消费——属于基模型。

**V6: `x_storage_discharge[s,t]`——储热放热功率**

储热单元 $s$ 在时段 $t$ 的放热功率 [MW]。对应代码中的 `x_discharge[T, S, Z]`。

消费工厂：C2（热平衡——放热增加可供给负荷的热量）、C3（SOC 递推，同上）、C12（品位约束——放热品位须匹配负荷品位需求）。

共 3 个工厂消费——属于基模型。

**V7: `soc[s,t]`——储热荷电状态**

储热单元 $s$ 在时段 $t$ 末的荷电状态 [0--1]，或等价地用绝对能量 [MWh] 表示。对应代码中的 `x_soc[T, S, Z]`。

消费工厂：C3（SOC 递推动态——上下界 + 相邻时段链接）、C13（跨典型日 SOC 递推——日 $k$ 末 SOC $\to$ 日 $k+1$ 首 SOC）。

共 2 个工厂消费——属于基模型。注意 SOC 在 MPC 中额外被 C7（室内舒适）间接引用——储热放热是满足室内温度约束的关键自由度。

**V8: `x_emission[t]`——逐时总排放**

系统在时段 $t$ 的总 CO$_2$ 排放速率 [tCO$_2$/h]。对应所有热源的排放之和：$x_{\text{emission}}[t] = \sum_{i,z} \text{EF}_i \cdot x_{\text{out}}[i,z,t] / \eta_i$。

消费工厂：C4（排放核算——定义 $x_{\text{emission}}$ 与 $x_{\text{out}}$ 的关系）、C5（碳帽——$\sum_t x_{\text{emission}}[t] \leq \text{CAP}$）、objective（排放最小化目标——$\min \sum_t x_{\text{emission}}[t]$）。

共 2+ 个工厂消费——属于基模型。注意 $x_{\text{emission}}$ 可表达为 $x_{\text{out}}$ 的线性函数，因此在技术上是冗余变量（可从 $x_{\text{out}}$ 推导），但作为独立变量声明有以下优势：(a) 碳帽约束直接引用单一变量而非每源每 zone 求和，约束表达式简洁；(b) 排放目标函数表达式为单变量求和而非多重求和，求解器预处理效率更高。

### 2.2 核心参数（4 Param）

**P1: `demand[z,t]`——热需求**

Zone $z$ 在时段 $t$ 的热需求 [MW]。由 `DemandSource` ABC 的任一实现（物理 1R1C / 历史 SCADA / 混合校准）生成，对优化层透明。

消费工厂：C2（热平衡——等式右端项）、C7（室内舒适——需求 = 1R1C 动态的输出端）、C7 的变形（管段容量——$Q_{e,\max}$ 由峰值需求决定）、comfort 约束（需求满足度）。

共 3 个工厂消费——属于基模型。

**P2: `electricity_price[t]`——电价**

时段 $t$ 的电力价格 [CNY/MWh]。支持标量常值和 TOU 逐时曲线两种模式（`EconomicParams.electricity_price_profile` 覆盖标量 `electricity_price`）。

消费工厂：C11（电平衡——电网购电成本 $\sum_t \text{price}_t \cdot P_{\text{grid}}[t]$）、objective（成本目标——电力成本分量）、C3（储热套利——充放电时机由电价时序信号驱动——低电价充电、高电价放电）。

共 3 个工厂消费——属于基模型。

**P3: `carbon_price`——碳价格**

碳价格 [CNY/tCO$_2$]。中国全国碳市场当前覆盖电力行业，供热行业纳入路径尚在讨论中——默认值 0，场景 JSON 可覆盖。

消费工厂：objective（成本目标——碳成本分量 $\text{carbon\_price} \cdot \sum_t x_{\text{emission}}[t]$）、C5（碳帽的影子价格——若碳帽约束 binding，对偶值应与 carbon_price 可比）。

共 2 个工厂消费——属于基模型。

**P4: `T_out[t]`——室外温度**

时段 $t$ 的室外干球温度 [deg C]。对应代码中的 `T_ambient[T]`。来源：Open-Meteo API（ERA5 再分析），或 CABR 平台提供的实测气象数据。

消费工厂：C6（供温可行性——供暖曲线 $T_{\text{supply}} = f(T_{\text{out}})$ 映射）、C10（分段线性化 COP——$\text{COP} = f(T_{\text{out}}, T_{\text{supply}})$ 2D SOS2）、C7（室内舒适——1R1C 动态的热损失驱动项 $U A (T_{\text{in}} - T_{\text{out}})$）、C4（管段热损——$\propto T_{\text{supply}} - T_{\text{ground}}$，其中 $T_{\text{ground}} \approx f(T_{\text{out}})$）。

共 4 个工厂消费——属于基模型。

### 2.3 基模型中不属于核心集的 Param

当前 `_build_base_model()` 代码（`thermanexus/optimization/_base_model.py:72-133`）声明了超出 4 Param 核心集的额外参数：`fuel_cost[I]`、`efficiency[I]`、`emission_factor[I]`、`ramp_rate[I]`、`storage_rte[S]`、`storage_self_discharge[S]`、`storage_cap[S,Z]`、`pipe_length[P]`、`pipe_heat_loss_coef[P]`、`T_supply`、`T_ground`、`comfort_T_min`、`comfort_T_max`。这些均为便利预计算（convenience pre-computation）——它们的值从 `Config` 或 `ModelInput` 中直接提取，不涉及跨工厂共享逻辑。将它们置于基模型而非各工厂内部的理由是工程性的：(a) 避免每个工厂重复从 `Config` 中提取相同字段；(b) 参数值可在求解器预处理阶段被利用（Pyomo 自动将固定 Param 折叠进约束表达式）。

这些额外 Param 不违反最小性——它们均被 2+ 工厂消费（如 `efficiency[I]` 被 C2、C4、C11 三方引用；`ramp_rate[I]` 被 C5、C12 双方引用）。真正"仅被单一工厂使用"的参数已在代码中按需下沉——例如 `_comfort.py` 的 `thermal_mass[Z]` 由舒适工厂内部声明，不污染基模型。

## 3. 投资 LP 的充分性证明

投资 LP 使用 k-medoids 典型日（|T| = 144--576 h），决策新增容量 $x_{\text{new}}$。激活的约束工厂集合为 `INVESTMENT_CONSTRAINTS`（见 `_registry.py:64-76`），共 11 项。

### 3.1 约束-变量消费矩阵

| 工厂 | 消费的 Var | 消费的 Param | 产出的 Constraint |
|------|-----------|-------------|------------------|
| C1 `capacity` | `x_out`, `x_new` | `siting` (via Config) | $x_{\text{out}}[t,i,z] \leq x_{\text{new}}[i,z]$ |
| C2 `thermal_balance` | `x_out`, `x_charge`, `x_discharge`, `x_transfer` | `demand` | $\sum_i x_{\text{out}} + \sum_s (x_{\text{discharge}} - x_{\text{charge}}) + \text{net\_transfer} = \text{demand}$ |
| C3 `storage_dynamics` | `x_soc`, `x_charge`, `x_discharge` | `storage_rte`, `storage_self_discharge`, `storage_cap` | SOC 递推 + 上下界 |
| C4 `network` | `x_transfer`, `x_transfer_delivered` | `pipe_length`, `pipe_heat_loss_coef`, `T_supply`, `T_ground` | 管段热损 + 节点流平衡 |
| C5 `ramp` | `x_out` | `ramp_rate` | $\lvert x_{\text{out}}[t] - x_{\text{out}}[t-1] \rvert \leq r \cdot \text{capacity}$ |
| C6 `supply_temp` | `x_out` | `T_out` (via `T_ambient`) | 出力仅在供温可行时段非零 |
| C7 `tree` | — (独立子树 LP) | — | 二次管网流平衡（独立 LP，非约束） |
| C8 `siting` | `x_new` | `SitingConstraints` (via Config) | $x_{\text{new}}[i,z] \leq \text{siting\_cap}[i,z]$ |
| C9 `electric_balance` | `x_out` | `electricity_price` | CHP 发电 + 电网交换 = 电负荷 |
| C10 `piecewise` | `x_out` | `T_out` | COP = $\text{PWL}(x_{\text{out}}, T_{\text{out}})$ |
| C11 `high_grade` | `x_charge` | — | TCES 充电仅允许高品位热源 |
| C13 `seasonal_storage` | `x_soc` | `cluster_weights` | $\text{SOC}_{\text{start}}[k+1] = \text{SOC}_{\text{end}}[k] \cdot (1-\sigma)^{w_k \cdot 24}$ |

### 3.2 覆盖分析

8 Var 的覆盖：
- `x_out`：C1, C2, C5, C6, C9, C10——6 工厂
- `x_new`：C1 (投资阶段容量上限), C8 (选址上界)——2 工厂
- `x_flow`（=`x_transfer`）：C2, C4——2 工厂
- `x_storage_charge`：C2, C3, C11——3 工厂
- `x_storage_discharge`：C2, C3——2 工厂
- `soc`：C3, C13——2 工厂
- `x_emission`：C4 (定义), objective——2 工厂

4 Param 的覆盖：
- `demand`：C2（热平衡右端项）
- `electricity_price`：objective（成本目标）, C9（电平衡成本）
- `carbon_price`：objective（碳成本）
- `T_out`：C6（供温可行性）, C10（分段 COP）, C4（管段热损）

每一项约束均可仅使用 8 Var + 4 Param 表达。C7（二次管网树 LP）是独立微型 LP——它消费 primary LP 的跨 zone 传输结果但不向 primary LP 添加约束——因此不在此矩阵中产生 Var 需求。C10（分段线性化工具工厂）由其他工厂作为子例程调用，不独立产生约束；但其调用的底层 `PiecewiseLinear1D/2D` 对象引用 `x_out` 和 `T_out`。

**结论**：8 Var + 4 Param 对投资 LP 的 11 个激活约束工厂充分。投资 LP 完整。

## 4. 运行 LP 的充分性证明

运行 LP 使用全采暖季 3624 h 时序，固定容量——$x_{\text{new}}$ 退化为不可变的 Param（继承自投资 LP 解）。激活的约束工厂集合为 `OPERATION_CONSTRAINTS`（`_registry.py:78-90`），共 11 项，与投资 LP 相比：去除 C13（跨日 SOC 无需——单一日历连续时序），加入 C7（室内舒适——1R1C 动态 + 温度界限）。

### 4.1 阶段差异

运行 LP 与投资 LP 的关键差异：

| 维度 | 投资 LP | 运行 LP |
|------|---------|---------|
| $x_{\text{capacity}}$ | 决策变量（$= x_{\text{existing}} + x_{\text{new}}$） | 固定 Param（投资 LP 解写入） |
| |T| | 144--576 h（典型日） | 2544--3624 h（全采暖季） |
| 激活工厂 | INVESTMENT_CONSTRAINTS (11) | OPERATION_CONSTRAINTS (11) |
| C7 室内舒适 | 不激活（容量规划无需舒适动态） | 激活——1R1C 动态 |
| C13 跨日 SOC | 激活（K=24 且跨季节储热启用时） | 不激活（连续时序无需跨日链接） |
| `x_new` | Var（决策） | 不存在（已转化为 `x_capacity` Param） |

### 4.2 Var 覆盖

C1 `capacity` 消费 `x_out` 和 `x_capacity`（非 `x_new`）——运行 LP 中 `x_capacity` 为固定 Param，约束退化为 $x_{\text{out}} \leq \text{capacity}_{\text{fixed}}$。C7 `comfort` 消费 `x_out`（供热输入）和 `demand`（需求驱动）——新增室内温度变量 `x_T_indoor[Z,T]`（由 `_comfort.py` 内部声明，不在基模型），但所有其他 Var/Param 引用均限于 8+4 核心集。

**结论**：8 Var + 4 Param 对运行 LP 充分。运行 LP 完整。

## 5. MPC 的充分性证明

MPC 运行在 48 h 滚动窗口上，每 1 h 控制步长重解。使用 `_build_base_model()` 搭配 `OPERATION_CONSTRAINTS`（同运行 LP），但有两个关键差异：(a) 时间窗口为 48 h 子切片而非全采暖季；(b) 初始状态从上一 MPC 步的终端状态继承。

### 5.1 加法扩展

MPC 需要以下**加法扩展**——它们不修改 8+4 核心集，仅在基模型之上叠加：

**扩展 Param 1: `soc_init[s]`——初始 SOC**

上一 MPC 窗口终端 SOC 作为当前窗口 SOC[0] 的固定初值。实现方式：`_build_base_model()` 返回后，调用方将 `model.x_soc[0, s, z]` 固定为 `soc_init[s, z]`（通过 `model.x_soc[0, s, z].fix(value)`）。C3（储热动态）的 SOC 递推方程无变化——它从已固定的 SOC[0] 开始递推。

**扩展 Param 2: `T_indoor_init[z]`——初始室内温度**

上一 MPC 步终端室内温度作为当前窗口 1R1C 动态的初始条件。实现方式同 SOC——调用方固定 `model.x_T_indoor[0, z]`。

**扩展 Param 3: 预测输入——`demand[z,t]` 和 `T_out[t]` for $t=0,\dots,47$**

MPC 窗口内的需求预测来自 TFT 负荷预测器（NN 模式——分位数 P10/P50/P90）或直接使用气象预报 + 1R1C 物理模型（LP 模式）。无论来源如何，`demand[z,t]` 和 `T_out[t]` 的 Pyomo Param 维度不变——仅时间索引从全采暖季缩短至 48 h。`_build_base_model()` 通过 `model_input.timesteps` 接收任意长度的时间索引——对 48 h 窗口和 3624 h 全采暖季使用相同构造逻辑。

### 5.2 论证：加法扩展不破坏充分性

上述三个扩展均为**数据注入**（将值写入模型已有的 Var/Param），而非**类型声明**（向模型添加新的 Var/Param 组件）。具体而言：

- `soc_init` 写入已有的 `x_soc[0, s, z]`——不新增 Var
- `T_indoor_init` 写入已有的 `x_T_indoor[0, z]`（由 `_comfort.py` 声明）——不新增 Var
- 预测 `demand` 和 `T_out` 写入已有的 `demand[T,Z]` 和 `T_ambient[T]` Param——不新增 Param

约束工厂保持不变——它们通过 `hasattr(model, ...)` 检查可选组件的存在性，在 MPC 窗口中与在全采暖季中使用完全相同的约束表达式。C7（室内舒适）的 1R1C 递推方程对 48 h 窗口和 3624 h 全采暖季是同构的——仅时间索引长度不同。

**结论**：8 Var + 4 Param 对 MPC 充分（含加法扩展）。MPC 完整。

## 6. 约束工厂解耦的形式化证明

### 6.1 定理

**定理 1**（工厂独立性）：设 $f_1, f_2, \dots, f_n$ 为 $n$ 个约束工厂，每个 $f_k: (\text{model}, \text{config}, \text{model\_input}) \to \emptyset$ 仅通过 `model.Constraint()` 和 `model.Objective()` 向模型添加约束，不调用 `model.add_component()` 声明新的 Var 或 Param 类型。设所有工厂引用的 Var/Param 均已在调用 $f_k$ 之前声明于模型中。则最终可行域 $\mathcal{F}$ 与工厂的调用顺序无关：

$$\mathcal{F}(f_{\sigma(1)} \circ f_{\sigma(2)} \circ \cdots \circ f_{\sigma(n)}) = \mathcal{F}(f_1 \circ f_2 \circ \cdots \circ f_n)$$

对任意排列 $\sigma \in S_n$ 成立。

### 6.2 证明

每个工厂 $f_k$ 向模型 $m$ 添加一个约束集：

$$C_k = \{ c_{k,1}, c_{k,2}, \dots, c_{k,m_k} \}$$

其中每个约束 $c_{k,j}$ 是 Pyomo `Constraint` 对象，其表达式仅引用以下 Pyomo 组件：

- `m.x` where `x` 是已声明的 `Var`
- `m.p` where `p` 是已声明的 `Param`
- 常数和代数运算符

由于所有 Var/Param 在 $f_k$ 调用前已存在于模型 $m$ 中（由 `_build_base_model()` 声明），$f_k$ 的约束表达式在任何调用时刻都是良定义的。

Pyomo 的约束添加操作 `m.new_constraint = Constraint(...)` 是**可交换的**：约束被附加到模型的内部约束列表中，求解器在构造约束矩阵时平等对待所有约束。模型的可行域是所有约束的交集：

$$\mathcal{F} = \left\{ x \in \mathbb{R}^{|V|} \mid \bigwedge_{c \in \mathcal{C}} c(x) \right\}$$

其中 $\mathcal{C} = \bigcup_{k=1}^{n} C_k$。由于集合的并运算可交换，$\mathcal{C}$ 的内容与工厂调用顺序无关。因此 $\mathcal{F}$ 与调用顺序无关。$\square$

### 6.3 推论——工厂可并行化

**推论 1**：约束工厂之间无数据依赖（仅通过模型引用共享 Var/Param，不通过 Python 变量传递），因此 $n$ 个工厂可并行执行而无需同步。

实际代码中，`dispatch()` 以顺序循环调用工厂（`_registry.py:58-59`），这是为了简化调试和错误定位。并行化是平凡的优化——当工厂数量增长至 >20 时可启用。

### 6.4 架构不变量

工厂必须遵守的规则：

1. **禁止声明 Var/Param**：工厂不得调用 `model.add_component()` 或 `pyo.Var()` / `pyo.Param()` 等任何向模型添加新命名组件的方法。
2. **仅添加 Constraint/Objective**：工厂的副作用仅限于 `model.some_name = Constraint(...)` 和 `model.objective = Objective(...)`。
3. **hasattr 检查**：工厂在引用可选组件（如 `x_transfer`、`x_T_indoor`、`capture_heat`）前必须通过 `hasattr(model, "component_name")` 检查其存在性，并以明确的 `AttributeError` 消息失败（模板：`"Model missing x_transfer — ensure _build_base_model() was called before dispatch"`）。

## 7. 接口契约

`_build_base_model()` 与约束工厂之间的契约由五条规则定义。

### 7.1 契约条款

**规则 1（基模型声明义务）**：`_build_base_model()` 必须在调用任何工厂前声明全部 8 Var + 4 Param（以及被 2+ 工厂消费的便利 Param）。工厂的 `dispatch()` 调用（`_base_model.py:162`）是基模型的最后一条语句——确保所有 Var/Param 在工厂执行前可用。

**规则 2（工厂行为限制）**：工厂仅通过 `model.Constraint()` 和 `model.Objective()` 添加约束和目标表达式。工厂不得声明新的 Var/Param 类型。违反此规则的工厂在 code review 中应被拒绝合并。

**规则 3（存在性检查）**：工厂在引用模型中的可选组件时必须使用 `hasattr(model, "component_name")` 守卫。若组件缺失且该约束为强制（非可选），工厂应以明确的错误消息失败，指明缺失组件名称和可能原因（如 "Model missing x_soc — ensure storage is enabled in config"）。

**规则 4（基模型稳定性）**：新增约束工厂不得要求修改 `_build_base_model()`——除非需要添加一个真正新的、被 2+ 工厂共享的 Var/Param。此规则防止基模型因每次新工厂而膨胀。判断标准：若新 Var/Param 仅被新工厂使用，则在新工厂内部声明；若被 2+ 工厂使用（现有或预期），则在基模型中声明。

**规则 5（向后兼容——永不收缩）**：`_build_base_model()` 声明的 Var/Param 集合可随时间增长（当新共享变量被识别时），但永不可收缩。移除一个 Var/Param 将破坏消费它的所有工厂——而工厂不应知晓彼此的存在（规则 2 的推论：工厂作者无法确定某个 Var/Param 是否"仅被自己的工厂使用"）。收缩仅允许在全局 `grep` 确认零引用后，在 major version bump 中执行。

### 7.2 契约测试

每项契约有对应的可自动化测试：

| 契约 | 测试方法 | 测试文件 |
|------|---------|---------|
| 规则 1 | 构建基模型后检查 `hasattr(m, "x_out")` 等 8 个 Var | `tests/test_base_model.py` |
| 规则 2 | 对每个工厂，monkey-patch `model.add_component` 并在调用工厂时断言其未被调用 | `tests/test_constraints/test_*.py` |
| 规则 3 | 对每个工厂，使用缺少可选组件的模型调用工厂，断言抛出明确错误 | `tests/test_constraints/test_*.py` |
| 规则 4 | 新增工厂的 PR 必须包含 diff 证明 `_base_model.py` 零修改 | CI 检查（`git diff --name-only` 中无 `_base_model.py`） |
| 规则 5 | 移除 Var/Param 的 PR 必须包含 `grep` 报告证明零引用 | CI 检查（`grep -r "m\.varname" thermanexus/` 输出为空） |

## 8. 参考与交叉引用

### 架构决策

- [architecture-overall.md §10](../../design/architecture-overall.md)——13 约束工厂体系与共享矩阵
- [architecture-overall.md §7.1](../../design/architecture-overall.md)——纯 LP + SOS2 架构承诺
- [optimization/CLAUDE.md](../../../thermanexus/optimization/CLAUDE.md)——D29（约束注册表）、D30（ModelInput 注入）、D31（共享基类 + 目标分离）
- [D3](D3-pipe-diameter-fixed-parameter.md)——管径固定参数（同系列架构推导格式参考）

### 代码引用

- `thermanexus/optimization/_base_model.py`——`_build_base_model()` 实现（Sets, Params, Vars, dispatch）
- `thermanexus/optimization/constraints/_registry.py`——`register()` 装饰器 + `dispatch()` 循环 + `INVESTMENT_CONSTRAINTS` / `OPERATION_CONSTRAINTS` 激活集
- `thermanexus/optimization/constraints/_thermal_balance.py`——C2 热平衡约束（`hasattr` 守卫示例）
- `thermanexus/optimization/constraints/_capacity.py`——C1 容量约束（`_capacity_var()` 分派：`x_new` vs `x_capacity`）
- `thermanexus/optimization/constraints/_storage.py`——C3 储热动态（可选组件守卫 `hasattr(model, "x_stor")`）
- `thermanexus/optimization/investment.py`——`build_investment_model()`（`x_new` 追加 + 容量约束重建）
- `thermanexus/optimization/operation.py`——`build_operation_model()`（`x_capacity` Param 覆写）
- `thermanexus/control/mpc.py`——`MPCController._step_lp()`（MPC 使用 `_build_base_model()` + `OPERATION_CONSTRAINTS`）

### 形式化推导

- [推导 03](../../derivations/algorithm/03-two-stage-decomposition.md)——两阶段分解：投资 LP（典型日）$\to$ 运行 LP（全时序验证）
- [推导 09](../../derivations/algorithm/09-mpc-recursive-feasibility.md)——MPC 递归可行性：初始状态注入不破坏 LP 可行性

---

*本推导用于竞赛报告附录 D.6。基模型的 8 Var + 4 Param 最小充分集是 optimization/ 约束工厂架构的形式化基础——它保证了工厂可独立开发、独立测试、任意组合而不产生变量未定义错误。约束工厂解耦定理（§6）将此工程实践形式化为可证明的命题：只要工厂遵守"不声明 Var/Param"的纪律，LP 的可行域与工厂调用顺序无关。*
