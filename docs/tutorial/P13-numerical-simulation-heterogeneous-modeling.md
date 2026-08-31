# P13: 数值仿真与异构建模 (Numerical Simulation and Heterogeneous Modeling)

**面向**: 全体 | **关联**: P4 (1R1C 建筑模型), P7 (MPC 架构), P12 (管网水力与 LP 逼近)

---

## 1. thermasim 的定位: 与 thermanexus 的关系

ThermaNexus 系统由两个核心库组成，各自承载不可互换的物理建模职责，由顶级编排层 orchestration 进程内组合（唯一后端 :8002）：

- **thermanexus**: 优化决策核心库。以 Pyomo + HiGHS 求解纯线性规划 (LP)，产出投资方案、调度计划和 MPC 控制指令。内部使用简化物理模型 (1R1C 建筑、分段线性化管网)，确保问题保持 LP 可解。
- **thermasim**: 仿真与数据生成纯库（零 HTTP）。以 SciPy + NumPy 求解非线性物理，不使用任何 LP 工具。内部使用高保真物理模型 (2R1C 建筑、非线性管网水力学)，不受 LP 可解性约束。

两库满足严格的零交叉依赖规则:

```
contracts/           ← 共享 Pydantic 类型 (ScenarioModel, ControlCommand, Observation)
  ↑            ↑
thermanexus/   thermasim/   ← 互不 import，由 orchestration 进程内组合（零 HTTP）
```

thermasim 不导入 thermanexus 的任何模块，不依赖 Pyomo 或 PyTorch。其依赖链仅限于 `contracts/` + NumPy + SciPy。同样，thermanexus 不导入 thermasim 的任何模块。组合只发生在 orchestration（`orchestration/backends/thermasim.py` 直接驱动 `SimulationEngine`），载荷类型由 `contracts/` 统一定义。

**thermasim 承载双功能面**:

1. **离线数据生成**: 从城市级参数出发，经四步流水线 (场景结构 → 气象剖面 → 热需求 → 电价曲线) 产出自包含的场景 JSON 与数值阵列。生成数据作为 thermanexus 优化管线和 MPC 训练的输入。
2. **在线 MPC 仿真响应**: 接收 thermanexus MPC 控制器发出的 `ControlCommand`，以高保真物理模型推进一个时间步，返回含传感器噪声的 `Observation`。此闭环构成 MPC 鲁棒性验证的异构测试平台。

两功能面共享同一套管网拓扑、建筑参数和气象数据，同置于 thermasim 单一纯库（零 HTTP，由 orchestration 进程内驱动）的理由即在于此共享。

---

## 2. 异构建模原则: 为什么仿真模型不等同于优化模型

### 2.1 优化模型的物理妥协

thermanexus 的优化管线要求所有约束和目标函数在决策变量空间中是线性的。这迫使物理模型做出两类妥协:

- **建筑热模型降阶**: 将墙体与室内空气合并为单一热容 (1R1C)，忽略围护结构的蓄热-释放滞后效应。ODE 为一阶线性: $C_{\text{indoor}} \cdot dT_{\text{indoor}}/dt = (T_{\text{out}} - T_{\text{indoor}})/R_{\text{eq}} + Q_{\text{heating}}$。
- **管网传输损失线性化**: 将非线性 Darcy-Weisbach 压降和 Colebrook 摩擦因子替换为分段线性近似 (SegmentedPipe)，压降与流速近似为线性关系。

这些妥协是 LP 可解性的必要代价。城市级供热系统 (30 节点、14 热源、3,624 小时) 若引入整数变量 (MILP) 或非线性约束 (NLP)，求解时间将从数十秒膨胀至不可接受的水平。

### 2.2 异构性的设计意图

thermasim 有意采用不同于 thermanexus 的物理模型:

| 物理子系统 | thermanexus (优化内模型) | thermasim (仿真模型) |
|---|---|---|
| 建筑热模型 | 1R1C (一阶 ODE) | 2R1C (二阶 ODE，状态空间) |
| 管网水力学 | 分段线性化 (LP-friendly) | 非线性 Darcy-Weisbach + Colebrook |
| 管网传热 | 定常热损失系数 | 瞬态管网热惯性 (管壁温度状态) |
| 热泵 COP | 恒定效率系数 | 非线性 Carnot COP + 部分负荷退化 |
| 储热 | 单节点能量平衡 | 分层水箱 + 浮力驱动对流 |

这种异构性不是缺陷，而是**有意为之的设计原则**。其理论基础来自模型预测控制 (MPC) 中的鲁棒性概念: 若控制器仅在训练所用模型上表现良好，则无法保证在真实物理系统上的性能。MPC 的鲁棒性应通过对**不同于内模型的仿真模型**进行闭环测试来验证。

### 2.3 异构性对鲁棒性验证的作用

MPC 鲁棒性验证闭环如下:

```
thermanexus MPC (1R1C 内模型)
    ↓ ControlCommand (source_setpoints, storage_commands)
thermasim 仿真 (2R1C + 非线性水力)
    ↓ Observation (node_temperatures + sensor noise)
thermanexus MPC (基于观测重新规划)
    → 重复 ...
```

若 thermanexus MPC 在 thermasim 的异构仿真中，能使所有建筑室内温度维持在 $[18, 22]\,^\circ\text{C}$ 舒适区间内，则控制策略对模型失配具有鲁棒性。反之，若两者使用完全相同的 1R1C 模型，闭环验证将退化为同义反复: 控制器在简化模型中表现良好，但无法证明其对真实物理的行为。

这一原则源自控制理论中的**内模-外模分离**: 控制器内模型 (1R1C + 线性化管网) 应足够简单以保证实时求解，而仿真外模型 (2R1C + 非线性水力) 应足够逼真以代表真实物理。鲁棒性 = 控制性能在外模型上的保有度。

---

## 3. 2R1C 建筑模型: 从 1R1C 到状态空间

### 3.1 1R1C 回顾 (from P4)

1R1C 模型将建筑抽象为单一热质量 (thermal mass)，由一个一阶常微分方程描述:

$$C \cdot \frac{dT_{\text{indoor}}}{dt} = \frac{T_{\text{out}} - T_{\text{indoor}}}{R_{\text{eq}}} + Q_{\text{solar}} + Q_{\text{internal}} + Q_{\text{heating}}$$

该模型假设墙体与室内空气温度始终相同，忽略了围护结构的蓄热延迟。在 LP 优化中，这一简化是合理的——供热调度的时间尺度 (1h) 远大于建筑内部空气的热时间常数 (约 10-30 min)，短期温度波动不会改变小时级的调度决策。

### 3.2 2R1C 扩展: 两个热质量，两种动力学

2R1C 模型引入两个热节点:

- **节点 0 (室内空气)**: 小热容 $C_{\text{indoor}}$ [J/K]，快动力学 (时间常数约 0.5-2 h)。接收供热、太阳辐射、内部得热，通过墙体与室外换热。
- **节点 1 (围护结构/墙体)**: 大热容 $C_{\text{wall}}$ [J/K]，慢动力学 (时间常数约 10-50 h)。与室内空气对流换热，同时向室外传导散热。

两个耦合的 ODE:

$$C_{\text{indoor}} \frac{dT_{\text{indoor}}}{dt} = \frac{T_{\text{wall}} - T_{\text{indoor}}}{R_{\text{wall}}} + \frac{T_{\text{out}} - T_{\text{indoor}}}{R_{\text{window}}} + Q_{\text{solar}} + Q_{\text{internal}} + Q_{\text{heating}}$$

$$C_{\text{wall}} \frac{dT_{\text{wall}}}{dt} = \frac{T_{\text{indoor}} - T_{\text{wall}}}{R_{\text{wall}}} + \frac{T_{\text{out}} - T_{\text{wall}}}{R_{\text{exterior}}}$$

其中 $R_{\text{wall}}$ 为室内空气-墙体对流热阻 [K/W]，$R_{\text{window}}$ 为窗户传热热阻，$R_{\text{exterior}}$ 为墙体外表面对流+辐射热阻。

**2R1C 的关键物理效应**: 供热停止后，墙体储存的热量仍持续向室内释放，允许室内温度在数小时内缓慢下降，而非立即跌落。这解释了集中供热系统中常见的"间歇供热仍可维持舒适"现象，以及夜间低温运行后早晨回温的滞后。

### 3.3 状态空间表述

将 2R1C 模型写成标准线性时不变 (LTI) 状态空间形式:

$$\frac{d\mathbf{x}}{dt} = \mathbf{A}_c \mathbf{x} + \mathbf{B}_c \mathbf{u}$$

其中状态向量 $\mathbf{x} = [T_{\text{indoor}}, T_{\text{wall}}]^T$，输入向量 $\mathbf{u} = [T_{\text{out}}, Q_{\text{solar}}, Q_{\text{internal}}, Q_{\text{heating}}]^T$。系统矩阵 $\mathbf{A}_c$ 和输入矩阵 $\mathbf{B}_c$ 由热导和热容参数确定。

### 3.4 矩阵指数离散化

连续时间 LTI 系统在零阶保持 (ZOH) 假设下的精确解为:

$$\mathbf{x}_{k+1} = e^{\mathbf{A}_c \Delta t} \mathbf{x}_k + \left(\int_0^{\Delta t} e^{\mathbf{A}_c \tau} d\tau\right) \mathbf{B}_c \mathbf{u}_k$$

thermasim 通过构造增广矩阵并计算矩阵指数来一次性获取离散化矩阵:

$$\mathbf{M} = \begin{bmatrix} \mathbf{A}_c \Delta t & \mathbf{I} \Delta t \\ \mathbf{0} & \mathbf{0} \end{bmatrix}, \quad e^{\mathbf{M}} = \begin{bmatrix} \mathbf{A}_d & \mathbf{\Gamma} \\ \mathbf{0} & \mathbf{I} \end{bmatrix}$$

其中 $\mathbf{A}_d = e^{\mathbf{A}_c \Delta t}$ 为离散时间状态矩阵，$\mathbf{\Gamma} = \int_0^{\Delta t} e^{\mathbf{A}_c \tau} d\tau$ 为积分矩阵，$\mathbf{B}_d = \mathbf{\Gamma} \cdot \mathbf{B}_c$ 为离散时间输入矩阵。

实现位于 `thermasim/models/rc_network.py` 的 `RCNetwork._discretize()` 方法，调用 `scipy.linalg.expm()`。

**为什么选择矩阵指数而非前向 Euler**: 前向 Euler 法 $\mathbf{x}_{k+1} = (\mathbf{I} + \mathbf{A}_c \Delta t) \mathbf{x}_k + \Delta t \mathbf{B}_c \mathbf{u}_k$ 是条件稳定的——要求 $\Delta t < 2/|\lambda_{\max}|$，其中 $\lambda_{\max}$ 是 $\mathbf{A}_c$ 的谱半径。对于典型 2R1C 参数，墙体节点对应的时间常数约 30 h，但室内空气节点的时间常数可小至 0.5 h，则前向 Euler 要求 $\Delta t < 1\,\text{h}$，对于 5 分钟步长已可接受。然而对于 $N > 2$ 的通用热网络 (如加入地面耦合、内墙)，最小时间常数可能降至几分钟，则前向 Euler 要求 $\Delta t <$ 数分钟，限制了步长的灵活性。

矩阵指数方法是**无条件稳定**的——其数值稳定域包含整个左半平面，步长仅受精度需求限制，不因稳定性崩溃。对于线性系统，它是时间连续的精确离散化，不会引入截断误差的累积。

**通用化**: RCNetwork 类并非限定于 2R1C——它是一个 N 节点热网络求解器。BuildingCluster 为每个 (典型建筑, 朝向) 对创建独立的二节点 RCNetwork，室内空气为节点 0，围护结构质量为节点 1，通过连接 `(0, 1, R_indoor_env)` 定义两者间的对流耦合。节点的热阻字典 `R["outdoor"]` 定义该节点到室外的直接传热路径。

### 3.5 RCNetwork 的输入与输出

`RCNetwork.step()` 接收六个参数:

- `T_out`: 室外气温 [degC]
- `GHI`: 水平面总太阳辐照度 [W/m^2]
- `Q_solar_fraction`: 有效太阳得热系数 (面积乘 SHGC 乘朝向因子)
- `Q_int`: 内部得热 (人员、设备) [W]
- `Q_supply`: 供热系统注入热量 [W]
- `dt_h`: 步长 [h]

返回字典 `{"T_indoor", "T_return", "Q_demand"}`。

其中 `Q_demand` 的计算并非简单返回输入 $Q_{\text{supply}}$，而是从节点 0 的净热损失速率反算——考虑了围护结构在当前时刻的真实温度状态，而非仅依赖室外稳态传热。

---

## 4. 非线性管网水力学

### 4.1 LP 方法回顾 (from P12)

thermanexus 的热力 LP 先求解热功率分配，再后验检查水力可行性。管网热损失使用分段线性化，压降-流量关系近似为线性。若后验检查发现水力不可行 (压降过大、流速超限)，则标记违规并调整。

### 4.2 thermasim 的非线性求解

thermasim 直接求解完整的非线性水力学方程，不做线性化。

**Darcy-Weisbach 方程**: 单根管道的摩擦压降为:

$$\Delta P = f \cdot \frac{L}{D} \cdot \frac{\rho v |v|}{2}$$

其中 $f$ 为 Darcy 摩擦因子 (无量纲)，$L$ 为管长 [m]，$D$ 为内径 [m]，$\rho$ 为水密度 [kg/m^3]，$v$ 为流速 [m/s]。压降与流速平方成正比——这一非线性是 LP 必须回避的。

**Colebrook 摩擦因子**: 湍流区 ($Re > 2300$) 的摩擦因子由隐式 Colebrook 方程确定:

$$\frac{1}{\sqrt{f}} = -2 \log_{10}\left(\frac{\varepsilon}{3.7 D} + \frac{2.51}{Re \sqrt{f}}\right)$$

其中 $\varepsilon$ 为管壁绝对粗糙度 [m]，$Re = \rho v D / \mu$ 为 Reynolds 数。该方程是隐式的——摩擦因子 $f$ 出现在等式两侧，必须迭代求解。

**为什么 Colebrook 是隐式的**: 湍流的物理本质决定了摩擦因子依赖于自身。湍流边界层的厚度和粗糙度突出高度共同决定摩擦阻力，而边界层结构又取决于摩擦速度 $u_* = v\sqrt{f/8}$。这是一个自洽条件: 需要 $f$ 来计算湍流结构，而湍流结构又决定 $f$。Colebrook 方程是 Nikuradse 粗糙管实验数据和 Prandtl 光滑管理论的工程拟合，其隐式形式反映了该物理自洽性。

thermasim 中使用 `scipy.optimize.fsolve` 求解 Colebrook 方程，初始猜测使用 Swamee-Jain 显式近似，备选方案为不动点迭代 (`_colebrook_fixed_point`)。对于层流 ($Re < 2300$)，直接使用解析解 $f = 64/Re$。

### 4.3 全局梯度算法 (GGA)

多管管网的非线性求解使用全局梯度算法 (Global Gradient Algorithm)，这是 Todini 和 Pilati (1987) 为供水管网提出的专用 Newton-Raphson 方法。

管网满足两类方程:

1. **节点质量守恒**: $\mathbf{A}^T \mathbf{q} = \mathbf{d}$，其中 $\mathbf{A}$ 为管-节点关联矩阵 ($n_{\text{pipes}} \times n_{\text{nodes}}$)，$\mathbf{q}$ 为管流量向量，$\mathbf{d}$ 为节点需求向量。
2. **管道本构关系**: $\Delta h = \mathbf{R} |\mathbf{q}| \mathbf{q} - \mathbf{A}\mathbf{z}$，其中 $\mathbf{R}$ 为管阻系数对角阵，$\mathbf{z}$ 为节点高程。

GGA 的每次 Newton-Raphson 迭代中:

$$\mathbf{H} \cdot \Delta \mathbf{h} = \mathbf{A}^T \mathbf{q}^{(k)} - \mathbf{d} - \mathbf{A}^T \mathbf{D}^{-1} \mathbf{h}_L$$

其中 $\mathbf{H} = \mathbf{A}^T \mathbf{D}^{-1} \mathbf{A}$ 为 (稀疏) Schur 补矩阵，$\mathbf{D}$ 为水头损失对流量的导数对角阵，$\mathbf{h}_L$ 为当前流量下的水头损失向量。

固定参考节点 (节点 0) 的压力为零后求解修正线性系统，更新水头: $\mathbf{h}^{(k+1)} = \mathbf{h}^{(k)} + \Delta\mathbf{h}$，再更新流量: $\mathbf{q}^{(k+1)} = \mathbf{q}^{(k)} - \mathbf{D}^{-1}(\mathbf{A}\mathbf{h}^{(k+1)} + \mathbf{h}_L)$。

收敛判据为节点质量守恒残差的无穷范数小于 $10^{-8}$，最大迭代 100 次。若未收敛，返回 NaN 数组——调用方 (NetworkSimulator) 将回退到上一时间步的状态。

### 4.4 水的物性

thermasim 提供温度相关的水密度和动力黏度函数 (位于 `thermasim/models/hydraulics.py`):

- **密度**: 基于 IAPWS 简化公式，在 0-100 degC 范围内精度约 0.1% (相对于 4 degC 密度最大值):

$$\rho(T) = \rho_{\max} \left[1 - \frac{(T - 4)^2 (T + 288.9414)}{508929.2 (T + 68.12963)}\right]$$

- **动力黏度**: $\mu(T) = 2.414 \times 10^{-5} \cdot 10^{247.8 / (T + 133.15)}$ [Pa.s]

温度对黏度的影响显著: 水在 40 degC 的黏度约为 20 degC 的一半，这意味着供热管网在高温运行时摩擦压降更小——水温直接影响水力求解结果。

### 4.5 管网热惯性

thermasim 的 NetworkSimulator 不仅求解水力，还跟踪每根管道的管壁温度瞬态变化。管道的一阶热 ODE:

$$C_{\text{pipe}} \frac{dT_{\text{pipe}}}{dt} = \frac{T_{\text{water}} - T_{\text{pipe}}}{R_{\text{conv}}} - \frac{T_{\text{pipe}} - T_{\text{ground}}}{R_{\text{insul}}}$$

该 ODE 在每个时间步内以解析解更新 ($T_{\text{water}}$ 取零阶保持):

$$T_{\text{pipe}}(t + \Delta t) = T_{\infty} + [T_{\text{pipe}}(t) - T_{\infty}] \cdot e^{-\lambda \Delta t}$$

其中 $\lambda = (a_1 + a_2)/C_{\text{pipe}}$，$a_1 = 1/R_{\text{conv}}$，$a_2 = 1/R_{\text{insul}}$，$T_{\infty} = (a_1 T_{\text{water}} + a_2 T_{\text{ground}})/(a_1 + a_2)$。

这与建筑模型的矩阵指数方法类似——都是解析解而非前向 Euler。管线热惯性意味着管网在热源启停后仍有一定时间的"余热"，影响用户端的供水温度感知。

---

## 5. 数据生成管线

thermasim 的数据生成管线 (`thermasim/generation/pipeline.py`) 编排四步合成数据生成:

1. **场景生成** (`generate_scenario`): 从城市级参数 (城市坐标、分区建筑配比、技术组合、管网密度) 生成完整的 ScenarioModel，包括空间拓扑 (分区、管网、热源选址)、技术参数和时序配置。

2. **气象生成** (`generate_weather`): 基于城市纬度和经度、采暖季起止日期和时间分辨率，生成 WeatherProfile (含逐时室外温度 $T_{\text{amb}}$、GHI、风速)。当前版本使用统计模型; 未来可接入 ERA5 再分析数据或典型气象年 (TMY)。

3. **热需求生成** (`generate_demand`): 使用 thermasim 的 2R1C 建筑模型，基于生成的气象数据模拟建筑集群的逐时热需求。这是"离线仿真"模式——无供热系统作用，仅计算各分区的自由运行热需求。注意: 此阶段使用 2R1C (非 1R1C)，使训练数据本身已包含围护结构蓄热效应。

4. **电价生成** (`generate_electricity_price`): 基于中国一般工商业分时电价结构 (尖峰 10-12h, 14-17h; 高峰 8-10h, 12-14h, 17-19h; 平段 6-8h, 19-22h; 谷段 22-6h) 生成 ElectricityPriceCurve。峰谷比 3:1。

管线的输出为包含四种数据的聚合字典，封装为 `GeneratedScenario` Pydantic 模型后返回。该输出直接供 thermanexus 的优化管线和 MPC 训练消费。

### 5.1 传感器噪声注入

thermasim 提供三种传感器噪声模型 (`thermasim/simulation/noise.py`):

- **温度噪声**: 加性高斯噪声 $\mathcal{N}(0, 0.3)$ [degC]。故障模式: 线性漂移 (5 degC/24h)。
- **流量噪声**: 乘性高斯噪声 $\mathcal{N}(0, 2\%)$。故障模式: 传感器冻结 (返回上一时刻读数)。
- **储热 SOC 噪声**: 加性高斯噪声 $\mathcal{N}(0, 0.01)$。故障模式: 均匀跳变 $\mathcal{U}(-0.1, 0.1)$。

噪声注入服务于两个目的: (a) 为 ML 训练数据增加真实感 (SCADA 数据天然含噪); (b) 在 MPC 闭环测试中引入测量不确定性，验证控制器对传感器误差的容忍度。

---

## 6. MPC 仿真响应模式: 异构闭环

### 6.1 仿真引擎结构

`SimulationEngine` (`thermasim/simulation/engine.py`) 是 thermasim 的公共 API 入口。在每个时间步，它通过 **Gauss-Seidel 不动点迭代**耦合四个子模型:

1. `BuildingCluster` — 分区级建筑热动力学 (2R1C)
2. `LayeredStorage` — 分层储热水箱 (含浮力对流)
3. `HeatSourceModel` — 非线性热源 (含 Carnot COP/爬坡约束)
4. `NetworkSimulator` — 水力-热力耦合管网

Gauss-Seidel 迭代顺序为: 建筑 → 储热 → 热源 → 管网。收敛判据为所有节点的供水温度变化最大值 $\max_i |T_{\text{supply},i}^{(k+1)} - T_{\text{supply},i}^{(k)}| < 0.01\,^\circ\text{C}$。最大迭代次数为 10，若未收敛则返回最后一次结果 (不抛异常)，保证演示不被阻塞。

### 6.2 step() 方法流程

`SimulationEngine.step(command)` 接收 thermanexus MPC 发来的 `ControlCommand` (含 `source_setpoints`: 热源输出功率设定值 [MW]，`storage_commands`: 储热充放指令 [MW])，执行一次完整的 Gauss-Seidel 耦合求解，并返回 `Observation`:

```
step(command):
  ① 读取当前步气象数据 (T_amb, GHI)
  ② Gauss-Seidel 迭代 (最多 10 次):
     a. BuildingCluster.step — 计算各分区热需求和回水温度
     b. LayeredStorage.step — 充放热，更新分层温度和 SOC
     c. HeatSourceModel.step — 爬坡约束、COP 修正、出力限制
     d. NetworkSimulator.step — 水力求解 + 管壁温度瞬态更新
     e. 检查温度收敛
  ③ 施加传感器噪声 (温度、流量、SOC)
  ④ 组装 Observation 对象并返回
  ⑤ 步数 +1
```

### 6.3 异构闭环的完整流程

```
初始化 (离线):
  thermasim generate_scenario → ScenarioModel → 存入 config/*.json
  thermasim generate_weather → WeatherProfile
  thermasim generate_demand → DemandProfile
  → 全部输入 thermanexus 进行投资/调度优化

MPC 在线运行:
  POST /simulate/init → 加载 scenario + weather → warm_up (72h 自由运行)
  LOOP:
    thermanexus MPC 求解 (1R1C 内模型) → POST /simulate/step (ControlCommand)
    thermasim step (2R1C + 非线性水力) → 返回 Observation (含噪声)
    thermanexus MPC 基于 Observation 重新规划 → 下一 ControlCommand
    ...
  直至采暖季结束或室内温度越限
```

### 6.4 热源与储热的非线性特征

**热源 COP 模型** (`thermasim/simulation/source.py`): 热泵 COP 建模为 Carnot COP 的放缩:

$$\text{COP} = \eta_{\text{carnot}} \cdot \frac{T_{\text{supply}} + 273.15}{(T_{\text{supply}} - T_{\text{amb}})} \cdot \eta_{\text{cycle}}$$

此外引入部分负荷退化: 当部分负荷率 PLR > 0.2 时 $\text{COP}_{\text{pl}} = \text{COP} \cdot (0.85 + 0.15 \cdot \text{PLR})$; PLR <= 0.2 时 COP 降至满负荷的 70%。化石燃料热源使用恒定效率。环境温度低于 -15 degC 时引入额外容量降额 (2%/K)。

**分层储热模型** (`thermasim/simulation/storage.py`): 储热水箱离散为 $n$ 层，跟踪每层温度。充热时热水从顶层注入、温跃层向下推移; 放热时冷水从底层进入、冷锋向上移动。层间温差超过 0.5 K 时触发浮力驱动对流混合 (混合 50% 温差)。该模型捕捉了真实储热水箱的温度分层效应——SOC 不能简单以总能量比例表示，而是取决于温度分布形状。

---

## 7. 在项目文件中的位置

| 文件 | 职责 |
|---|---|
| `thermasim/models/rc_network.py` | RCNode 数据类, RCNetwork (N 节点状态空间 + expm 离散化) |
| `thermasim/models/hydraulics.py` | PipeSegment, Colebrook 摩擦因子, solve_network (GGA), 水物性 |
| `thermasim/simulation/engine.py` | SimulationEngine — Gauss-Seidel 耦合, 公共 API |
| `thermasim/simulation/building.py` | BuildingCluster — 建筑集群 (2R1C 按典型建筑+朝向) |
| `thermasim/simulation/network.py` | NetworkSimulator — 水力-热力耦合, 管壁瞬态温度 |
| `thermasim/simulation/source.py` | HeatSourceModel — 非线性 COP, 爬坡约束 |
| `thermasim/simulation/storage.py` | LayeredStorage — 分层储热, 浮力对流 |
| `thermasim/simulation/noise.py` | 传感器噪声注入 (温度/流量/SOC, 含故障模式) |
| `thermasim/generation/pipeline.py` | 四步数据生成流水线 |
| `orchestration/api/routes/simulate.py` | 原 thermasim 端点并入（in-process 引擎）: `/scenario/generate`, `/simulate/init`, `/simulate/step` |
| `contracts/mpc.py` | ControlCommand, Observation, NoiseFlags — MPC 协议契约 |
| `contracts/scenario.py` | ScenarioModel 等场景配置 Pydantic 模型 |
| `docs/design/architecture-overall.md` | §2.1 (thermasim 在系统总图中的位置), §7.5 (MPC 异构双模式) |

### 7.1 延伸阅读——相关推导

- [`1R1C 模型误差上界`](../derivations/physics/A4-1r1c-error-bound.md) —— 1R1C 模型误差上界：为什么需要 2R1C——墙体热容对"延迟冷却"效应的贡献
- [`管网水力学全耦合模型`](../derivations/physics/C3-network-hydraulics.md) —— 管网水力学全耦合模型：Darcy-Weisbach + Colebrook + Newton-Raphson 全局梯度算法
- [`热力-水力解耦 vs 全耦合的误差对比`](../derivations/algorithm/06-hydraulic-decoupling-error.md) —— 热力-水力解耦 vs 全耦合的误差对比：thermasim 全耦合的物理保真度优势
- [`MPC 递归可行性在异构仿真中的保持条件`](../derivations/algorithm/09-mpc-recursive-feasibility.md) —— MPC 递归可行性在异构仿真中的保持条件

---

## 8. 习题

**(a)** 给定以下 2R1C 参数:
$$\begin{aligned}
R_{\text{wall}} &= 0.01\ \text{K/W}, \quad R_{\text{window}} = 0.05\ \text{K/W}, \quad R_{\text{exterior}} = 0.02\ \text{K/W} \\
C_{\text{indoor}} &= 10^6\ \text{J/K}, \quad C_{\text{wall}} = 5 \times 10^7\ \text{J/K}
\end{aligned}$$

写出连续时间状态空间矩阵 $\mathbf{A}_c$ (2x2) 和 $\mathbf{B}_c$ (2x4)。提示: 参考 3.3 节的状态方程，从节点间的导纳 (conductance, $1/R$) 构建 $\mathbf{A}_c$。

**(b)** 解释为什么矩阵指数离散化优于前向 Euler 用于热仿真。给出一个数值例子: 设 $\mathbf{A}_c$ 的特征值为 $\lambda_1 = -0.5$ h^{-1}, $\lambda_2 = -0.02$ h^{-1} (分别对应室内空气约 2 h 和墙体约 50 h 的时间常数)。计算前向 Euler 的稳定条件 $\Delta t < 2/|\lambda_{\max}|$，并判断 1 h 步长是否稳定。若模型扩展为 3 节点 (加入地面耦合，新增特征值 $\lambda_3 = -10$ h^{-1})，前向 Euler 的稳定步长上限变为多少？

**(c)** Colebrook 摩擦因子方程:

$$\frac{1}{\sqrt{f}} = -2 \log_{10}\left(\frac{\varepsilon}{3.7D} + \frac{2.51}{Re\sqrt{f}}\right)$$

解释为何该方程必须迭代求解——摩擦因子 $f$ 出现在等式两侧的物理原因是什么？在什么流动状态下该方程退化为显式 (不需要迭代)？

**(d)** 为什么 thermasim 有意使用不同于 thermanexus 的物理模型？如果两平台都使用相同的 1R1C 建筑模型和线性化管网，MPC 闭环验证会出现什么问题？从控制理论角度，解释异构仿真如何提供比同构仿真更强的鲁棒性保证。
