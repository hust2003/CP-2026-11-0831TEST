# P7. 模型预测控制入门

> 面向全体队员 | 预估阅读时间：45 min | 前置知识：P1（线性规划基础）、P4（集中供热物理基础）

---

## 1. 什么是模型预测控制

### 1.1 核心思想：滚动时域优化

模型预测控制（Model Predictive Control, MPC）的核心思想可以用四个步骤概括：

1. **预测（Predict）**：使用数学模型预测系统在未来 $N$ 步的行为
2. **优化（Optimize）**：在这 $N$ 步上求解一个最优控制问题
3. **执行第一步（Execute First）**：仅实施第一个控制动作
4. **重测重算（Re-measure, Re-optimize）**：下一个时刻，重新测量系统状态，回到步骤 1

这一循环被称为 **滚动时域控制（receding horizon control）**：控制窗口始终向前滚动 $N$ 步，但每次只执行第一步。形象地说，就像驾驶员看前方道路——你看着前方 200 米规划方向盘和油门，但你只在当前这一秒转动方向盘。下一秒，你重新看前方 200 米，重新规划。

MPC 的数学表述如下。设系统状态方程为 $\mathbf{x}_{t+1} = f(\mathbf{x}_t, \mathbf{u}_t)$（其中 $\mathbf{x}_t$ 是状态向量，$\mathbf{u}_t$ 是控制输入），在时刻 $t$ 求解：

$$\begin{aligned}
\min_{\mathbf{u}_{t}, \dots, \mathbf{u}_{t+N-1}} \quad & \sum_{k=0}^{N-1} \ell(\mathbf{x}_{t+k}, \mathbf{u}_{t+k}) + V_f(\mathbf{x}_{t+N}) \\
\text{s.t.} \quad & \mathbf{x}_{t+k+1} = f(\mathbf{x}_{t+k}, \mathbf{u}_{t+k}), \quad k = 0, \dots, N-1 \\
& \mathbf{x}_{t+k} \in \mathcal{X}, \quad \mathbf{u}_{t+k} \in \mathcal{U}, \quad k = 0, \dots, N-1 \\
& \mathbf{x}_t = \hat{\mathbf{x}}_t \quad (\text{当前测量状态})
\end{aligned}$$

求得最优序列 $\mathbf{u}_t^*, \dots, \mathbf{u}_{t+N-1}^*$，仅执行 $\mathbf{u}_t^*$。在 $t+1$ 时刻，重新测量状态 $\hat{\mathbf{x}}_{t+1}$，以 $N$ 步新窗口重新求解。

### 1.2 为什么滚动：开环 vs 闭环

如果模型完美、预测完美、没有扰动，我们只需要求解一次——执行全部 $N$ 步。但在实际系统中：

- **气象预报会更新**。48 小时前的天气预报和当前实测有偏差。
- **模型不完美**。1R1C 建筑模型是集总参数近似，有结构误差。
- **存在未建模扰动**。太阳辐射云层遮挡、用户开窗行为、管网泄漏。

滚动时域将这些不确定性转化为持续修正：每 1 小时用最新气象预报和实测室内温度重新求解，修正之前预测的偏差。这就是反馈（feedback）的本质——通过持续重测消解累积误差。

### 1.3 与 PID 控制的对比

PID 控制（比例-积分-微分）是工业控制中最常用的方法。它的控制律为：

$$u(t) = K_p e(t) + K_i \int_0^t e(\tau) d\tau + K_d \frac{de(t)}{dt}$$

其中 $e(t) = T_{\text{setpoint}} - T_{\text{indoor}}(t)$ 是温度偏差。PID 的优势是简单、不需要模型、计算量极小。但它有三个根本性局限，在供热系统中尤为突出：

**局限一：无约束感知。** PID 根据偏差计算控制量，不知道热泵最大出力是 60 MW。如果 $e(t)$ 很大（寒潮来袭），PID 可能指令热泵出力 80 MW——物理上不可实现。而 MPC 将"热泵 $\leq$ 60 MW"作为约束直接嵌入优化问题——解出来的一定在物理能力内。

**局限二：无前视能力。** PID 只对当前时刻的偏差做出反应。如果气象预报显示 6 小时后气温将骤降，PID 不会提前提高供热出力、不会提前储热。MPC 看 48 小时前视——看到寒潮预兆，现在就开始增加储能。

**局限三：无法处理多输入耦合。** 供热系统同时控制 CHP 出力、热泵出力、储热充放——多个控制量耦合，改变一个会影响其他。PID 需要对每个控制量独立调参，参数间互相影响（耦合）。MPC 通过在优化问题的约束中编码这些耦合关系，一次性求解所有控制量。

简言之：PID 是**反应式**的——根据当前误差调节；MPC 是**预判式**的——基于未来预测优化当前动作。

---

## 2. MPC 的三个关键要素

### 2.1 预测模型（Prediction Model）

预测模型回答"如果现在采取某组控制动作，系统在接下来的 $N$ 步将如何演化"。在 ThermaNexus 中，预测模型由两部分组成：

**建筑 1R1C 模型**（详见 `thermanexus/physics/building.py`）。室内温度动态方程为：

$$C \frac{dT_{\text{in}}}{dt} = \frac{T_{\text{out}} - T_{\text{in}}}{R} + Q_{\text{solar}} + Q_{\text{internal}} + Q_{\text{heating}}$$

其中 $C$ 为建筑热容 [kWh/K]，$R$ 为围护结构热阻 [K/kW]，$Q_{\text{heating}}$ 为供热功率 [kW]。离散化后（时间步长 $\Delta t = 1$ h）：

$$T_{\text{in}}^{t+1} = T_{\text{in}}^t + \frac{\Delta t}{C} \left( \frac{T_{\text{out}}^t - T_{\text{in}}^t}{R} + Q_{\text{solar}}^t + Q_{\text{internal}}^t + Q_{\text{heating}}^t \right)$$

**储热 SOC 递推**（详见约束工厂 C3 `add_storage_dynamics`）。储热罐在时刻 $t$ 的荷电状态（State of Charge, SOC）为：

$$\text{SOC}_s^{t+1} = \text{SOC}_s^t \cdot (1 - \sigma_s) + \eta_s^{\text{ch}} \cdot p_{s,t}^{\text{ch}} \cdot \Delta t - \frac{1}{\eta_s^{\text{dis}}} \cdot p_{s,t}^{\text{dis}} \cdot \Delta t$$

其中 $\sigma_s$ 为自放热率（每小时热损比例），$\eta_s^{\text{ch}}$ 和 $\eta_s^{\text{dis}}$ 分别为充放热效率，$p_{s,t}^{\text{ch}}$ 和 $p_{s,t}^{\text{dis}}$ 为充放热功率。

这两组差分方程构成 MPC 的预测模型。它们是线性方程——可以用 LP 精确表示，不需要线性化近似。

### 2.2 成本函数（Cost Function）

MPC 在每个 48 小时窗口中最小化总运行成本：

$$J = \sum_{k=0}^{47} \left( \sum_{i \in \mathcal{I}} c_i^{\text{fuel}} \cdot p_{i,t+k} + c_t^{\text{electricity}} \cdot p_{t+k}^{\text{grid}} + c^{\text{carbon}} \cdot e_{t+k}^{\text{CO2}} \right)$$

其中 $c_i^{\text{fuel}}$ 为热源 $i$ 的单位燃料成本（天然气 ~0.35 CNY/kWh，生物质 ~0.18 CNY/kWh），$c_t^{\text{electricity}}$ 为 TOU（分时）电价（峰 1.2 / 平 0.7 / 谷 0.3 CNY/kWh），$c^{\text{carbon}}$ 为碳价（~80 CNY/tCO2，依据全国碳市场 2024–2025 均价）。注意投资成本（CAPEX）不在 MPC 的成本函数中——MPC 使用投资 LP 已确定的容量，只优化运行成本。

### 2.3 约束（Constraints）

MPC LP 激活的约束子集（参见 `thermanexus/optimization/constraints/` 注册表）包括：

| 约束 | 内容 | 示例 |
|------|------|------|
| C2 热平衡 | 各 zone 逐时供需平衡 | $\sum \text{source} + \sum \text{discharge} - \sum \text{charge} + \sum \text{transfer} = \text{demand}$ |
| C3 储热动态 | SOC 递推 + 上下界 + 充放速率 | $\text{SOC} \in [0, \text{capacity}]$ |
| C4 管网传输 | 管段热损 + 节点压力平衡 | 热损 = $\beta \cdot$ 流量 · 管长 |
| C5 爬坡率 | 源出力变化速率限制 | $\vert P_t - P_{t-1} \vert \leq r \cdot \text{capacity}$ |
| C6 供温可行性 | 热源能否达到当前管网供温 | $p_{i,t} \leq \text{capacity}_i \cdot \text{feasible}[i,t]$ |
| C7 室内舒适 | 1R1C 动态 + 舒适温度带 | $T_{\text{in}} \in [18, 22]^\circ\text{C}$ |

C7 舒适约束是 MPC 独有的优势——投资 LP 不关心逐时室内温度（只关心总容量是否够），运行 LP 虽然带 C7 但是开环全季规划。只有 MPC 在闭环中验证：不完美气象预测下，舒适约束是否仍然满足？详见第 8 节的三级验证关系。

---

## 3. 我们的 MPC 架构

### 3.1 三级推理链

ThermaNexus 的 MPC 推理链（每 1 小时控制周期，服务端执行）：

```
state + weather
  -> LoadForecasterTFT (ONNX Runtime)   -> 48h demand (P10/P50/P90)
  -> MPCPolicy ResMLP (ONNX Runtime)    -> 1h dispatch
  -> Projection LP (~100 var, <5ms)     -> feasible dispatch
  -> 执行 1h -> 观测实际状态 -> 下一周期
```

这一推理链的设计遵循"加速而非替代"原则——LP 始终可用，NN 只是加速器。

### 3.2 LoadForecasterTFT：分位数负荷预测

TFT（Temporal Fusion Transformer）是一个基于注意力机制的时序预测模型（Lim et al. 2021）。在 ThermaNexus 中，TFT 的输入是过去 72 小时的实测负荷 + 室外温度 + 时间特征（小时、星期、是否为节假日），输出是未来 48 小时的**分位数预测**：

- **P10**（乐观分位）：实际负荷有 10% 概率低于此值——天气比预期暖
- **P50**（中位数）：最可能发生的负荷轨迹
- **P90**（悲观分位）：实际负荷有 10% 概率高于此值——天气比预期冷

模型架构参数：4 个注意力头（attention heads），4 层编码器-解码器，隐层维度 256，LSTM 编码器隐层 256，总参数量约 5M。训练使用 pinball loss（分位数回归的标准损失），200 epochs。导出为 ONNX fp16 格式（~12.5 MB），通过 ONNX Runtime 推理。

### 3.3 MPCPolicy ResMLP：状态到动作的映射

MPCPolicy 是一个残差多层感知机（Residual MLP, ResMLP），学习映射"系统状态 + 负荷预测 $\to$ 最优调度"：

- **输入**：48 小时负荷预测（P50）+ 当前 SOC + 室内温度 + 时间特征，状态维度约 80
- **输出**：8 类热源 $\times$ Z 个 zone 的出力 + 储热充放指令，动作维度约 30
- **架构**：5 个残差块（residual blocks），隐层维度 512，LayerNorm + GELU 激活函数，总参数量约 1.3M
- **训练**：500 epochs，MSE（均方误差）损失 + augmented Lagrangian 软约束惩罚项
- **导出**：ONNX fp16 格式（~2.6 MB）

### 3.4 Projection LP：安全网中的安全网

Projection LP（`thermanexus/control/projection.py`，推导 17）是独立的微型优化问题——约 100 个变量，求解时间小于 5ms。其功能是：接收 NN 输出的原始调度指令，投影到物理可行域上。

具体而言，设 NN 输出为 $\mathbf{u}^{\text{NN}}$，Projection LP 求解：

$$\begin{aligned}
\min_{\mathbf{u}} \quad & \| \mathbf{u} - \mathbf{u}^{\text{NN}} \|_1 \\
\text{s.t.} \quad & \text{C2 热平衡} + \text{C3 储热动态} + \text{C7 舒适约束}
\end{aligned}$$

为什么需要 Projection LP？神经网络是模式匹配器——在训练数据分布内的输入上表现良好，但在分布外（out-of-distribution）输入上可能输出违反物理规律的调度。例如，NN 可能输出"储热放热 150 MWh"而当前 SOC 只有 80 MWh——违反了储热容量约束。Projection LP 将这种不可能的输出拉到最近的可行点——确保了"NN 永远不可能违反物理规律"。

这一设计的关键哲学是 **安全性由构造保证（safety-by-construction）**：即使 NN 完全失败，Projection LP 也会输出一个物理可行的调度。如果连 Projection LP 都无解（意味着没有任何调度能满足舒适约束——极端寒潮），则自动回退到 LP 模式。

---

## 4. 双模式设计

### 4.1 两种运行模式

| 模式 | 延迟 | 正确性 | 用途 | 失效处理 |
|------|------|--------|------|---------|
| LP mode | <0.5 s | 构造保证（simplex 算法正确性） | 生产控制、结果验证 | 始终可用 |
| NN mode | <15 ms | LP 定义的"最优"的近似 | 演示回放、实时交互 | LP fallback 自动接管 |

LP 模式每步构建一个 48 小时窗口的 LP（~5,000 变量，~4,000 约束），调用 HiGHS simplex 求解。依据决策 D41，每步**重建** Pyomo 模型（而非修改参数重解）——构建开销小于 0.1 秒，48 步总构建时间小于 5 秒，与求解时间相比可忽略。

NN 模式的三级推理链总延迟小于 15ms：TFT 预测约 8ms + ResMLP 推理约 2ms + Projection LP 约 5ms。这个延迟允许实时回放——将 48 小时的 MPC 运行过程压缩到几十秒内播放，用于演示和交互。

### 4.2 自动回退逻辑

```python
# control/mpc.py MPCController.step() 伪代码
def step(self, state, t):
    if self.mode == "nn":
        try:
            forecast = self.forecaster.predict(state)
            dispatch = self.policy.predict(forecast, state)
            dispatch = project_to_feasible(dispatch, state, config, model_input)
            # 验证: NN 预测室内温度与实际观测偏差
            if abs(T_in_predicted - T_in_actual) > 3.0:
                self.mode = "lp"  # 自动回退
                return self._step_lp(state, t)
            return dispatch
        except (ONNXRuntimeError, InfeasibleProjectionError):
            self.mode = "lp"  # ONNX 加载失败或 Projection LP 无解
            return self._step_lp(state, t)
    else:
        return self._step_lp(state, t)
```

自动回退的触发条件：(1) ONNX 模型文件缺失或加载失败；(2) Projection LP 无可行解（极端情况）；(3) NN 预测的室内温度连续偏离实测超过 3 摄氏度。触发后 MPCController 将 mode 切换为 `"lp"`，后续所有步骤使用 LP 模式。

### 4.3 为什么 LP 是"真理源"

一个自然的问题是：NN 从 LP 学到的只是"LP 认为的最优调度"——如果 LP 模型本身有误差怎么办？

答案在于：**我们没有比 LP 更精确的物理基准**。LP 的约束直接编码了热力学第一定律（热平衡）、质量守恒（储热 SOC 递推）、传热学基本关系（1R1C 建筑模型）。这些是守恒律——不是统计规律，不是经验公式。任何数据驱动模型也必须在这些守恒律的框架内运行。

因此"LP 是最优"的含义是"在当前物理建模精度下的最优"。NN 学习的是 LP 的计算结果——它在逼近 LP 的解，而不是在发现 LP 不知道的新规律。当 LP 模型本身被改进（例如管网水力模型从线性近似升级为非线性迭代），重新跑 LP 生成新训练数据，重新训练 NN 即可。

---

## 5. 训练数据生成

### 5.1 数据生成流程

NN 的训练数据全部由 LP 生成——不依赖任何外部标注数据。这是"LP 是真理源"原则的直接体现。

**TFT 负荷预测训练数据**（决策 D43）：

1. 对单个场景运行全采暖季 3624 小时操作 LP——获得逐时"完美调度"
2. 滑动窗口采样：每 1 小时取前 72 小时负荷 + 天气作为输入，后 48 小时负荷作为输出标签
3. 噪声增强：计量噪声（负荷 $\pm$ 2% 高斯噪声）+ 温度噪声（$\pm$ 1 摄氏度高斯噪声）
4. 最终训练集约 35,000 样本

**ResMLP 策略网络训练数据**（决策 D43）：

1. 运行 MPC LP 约 10,000 次，每次使用随机初始状态：SOC $\in$ [0%, 100%]，室内温度 $\in$ [18, 22] 摄氏度，在基准气象数据上施加随机扰动（$\pm$ 3 摄氏度高斯噪声）
2. 每次运行记录 (状态, 最优第一步动作) 对
3. 数据增强：随机噪声注入（与 TFT 相同）
4. 最终训练集约 35,000 增强样本

### 5.2 为什么单场景数据够用

ResMLP 学习的是"状态 $\to$ 动作"映射——这个映射的形式主要取决于系统物理约束（热平衡、储热动态、容量上限），而非场景的具体参数。在同一场景下通过随机初始状态生成的 10,000 样本已经覆盖了状态空间的核心区域（SOC 0--100%，T 18--22 摄氏度）——状态空间分布比场景多样性对策略网络泛化更重要。

多场景扩展（10 场景 $\times$ 各 1,000 次）的边际收益递减——不同场景的"状态 $\to$ 动作"映射仅在容量参数上有差异（例如某场景热泵容量 80 MW vs 60 MW），但映射的函数形式相同。如果时间允许（Sprint 6 后），可将多场景数据作为 fine-tuning 增强集。

---

## 6. 分位数感知调度

### 6.1 为什么需要分位数

温度预测本质是不确定的。48 小时后的室外温度预测可能有 $\pm$ 3 摄氏度的误差。如果 MPC 仅使用确定性预测（如中位数 P50），可能出现两种危险情况：

- **过度乐观**：预测偏暖 $\to$ 实际更冷 $\to$ 供热不足 $\to$ 室内温度跌破 18 摄氏度
- **过度保守**：预测偏冷 $\to$ 实际更暖 $\to$ 过度供热 $\to$ 能源浪费 + 用户不适

### 6.2 分位数策略

借鉴 Ni et al. (2024) 的方法，ThermaNexus 将三个分位数用于不同目的：

| 分位数 | 用途 | 原因 |
|--------|------|------|
| P90（悲观） | 舒适约束的鲁棒边界 | 保守——确保即使天气比预测中位数更冷，室内温度仍不低于 18 摄氏度 |
| P50（中位数） | 成本估计和报告 | 提供预期成本的现实估计 |
| P10（乐观） | 储热提前排空策略的参考 | 在预期天气转暖时，可提前释放储热而不增加舒适风险 |

在 LP 模式中，这一策略通过修改舒适约束 C7 实现：将原来的 $T_{\text{in}} \geq 18$ 替换为基于 P90 需求预测的等效约束——需求更大时热平衡要求更多出力，从而在 P90 场景下也能维持 18 摄氏度。

### 6.3 鲁棒性而不保守

分位数策略的关键优势是：它提供**对预测不确定性的鲁棒性**，但不陷入"永远按最坏情况运行"的过度保守。P90 仅用于舒适约束（安全底线），P50 用于调度优化（正常效率），P10 用于机会性策略（利用有利偏差）。三者的组合使用使得系统在保守和效率之间取得平衡——这比简单地使用安全系数乘子（如"需求 $\times$ 1.2"）更精细。

---

## 7. 滚动时域的具体示例

以下是一个 3 步缩比示例，展示 MPC 如何响应室外温度变化。假设系统有一个 60 MW 热泵（HP）和一个 30 MW 热电联产（CHP）机组，储热容量 200 MWh。

### 7.1 第 0 小时

| 项目 | 值 |
|------|-----|
| 室外温度预报（48h） | $-5 \to -3 \to +2$ 摄氏度 |
| TFT P50 负荷预测 | 85 / 80 / 65 MW |
| 当前 SOC | 50%（100 MWh） |
| 当前室内温度 | 20.0 摄氏度 |

MPC 求解 48 小时 LP 得到最优调度：
- 第 0 小时调度：HP 60 MW + CHP 25 MW = 总供热 85 MW
- 预测储热在这 48 小时内将经历充放循环
- **执行**：HP 60 MW，CHP 25 MW
- 执行后 SOC：48%（因储热在寒潮初段辅助供热）

### 7.2 第 1 小时

气象预报已更新（实际气温比 1 小时前预测的偏暖）：

| 项目 | 值 |
|------|-----|
| 室外温度预报（48h） | $-3 \to +1 \to +4$ 摄氏度 |
| TFT P50 负荷预测 | 80 / 68 / 58 MW |
| 当前 SOC | 48%（96 MWh） |
| 当前室内温度 | 20.1 摄氏度 |

MPC 重解 48 小时 LP：
- 第 1 小时调度：HP 60 MW + CHP 20 MW = 总供热 80 MW
- 注意 CHP 出力从上一步的 25 MW 降到 20 MW——因为天气转暖，需求下降
- **执行**：HP 60 MW，CHP 20 MW
- 执行后 SOC：46%

### 7.3 第 2 小时

天气进一步转暖：

| 项目 | 值 |
|------|-----|
| 室外温度预报（48h） | $+1 \to +5 \to +6$ 摄氏度 |
| TFT P50 负荷预测 | 68 / 55 / 50 MW |
| 当前 SOC | 46%（92 MWh） |
| 当前室内温度 | 20.0 摄氏度 |

MPC 重解 48 小时 LP：
- 第 2 小时调度：HP 60 MW + CHP 8 MW = 总供热 68 MW
- CHP 进一步降至 8 MW——热泵始终满负荷（COP 在 +1 摄氏度时约 2.8，经济性优于 CHP）
- **执行**：HP 60 MW，CHP 8 MW
- 执行后 SOC：44%

### 7.4 示例观察

三个关键观察：

**观察一**：虽然每次求解了 48 小时的完整调度计划，但只执行了第一个小时。第 1 小时执行的调度和第 0 小时"计划"的完全不同——因为气象预报更新了。这就是滚动时域的核心价值。

**观察二**：CHP 出力从 25 $\to$ 20 $\to$ 8 MW 递减——自动响应天气转暖。热泵始终满负荷 60 MW 运行，因为它的 COP（依赖室外温度）和边际成本始终低于 CHP。MPC 的约束"知道"CHP 的燃料成本高于热泵的等效电力成本。

**观察三**：SOC 从 50% 逐渐降到 44%——储热在寒潮期间辅助供热。48 小时窗口的优化"看到"未来天气将转暖，因此当前不必储备太多热量——可以在寒潮期间消耗储热，等天气转暖后再用多余的热泵容量充储热。这体现了 MPC 前视能力的价值。

---

## 8. MPC 与投资 LP / 运行 LP 的关系

ThermaNexus 的三级时间闭环构成一个**验证层次（verification hierarchy）**：

```
Investment LP (年度 — 容量规划)
    |T| = 144–576 h（k-medoids 典型日）
    决策: 各热源各 zone 的新增容量 [MW]
    ↓ 固定容量
Operation LP (采暖季 — 调度验证)
    |T| = 3624 h（全采暖季逐时）
    决策: 全季逐时调度计划
    验证: 投资 LP 决定的容量是否覆盖全季极端情况？
    ↓ 若 infeasible -> 输出 slack report -> 修正投资 LP
    ↓ 若 feasible -> 容量决策验证通过
MPC (48h 滚动 — 控制闭环)
    |T| = 48 h（前视窗口），1 h（控制步长）
    决策: 每小时的闭环控制指令
    验证: 不完美预测下室内温度是否保持 [18, 22] 摄氏度？
```

三级之间的逻辑关系是**近似-决策 $\to$ 验证-修正**（approximate-decide $\to$ verify-and-correct）：

- **投资 LP** 用典型日（聚类中心）近似全采暖季——这是"近似"步骤。它输出容量决策。
- **运行 LP** 用全采暖季 3624 小时连续时序验证——如果容量不足（例如连续寒潮导致储热触底），输出修正信号（slack report），投资 LP 增加容量后重新求解。这是第一次"验证-修正"。
- **MPC** 用 48 小时滚动窗口 + 不完美气象预测 + 分位数边界验证——如果闭环控制下室内温度无法维持舒适带，输出控制层修正信号（可能是调整 P90 边界的保守程度，或增加热泵容量余量）。这是第二次"验证-修正"。

每一级验证解决的问题不同：运行 LP 验证"容量够不够"（开环），MPC 验证"闭环控制下够不够"（闭环 + 预测不确定性）。

---

## 9. 为什么 NN 需要 LP Fallback

### 9.1 神经网络的本质局限

神经网络是一个复杂的参数化函数 $f_\theta: \mathbb{R}^d \to \mathbb{R}^k$。它在训练数据上学习输入-输出映射，但对训练分布之外的输入没有行为保证。具体风险包括：

- **分布外输入（out-of-distribution）**。如果测试时的气象模式在训练数据中从未出现（例如极端冷涡天气），NN 输出可能任意偏离最优。
- **约束违反**。NN 没有内置的约束满足机制——它只知道"训练数据中最优动作长什么样"，不知道"为什么那个动作是最优的"（KKT 条件、对偶变量等结构性信息）。
- **不可解释的失败**。当 NN 输出一个奇怪调度时，我们无法追问"为什么"——它只是一个函数映射。

### 9.2 LP 的构造性保证

LP 恰好弥补了这些局限：

- **全局最优保证**。Simplex 算法在有限步内收敛到全局最优解——这是数学定理，不是统计近似。
- **约束构造性满足**。LP 的每一个解都是严格可行的——约束在模型构建时写入，求解器保证其成立。
- **可解释性**。如果 LP 输出"CHP 0 MW"（不调度），我们可以检查对偶变量——约束的影子价格告诉我们为什么 CHP 没有经济性。这是 ND 无法提供的解释。

### 9.3 两层安全网

ThermaNexus 的 MPC 有两层安全网：

1. **Projection LP**（~100 变量，<5ms）：即使 NN 输出违反约束，投影 LP 将其拉到最近的可行点。这是第一层——轻量、快速、在每个 NN 推理步骤后自动执行。

2. **LP 模式回退**（~5,000 变量，<0.5s）：如果 NN 连续失败（预测偏差 > 3 摄氏度），MPCController 自动切换到 LP 模式。这是第二层——全面、完全正确、在任何情况下可用。

这种"NN 加速 + LP 校验 + LP 回退"的三重架构在控制领域文献中少见——它同时获得了 NN 的推理速度和 LP 的正确性保证。

### 9.4 第三层验证——thermasim 异构仿真闭环

LP 模式的正确性保证有一个隐含前提：MPC 内部使用的物理模型（1R1C 建筑、分段线性化管网）与实际系统行为一致。但在真实世界中，建筑热动态比 1R1C 复杂（墙体分层、热桥效应），管网水力学是非线性的（Darcy-Weisbach 压降 $\propto v^2$，Colebrook 隐式摩擦因子）。如果 MPC 始终在简化模型上求解并自评为"最优"，它可能会系统性地低估某些风险——模型误差与优化误差混在一起，无法分离。

ThermaNexus 的解决方案是**异构仿真闭环验证**——将 MPC 控制器接入一个与其内部模型**不同**的仿真环境：

```
thermanexus MPC (1R1C 内模型) → POST /simulate/step (ControlCommand)
thermasim (2R1C + 非线性水力) → 推进一个时间步
thermasim → 返回 Observation (含传感器噪声)
thermanexus MPC ← 基于 Observation 重新估计状态、重新规划
```

这个闭环的关键在于 **thermasim 的物理模型有意与 thermanexus 不同**（thermasim/CLAUDE.md 明确将此称为"异构建模原则"）：

| 物理环节 | thermanexus (MPC 内模型) | thermasim (仿真外模型) |
|---------|--------------------------|------------------------|
| 建筑热动态 | 1R1C, 单热容, 前向 Euler | 2R1C, 双热容 (室内+墙体), 矩阵指数离散化 |
| 管网热损 | SegmentedPipe 分段线性 | 非线性指数衰减 |
| 管网水力学 | 热力-水力解耦 (先解热力 LP, 后校核水力) | 全耦合 Newton-Raphson (Global Gradient Algorithm) |
| 热泵 COP | SOS2 分段线性 (3×3 网格) | Carnot 基准 COP × 㶲效率系数 (连续非线性) |
| 传感器 | 无噪声 (理想状态反馈) | 高斯噪声 (温度 ±0.5°C, 流量 ±2%) |

两套模型参数独立标定、互不依赖。若 MPC 在 1R1C 模型上计算出调度方案，该方案注入 2R1C + 非线性水力的仿真环境后，室内温度仍然维持在 [18, 22]°C，则证明控制策略对模型误差具有鲁棒性。反之，若仿真中室内温度持续越限，说明 MPC 过度依赖简化模型的精度——需要增加保守余量（如将舒适约束从 18°C 收紧至 19°C）。

这是 ThermaNexus 三级时间闭环中**第三级的完整语义**（§8）：投资 LP 验证"容量够不够"（开环），运行 LP 验证"全季调度是否可行"（开环），MPC 验证"闭环控制 + 预测不确定性 + **模型误差**下是否仍然鲁棒"（闭环 + 异构仿真）。

thermasim 的详细物理模型（2R1C 状态空间、Newton-Raphson 水力求解器、Gauss-Seidel 不动点耦合）见 P13 教程。

---

## 10. 在项目代码中的位置

下表列出了 MPC 系统在代码库中的对应位置：

| 组件 | 文件路径 | 说明 |
|------|---------|------|
| MPCController | `thermanexus/control/mpc.py` | 滚动时域控制器，双模式（LP/NN），状态估计，闭环仿真 |
| LoadForecasterTFT | `thermanexus/control/forecast.py` | TFT 架构定义 + `train_tft()` 训练函数 |
| MPCPolicy（ResMLP） | `thermanexus/control/train.py` | ResMLP 架构定义 + `train_mpc_policy()` 训练函数 |
| Projection LP | `thermanexus/control/projection.py` | `project_to_feasible()` 独立函数 |
| ONNX 模型文件 | `models/load_forecast.onnx`（~12.5MB） | TFT 推理模型（fp16） |
| ONNX 模型文件 | `models/mpc_policy.onnx`（~2.6MB） | ResMLP 推理模型（fp16） |
| MPC API 端点 | `orchestration/api/routes/mpc.py` | `POST /mpc/run` |
| MPC 前端组件 | `frontend/components/mpc/MPCDashboard.tsx` | MPC 三面板：调度 / 室内温度 / SOC |
| MPC 回放组件 | `frontend/components/mpc/MPCSlider.tsx` | 时间滑块 + 播放控件 |
| 约束工厂（C2-C7） | `thermanexus/optimization/constraints/` | MPC LP 复用的约束集 |
| 数据注入接口 | `thermanexus/optimization/model_input.py` | `ModelInput` dataclass——MPC 传入 48h 子切片 |
| MPC 推导（算法） | `docs/derivations/algorithm/09-mpc-recursive-feasibility.md` | MPC 递归可行性推导 |
| Projection LP 推导 | `docs/derivations/algorithm/17-projection-lp-feasibility.md` | 投影 LP 存在性与唯一性 |
| 相关决策记录 | `DECISIONS.md` D26, D41, D42, D43 | MPC 相关的关键设计决策 |
| 架构文档 | `docs/design/architecture-overall.md` 第 4.7, 7.5, 8.2, 9.1, 9.3 节 | 完整架构描述 |

### 10.1 延伸阅读——相关推导

- [`MPC 递归可行性`](../derivations/algorithm/09-mpc-recursive-feasibility.md) —— MPC 递归可行性：48h 滚动时域中 feasibility 的数学归纳证明
- [`Projection LP 可行性保证`](../derivations/algorithm/17-projection-lp-feasibility.md) —— Projection LP 可行性保证：NN 输出到可行域的最小二范数投影
- [`TFT 负荷预测`](../derivations/algorithm/25-tft-load-forecasting.md) —— TFT 负荷预测：时序融合 Transformer 的架构选择、pinball loss 与分位数输出
- [`ResMLP 策略网络`](../derivations/algorithm/26-resmlp-mpc-policy.md) —— ResMLP 策略网络：残差 MLP 学习 LP 最优调度策略的训练方法与泛化分析
- [`分位数感知 MPC`](../derivations/algorithm/27-quantile-aware-mpc.md) —— 分位数感知 MPC：P90 用于舒适约束、P50 用于成本报告的决策理论依据 (Ni et al. 2024)
- [`热启动学习上界`](../derivations/algorithm/05-warmstart-learning-bound.md) —— 热启动学习：MLP 预测 active constraint set → HiGHS setBasis() 的理论加速上界

---

## 11. 习题

**习题 1（2 步 MPC 计算）**。考虑一个简化的供热系统，仅有一台 50 MW 热泵。建筑 1R1C 模型参数：$C = 100$ kWh/K，$R = 0.02$ K/kW。2 步 MPC 窗口（$N=2$，$\Delta t = 1$ h）。

已知 $t=0$ 时 $T_{\text{in}}(0) = 20^\circ\text{C}$，$T_{\text{out}}$ 未来 2 小时预报为 $[-5, -3]^\circ\text{C}$。热需求（除供热外）包括太阳 + 内部得热共 200 kW。热泵 COP 在当前 $T_{\text{out}}$ 下取 3.0，电价 0.7 CNY/kWh。

(a) 写出 2 步 MPC 的完整 LP 模型（目标函数 + 约束）。
(b) 手动求解或用直觉推理最优调度。
(c) 为什么只执行第一步，而不执行第二步？如果第一小时实际气温为 $-7^\circ\text{C}$（预报偏低），第二步应如何修正？

**习题 2（PID vs MPC 对比）**。一个供热系统由一台 60 MW 热泵和一台 30 MW CHP 组成。某寒潮日上午 8 时的热需求为 90 MW，但室外温度预报显示 4 小时后（正午）将升温 8 摄氏度，需求降至 55 MW。热泵边际成本 0.4 CNY/kWh，CHP 边际成本 0.52 CNY/kWh。

(a) 如果使用 PID 控制（仅根据当前室内温度偏差调节总出力），PID 会如何分配 HP 和 CHP 的出力？PID 能看到 4 小时后的需求骤降吗？
(b) 如果使用 MPC（48 小时窗口），MPC 将如何分配？请解释 MPC 可能选择"HP 满负荷 + 储热辅助，CHP 不启动"的原因。
(c) 在什么情况下 PID 会给出物理上不可执行的指令？举例说明。

**习题 3（SOC 轨迹分析）**。回顾第 7 节的 3 步示例。SOC 从 50% 持续降至 44%。为什么 MPC 不选择在第 1 小时用 CHP 余量给储热充电以维持 SOC？

提示：考虑 48 小时窗口中未来气温趋势（升温）和热泵 COP 与气温的关系。

---

## 参考文献

- Borrelli, F., Bemporad, A., & Morari, M. (2017). *Predictive Control for Linear and Hybrid Systems*. Cambridge University Press.
- Lim, B., Arik, S. O., Loeff, N., & Pfister, T. (2021). Temporal Fusion Transformers for interpretable multi-horizon time series forecasting. *International Journal of Forecasting*, 37(4), 1748--1764.
- Ni, L., Liu, Z., & Hu, S. (2024). Quantile-based robust MPC for district heating under weather uncertainty. *Applied Energy*, 353, 122119.
- Rawlings, J. B., Mayne, D. Q., & Diehl, M. M. (2017). *Model Predictive Control: Theory, Computation, and Design* (2nd ed.). Nob Hill Publishing.
- Verrilli, F., Srinivasan, S., Gambino, G., Canelli, M., Himanka, M., Del Vecchio, C., Sasso, M., & Glielmo, L. (2017). Model predictive control-based optimal operations of district heating system with thermal energy storage and flexible loads. *IEEE Transactions on Automation Science and Engineering*, 14(2), 547--557.
- 本项目：`docs/design/architecture-overall.md` 第 4.7, 7.5, 8.2, 9.1, 9.3 节。
- 本项目：`DECISIONS.md` D26（MPC 鲁棒性降级为设计原则）, D41（MPC LP 每步重建）, D42（Projection LP 独立模块）, D43（TFT + ResMLP 训练数据策略）。
- 本项目：`thermanexus/control/CLAUDE.md`——control/ 模块的完整开发上下文。
