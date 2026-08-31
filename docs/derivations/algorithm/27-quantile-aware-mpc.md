# 27 -- 分位数感知 MPC 策略推导

> 与推导体系的关系：25 给出 TFT 负荷预测的 P10/P50/P90 三分位数输出，09 证明 MPC 递归可行性。本推导在二者基础上，形式化 MPC 控制器对不同决策域选择不同分位数负荷预报的策略，并量化保守度-成本权衡。

## 1. 问题陈述

传统 MPC 使用单一点预报（通常为均值或中位数）作为负荷边界条件。在城域供热场景中，单点预报存在三个结构性错配。

**舒适约束的非对称性**。供热场景下，供温不足（$T_{\text{indoor}} < 18^\circ\text{C}$）的后果远严重于过热（$T_{\text{indoor}} > 22^\circ\text{C}$）。前者涉及健康风险和供热服务质量违规，后者仅导致一定的能源浪费。若使用对称预报（P50），低报和高报概率各约 50%——逐时舒适约束的违反概率约 50%。这是不可接受的。

**成本报告的对称性**。成本是直接由实际供热量乘以电价决定的——高估需求导致多调度（成本略高），低估需求导致少调度（成本略低），两者在对称误差分布下期望抵消。P50 中位数估计在此场景中是无偏的。

**储热充电的机会主义特性**。储热充电的经济价值取决于两个条件同时成立：当前存在富余热源容量（低价热源未满发），且数小时后的放电窗口存在需求缺口。若对未来需求的估计过于保守（高估），控制器会预留过多容量用于直供，错失低成本充电窗口。乐观估计（P10）引导控制器在"大概率出现盈余"时提前充电，减少弃电。

分位数感知 MPC 的核心思想：对不同决策域，使用不同分位数的负荷预报——舒适约束用保守分位数（P90），成本报告用中心分位数（P50），储热决策用乐观分位数（P10）。

---

## 2. 系统形式化

### 2.1 MPC 决策域分解

MPC 的决策变量 $u(k) = (u_{\text{comfort}}, u_{\text{cost}}, u_{\text{storage}})$ 可按功能分解为三类。

**舒适决策** $u_{\text{comfort}}$：各热源对每个 zone 的直供热量 $Q_{\text{supply}}[z, t]$，直接影响室内温度轨迹。对应的约束为：

$$T_{\min} \leq T_z(t) \leq T_{\max}, \quad \forall z, \forall t \in [k, k+N-1]$$

其中 $T_z(t)$ 由 1R1C 热动态方程给出（推导 A1 式 6），$Q_{\text{supply}}[z, t]$ 为其驱动项之一。

**成本决策** $u_{\text{cost}}$：各热源的实际出力 $P_i(t)$ 和购电量 $E_{\text{grid}}(t)$。成本目标函数为：

$$J_{\text{cost}} = \sum_{t=k}^{k+N-1} \sum_{i \in \mathcal{I}} \Big(p_i \cdot P_i(t) + c_{\text{CO}_2} \cdot e_i \cdot P_i(t)\Big) \Delta t$$

其中 $p_i$ 为热源 $i$ 的单位热量运行成本（含燃料和维护），$c_{\text{CO}_2}$ 为碳价，$e_i$ 为排放因子。此目标以 P50 负荷为基准计算即得无偏期望成本。

**储热决策** $u_{\text{storage}}$：各储热装置的充放功率 $c_s(t), d_s(t)$。SOC 递推为（推导 09 式 1）：

$$x_s(t+1) = x_s(t) \cdot (1 - \sigma_s) + \eta_{c,s} \cdot c_s(t) - \frac{1}{\eta_{d,s}} \cdot d_s(t)$$

充电决策 $c_s(t) > 0$ 在当前时刻消耗热源容量，为未来时刻创造可用热量。其经济价值取决于当前盈余的真实性——若充电所用的"剩余容量"实为对需求的低估所致，则在放电时刻前即可能被迫转为直供，充电-放电循环的往返效率损失（$\eta_{c,s} \cdot \eta_{d,s} \approx 0.85$--$0.90$）成为净损失。

### 2.2 负荷预报的分位数定义

TFT 预报器（推导 25）在时刻 $k$ 输出未来 $N=48$ h 的三个分位数序列：

$$\hat{Q}_{\tau}[k, t] = \hat{F}_{t|k}^{-1}(\tau), \quad \tau \in \{0.1, 0.5, 0.9\}, \quad t = k, \ldots, k+N-1$$

其中 $\hat{F}_{t|k}$ 为条件分布 $Q(t) \mid \mathcal{F}_k$ 的估计 CDF，$\mathcal{F}_k$ 为 $k$ 时刻的信息集（过去 72 h 实测需求 + 气象观测 + 日历特征）。分位数 $\tau$ 的工程语义为：

$$\Pr\big(Q(t) \leq \hat{Q}_{\tau}[k, t] \mid \mathcal{F}_k\big) = \tau$$

---

## 3. 分位数指派

### 3.1 指派表

| 决策域 | 使用分位数 | 数学表述 | 理由 |
|:---|:---:|:---|:---|
| 舒适下界（$T \geq T_{\min}$） | P90 | $\hat{Q}_{0.9}[k, t]$ | 保守：90% 概率下实际需求 $\leq$ 预报值，供热充足 |
| 舒适上界（$T \leq T_{\max}$） | P10 | $\hat{Q}_{0.1}[k, t]$ | 保守：仅有 10% 概率实际需求更低，避免按过高需求供热导致过热 |
| 成本报告 | P50 | $\hat{Q}_{0.5}[k, t]$ | 无偏：对称误差下 $\mathbb{E}[J_{\text{cost}}(\hat{Q}_{0.5})] = \mathbb{E}[J_{\text{cost}}(Q)]$ |
| 储热充电 | P10 | $\hat{Q}_{0.1}[k, t]$ | 乐观：仅在 90% 概率下确有余量时才充电，避免错误充电 |
| 储热放电 | P90 | $\hat{Q}_{0.9}[k, t]$ | 保守：仅在需求大概率确实高时才放电，避免 SOC 过早耗尽 |

### 3.2 舒适约束非对称性的形式化

定义供热不足的损失函数 $\mathcal{L}(T)$。合理的形式是分段线性非对称函数：

$$\mathcal{L}(T) = \begin{cases}
c_{\text{penalty}} \cdot (T_{\min} - T), & T < T_{\min} \quad (\text{供热不足}) \\
0, & T_{\min} \leq T \leq T_{\max} \quad (\text{舒适区}) \\
c_{\text{waste}} \cdot (T - T_{\max}), & T > T_{\max} \quad (\text{过热})
\end{cases}$$

其中 $c_{\text{penalty}} \gg c_{\text{waste}}$（供热不足的单位惩罚远大于过热的单位浪费）。在城域供热服务标准中，$c_{\text{penalty}}$ 对应供热不达标的罚款和声誉成本，$c_{\text{waste}}$ 对应过量供热的能源浪费成本。典型比值 $c_{\text{penalty}} / c_{\text{waste}} \in [5, 20]$。

在此非对称损失下，最优预报天然偏向保守——预报应系统性地高估需求，以降低低报（供热不足）的发生概率。这正是分位数 $\tau$ 需要 $> 0.5$ 的原因。

**最优分位数定理**（Koenker 2005, §2.2）：对于非对称线性损失函数，最优点预报为对应比例的分位数：

$$\hat{y}^* = F^{-1}\left(\frac{c_{\text{over}}}{c_{\text{over}} + c_{\text{under}}}\right)$$

其中 $c_{\text{over}}$ 为高报的边际成本（过热浪费），$c_{\text{under}}$ 为低报的边际成本（供热不足惩罚）。代入 $\tau = c_{\text{under}} / (c_{\text{over}} + c_{\text{under}})$：

- 若 $c_{\text{under}} / c_{\text{over}} = 9$，则 $\tau = 9/(9+1) = 0.90$——对应 P90。
- 若 $c_{\text{under}} / c_{\text{over}} = 1$，则 $\tau = 0.5$——对称损失，P50 最优。这恰是成本报告的场景。

---

## 4. 概率舒适保证

### 4.1 逐时保证

使用 P90 作为供热下界约束的负荷边界。对于单个时间步 $t$，在以下假设下：

1. TFT 分位数校准正确——$\Pr(Q(t) \leq \hat{Q}_{0.9}[k, t]) = 0.90$
2. 1R1C 建筑模型精确（无模型误差）
3. 控制器正确求解 LP 并精确执行

舒适约束满足的概率为：

$$\Pr\big(T_z(t) \geq T_{\min}\big) \geq 0.90$$

此不等式之所以是"$\geq$"而非"$=$"，是因为 LP 调度中通常存在额外的安全裕度——热源容量的过配系数（规划裕度 10--15%）和储热缓冲使实际供热能力超过 P90 需求。因此，即使在预报准确的条件下，实际满足概率仍略高于标称分位数。

### 4.2 多步联合保证

在 $N = 48$ h 的控制时域内，所有时间步同时满足舒适约束的联合概率为：

$$\Pr\Big(\bigcap_{t=k}^{k+N-1} \{T_z(t) \geq T_{\min}\}\Big)$$

若各时间步的预报误差独立，此概率为上界：

$$\Pr(\text{全部满足}) \leq \prod_{t=k}^{k+N-1} \Pr(T_z(t) \geq T_{\min}) \approx 0.9^{48} \approx 0.006$$

即每 1000 个控制周期仅有约 6 个全部满足。但这严重低估了实际联合概率，原因在于预报误差具有强时间相关性。

**误差的时间相关性**。TFT 预报误差的主要来源是天气预报误差（推导 25 §4.3 的方差分解）：

$$\text{Var}\big(\hat{Q}_{\tau}[k, t] - Q(t)\big) \approx \text{Var}\big(T_{\text{out}}(t) \mid \mathcal{F}_k\big) \cdot \left(\frac{\partial Q}{\partial T_{\text{out}}}\right)^2 + \sigma_{\text{int}}^2 + \sigma_{\text{initial}}^2 \cdot e^{-2(t-k)/\tau}$$

其中第一项（天气预报误差）主导整个 48 h 时域。关键观察：一个冷锋过境事件对温度预报的系统性偏差影响着连续 12--24 h 的所有时刻。若 $t=12$ h 处的 P90 预报低估了实际需求（违反事件发生），则 $t=13$ h 处的 P90 预报也几乎必然低估，因为偏差来源（同一个天气系统被 NWP 低估）是共享的。

因此，误差的相关系数 $\rho_{ij} = \text{Corr}(e_i, e_j)$ 在邻近时间步上接近 1，随 $|i-j|$ 增大逐渐衰减。Ni et al. (2024) 对丹麦城域供热系统的模拟结果表明，48 h 内的联合舒适满足概率约为 0.85--0.90（基于 200 个供暖季模拟的 Monte Carlo 估计），而非独立性假设下的 0.006。

### 4.3 可调保守度

为达到更高的联合保证水平（如 95%），可将舒适约束的分位数从 P90 提高到 P95 或 P97.5。具体地，设目标联合满足概率为 $\alpha$，则所需的分位数 $\tau$ 近似满足：

$$\tau \approx 1 - \frac{1 - \alpha}{N_{\text{eff}}}$$

其中 $N_{\text{eff}}$ 为有效独立时间步数——将 48 h 时域按误差相关性聚类为若干独立"天气事件"。对于 $\rho_{ij}$ 的典型衰减模式（半衰期约 12--18 h，对应天气系统的空间尺度 $\sim$500 km 除以平移速度 $\sim$30--40 km/h），$N_{\text{eff}} \approx 3$--$5$。取 $N_{\text{eff}} = 4$：

- 目标 $\alpha = 0.90$：$\tau \approx 1 - 0.10/4 = 0.975$ → P97.5
- 目标 $\alpha = 0.95$：$\tau \approx 1 - 0.05/4 = 0.9875$ → P98.75

注意此处的 $N_{\text{eff}}$ 估计依赖于具体的天气气候背景和建筑集群特征。实际部署时，$\tau$ 应作为可调参数，基于运行数据的覆盖率回测（$\Pr(T_z \geq T_{\min})$ 的滚动 30 天窗口估计）动态标定。

---

## 5. 分位数间隙分析

### 5.1 分位数间隙的定义

定义逐时分位数间隙（quantile spread）：

$$\Delta Q_{\tau}[t] = \hat{Q}_{0.9}[k, t] - \hat{Q}_{0.1}[k, t]$$

此量度量 TFT 预报在时刻 $t$ 的不确定性。$\Delta Q_{\tau}[t]$ 的物理含义：以 80% 置信度（P10 到 P90 的区间覆盖率），真实需求的可能范围宽度。它是 MPC 保守度的核心输入——不确定性越大，控制器应越保守。

### 5.2 分位数间隙的模式

$\Delta Q_{\tau}[t]$ 在 48 h 预报时域上通常呈现三种模式。

**时域增长模式**。预报不确定性随时域延伸单调递增：

$$\Delta Q_{\tau}[t] \propto (t - k)^{\gamma}, \quad \gamma \approx 0.3\text{--}0.5$$

增长速率 $\gamma$ 由天气预报不确定性的扩散率和建筑热惯性共同决定。典型值：$t-k=6$ h 时 $\Delta Q_{\tau} \approx 3\%$--$5\%$ 的基线需求，$t-k=48$ h 时 $\Delta Q_{\tau} \approx 10\%$--$18\%$。

**天气流型依赖**。稳定反气旋控制期（高压脊，天气变化缓）：$\Delta Q_{\tau}[t]$ 整体偏低，且随时域增长缓慢（$\gamma \approx 0.2$--$0.3$）。锋面过境期（冷锋/暖锋，天气突变）：$\Delta Q_{\tau}[t]$ 整体偏高，锋面到达时刻附近出现 $\Delta Q_{\tau}[t]$ 的局部峰值。

**季节依赖**。严冬（12 月--1 月，绝对需求高）：$\Delta Q_{\tau}[t]$ 的绝对值较大（因基线需求高），但相对值（$\Delta Q_{\tau} / \hat{Q}_{0.5}$）与初冬/春末相近（约 8%--15%）。这说明不确定性的相对幅度在供暖季各月大致恒定。

### 5.3 分位数间隙的工程应用

$\Delta Q_{\tau}[t]$ 可用于动态调整 MPC 的保守度。当 $\Delta Q_{\tau}[t]$ 较大时，说明预报高度不确定——MPC 应：
- 增加储热 SOC 安全裕度（从 5% 提高到 10%--15%）
- 在舒适约束中采用更高的分位数（$\tau$ 从 0.9 动态调整至 0.95）
- 降低对未来低价电的依赖（不确定性大时，预调度策略应偏向稳健）

当 $\Delta Q_{\tau}[t]$ 较小时，MPC 可更激进地利用电价波动（低谷电储热，高峰电放热），因为需求预测的置信度高。

---

## 6. 调度差异量化

### 6.1 P50 基准与分位数感知的对比

定义两种调度策略产生的逐时供热量。

**P50 基准调度** $Q_{\text{P50}}[t]$：MPC 在所有约束中使用单一 P50 预报。舒适约束 $T_z(t) \geq T_{\min}$ 使用的负荷边界为 $\hat{Q}_{0.5}[k, t]$。

**分位数感知调度** $Q_{\text{QA}}[t]$：舒适约束使用 P90 预报 $\hat{Q}_{0.9}[k, t]$，成本报告使用 P50 预报，储热充电使用 P10 预报 $\hat{Q}_{0.1}[k, t]$。

两者的差异：

$$\Delta Q_{\text{conservatism}}[t] = Q_{\text{QA}}[t] - Q_{\text{P50}}[t]$$

在供暖场景中（供热主导），$\Delta Q_{\text{conservatism}}[t] \geq 0$——分位数感知调度系统性地输出更高的供热量，以建立舒适安全裕度。此差异的大小为：

$$\mathbb{E}[\Delta Q_{\text{conservatism}}[t]] \approx \hat{Q}_{0.9}[k, t] - \hat{Q}_{0.5}[k, t]$$

即 P90 与 P50 之间的间隙。对于校准良好的 TFT，此间隙反映需求分布的上尾厚度。在正态需求分布假设下（仅为量级参考——实际建筑热需求分布有轻微正偏度 $\sim$0.1--0.2）：

$$\hat{Q}_{0.9} - \hat{Q}_{0.5} \approx 1.28 \cdot \sigma_Q$$

其中 $\sigma_Q$ 为预报误差的标准差。若 $\sigma_Q / \bar{Q} \approx 5\%$（推导 25 §7.1 的 P50 MAPE $\approx 4\%$，经分位数映射 $\sigma_Q \approx \text{MAPE} / 0.8 \approx 5\%$），则 $\Delta Q_{\text{conservatism}} \approx 6.4\%$ 的基线需求。

### 6.2 保守度的成本代价

分位数感知调度相对于 P50 基准的成本增量：

$$\Delta J = \sum_{t=k}^{k+N-1} p_e(t) \cdot \frac{\Delta Q_{\text{conservatism}}[t]}{\text{COP}(t)} \cdot \Delta t$$

其中 $p_e(t)$ 为逐时电价，$\text{COP}(t)$ 为热泵制热系数。代入典型峰谷电价：

- 峰值电价（08:00--11:00, 18:00--21:00）：$p_e \approx 1.0$ 元/kWh
- 谷值电价（23:00--07:00）：$p_e \approx 0.3$ 元/kWh
- 平时段：$p_e \approx 0.6$ 元/kWh

采暖季平均 COP $\approx 3.0$（空气源热泵，$T_{\text{out}} \approx 0^\circ\text{C}$）。对于 $\Delta Q_{\text{conservatism}} \approx 6.4\%$ 的加热增量：

$$\frac{\Delta J}{J_{\text{P50}}} \approx \frac{\mathbb{E}[p_e \cdot \Delta Q_{\text{conservatism}}]}{\mathbb{E}[p_e \cdot \hat{Q}_{0.5}]} \approx 6.4\% \quad (\text{因 } p_e \text{ 与 } t \text{ 的协方差在 48h 尺度不显著})$$

但此估计忽略了两个重要效应。

**储热缓冲效应**。分位数感知调度通过储热在谷电时段预存热量，在峰电和平电时段释放，将加热增量 $\Delta Q_{\text{conservatism}}$ 的时间分布向低价时段偏移。这降低了有效购电均价。在典型 TOU 价差（峰谷比 $\sim$3:1）和 6 h 储热容量配置下，有效成本增量约为：

$$\frac{\Delta J_{\text{eff}}}{J_{\text{P50}}} \approx 2\%\text{--}5\%$$

储热容量越大（$C_{\max} / \bar{Q}_{\text{daily}} \geq 0.3$），此缓冲效应越显著。

**调度优化效应**。分位数感知调度不仅是 P50 调度的"加常数偏移"——P10 用于充电决策使控制器更早、更积极地在低价时段充电，P90 用于放电决策使控制器保留 SOC 至高价时段释放。这两种不对称使用使得调度的时间分布相对于 P50 基准发生结构性变化：谷电时段充热更多，峰电时段直供更少。此优化效应部分抵消甚至完全补偿保守度的成本增量。Ni et al. (2024) 对丹麦系统的数值实验报告：分位数感知 MPC 的总运行成本仅比 P50 基准高 1.5%--3.0%，且此差异的统计显著性为边际水平（$p \approx 0.08$——单供暖季的样本量有限）。

### 6.3 成本-舒适权衡曲线

分位数感知 MPC 引入了一个显式的可调参数——舒适约束的分位数 $\tau_c$。通过扫描 $\tau_c \in [0.5, 0.99]$，可描绘成本-舒适权衡曲线：

| $\tau_c$ | 舒适违反率（逐时） | 成本增量 vs P50 |
|:---:|:---:|:---:|
| 0.50（P50 基准） | $\sim$50% | 0%（基准） |
| 0.75 | $\sim$25% | $\sim$1.0--1.5% |
| 0.90（默认） | $\sim$10% | $\sim$2.0--3.0% |
| 0.95 | $\sim$5% | $\sim$3.5--5.0% |
| 0.99 | $\sim$1% | $\sim$6.0--8.0% |

此权衡曲线由以下因素决定：
- $\tau_c$ 增加 → 供热裕度增大 → 舒适违反率单调下降（近似为 $1-\tau_c$）
- $\tau_c$ 增加 → 超额供热量 $\propto \Phi^{-1}(\tau_c)$ 增大 → 成本非线性增长（上尾越厚，成本增长越快）
- 储热缓冲饱和：当 $\tau_c$ 过高（$> 0.95$），超额供热已超出储热-放热的调节能力，剩余增量必须由峰电时段直供满足 → 边际成本剧增

$\tau_c = 0.90$ 作为默认值，处于成本增长仍近似线性、舒适改善仍显著的"甜区"。

---

## 7. LP 接口

### 7.1 函数签名

MPC 的 LP 求解器在装配约束矩阵时，需根据决策域选择对应的分位数需求。接口定义为：

```python
def compute_mpc_dispatch_with_quantiles(
    forecast: TFTForecast,
    mpc_state: MPCState,
    comfort_quantile: float = 0.90,
    storage_charge_quantile: float = 0.10,
    storage_discharge_quantile: float = 0.90,
    soc_safety_margin: float = 0.05,
) -> MPCDispatch:
    """Compute MPC dispatch using quantile-aware demand forecasts.

    Parameters
    ----------
    forecast : TFTForecast
        TFT prediction containing P10, P50, P90 arrays
        (shape: (|Z|, 48) each).
    mpc_state : MPCState
        Current state: SOC vector, indoor temperatures, weather forecast.
    comfort_quantile : float
        Quantile for comfort constraint demand (default 0.90 → P90).
    storage_charge_quantile : float
        Quantile for storage charging decisions (default 0.10 → P10).
    storage_discharge_quantile : float
        Quantile for storage discharging decisions (default 0.90 → P90).
    soc_safety_margin : float
        Fractional SOC margin (default 0.05 → 5%).

    Returns
    -------
    MPCDispatch
        Optimal control sequence u*(k), ..., u*(k+N-1).
        Attributes: supply_heat, storage_charge, storage_discharge,
        source_output, expected_cost, comfort_margin.
    """
```

### 7.2 分位数选择逻辑

在装配 LP 约束矩阵时，对三类约束分别代入不同的 $\hat{Q}_{\tau}$：

**舒适约束**（需保证供热充足）：

$$Q_{\text{supply}}[z, t] \geq \hat{Q}_{\tau_c}[k, t] - Q_{\text{storage\_discharge}}[z, t]$$

其中 $\tau_c = \text{comfort\_quantile}$，右端项使用 P90 预报（保守）减去储热放热（已被确认是安全释放的热量）。

**储热充电容量约束**（充电时使用的热源余量）：

$$c_s(t) \leq \min_i\Big(P_{i,\max} - P_i^{\text{comfort}}(t)\Big)$$

其中 $P_i^{\text{comfort}}(t)$ 是基于 $\hat{Q}_{\tau_{\text{charge}}}[k, t]$（P10，乐观）计算的基础供热需求。使用 P10 意味着基础需求估计偏低，留出更多容量给储热充电。

**储热放电决策约束**（放电仅在高需求时触发）：

$$d_s(t) \leq \max\big(0, \hat{Q}_{\tau_{\text{discharge}}}[k, t] - P_{\text{base},\max}\big)$$

其中 $\tau_{\text{discharge}} = 0.90$，$P_{\text{base},\max}$ 为基础热源的最大出力。使用 P90 意味着仅当需求大概率确实超过基础热源容量时才放电——避免在需求温和时过早消耗 SOC。

**成本报告**独立于约束求解——在 LP 运行完成后，以 P50 需求为基准计算调度方案的期望成本：

$$\hat{J} = \sum_{t=k}^{k+N-1} \sum_i c_i \cdot P_i^*(t) \cdot \Delta t$$

其中 $P_i^*(t)$ 为 LP 最优解的实际出力（由 P90 驱动的调度），$c_i$ 为单位热量的运行成本。此处使用的不是 $\hat{Q}_{0.5}$ 而是 $P_i^*(t)$——即"在保守约束下实际发生的成本"——这给出的是"保守调度方案的成本"，而非"中心估计方案的成本"。若需报告"若采用 P50 调度的期望成本"，则需并行求解一个辅助 LP（以 P50 为所有约束的负荷边界），取其目标函数值。

### 7.3 动态分位数调整

当 $\Delta Q_{\tau}[t]$（分位数间隙）超过阈值时，可触发动态调整：

```python
if np.mean(delta_Q_tau) > 0.15 * np.mean(forecast.q50):
    # High forecast uncertainty → increase conservatism
    comfort_quantile = min(0.99, comfort_quantile + 0.05)
    soc_safety_margin = max(0.05, soc_safety_margin * 1.5)
elif np.mean(delta_Q_tau) < 0.05 * np.mean(forecast.q50):
    # Low forecast uncertainty → reduce conservatism
    comfort_quantile = max(0.80, comfort_quantile - 0.05)
    soc_safety_margin = max(0.03, soc_safety_margin * 0.8)
```

此动态机制使 MPC 在平稳天气时节约成本（缩小裕度），在恶劣天气时增加鲁棒性（扩大裕度），形成闭合的保守度反馈环。

---

## 8. 与现有推导的衔接

| 本推导概念 | 依赖的先前推导 | 关系 |
|:---|:---|:---|
| 1R1C 室内温度递推 | A1（1R1C 瞬态热模型） | 舒适约束的物理基础 |
| 建筑时间常数 $\tau$ | A2（六类原型参数化） | $\tau$ 决定误差时间相关性衰减 |
| TFT 三分位数输出 | 25（TFT 负荷预测架构） | 本推导的分位数输入源 |
| Pinball 损失与分位数校准 | 25 §5 | 分位数校准正确的理论基础 |
| MPC 递归可行性 | 09（MPC 递归可行性） | 本推导在 09 的可行性框架内添加分位数决策 |
| 储热 SOC 递推 | 09 §1.1（状态空间） | 充电/放电决策的物理约束 |
| 热源容量约束 | 03（两阶段分解，投资 LP） | $P_{i,\max}$ 来自投资阶段决策 |
| 建筑聚合的方差衰减 | 08（建筑聚合线性性） | $\sigma_Q$ 的聚合标度 |

---

## 9. 结论

1. 分位数感知 MPC 按决策域匹配不同分位数：P90 用于舒适约束（保守端），P50 用于成本报告（无偏端），P10 用于储热充电（乐观端）。此策略在数学上等价于在非对称损失函数下选择最优预报——分位数 $\tau$ 由高低报的边际成本比决定。
2. 以 P90 为舒适约束时，逐时舒适满足的标称概率为 90%。联合 48 h 的满足概率因误差的时间相关性而远高于独立性假设下的 0.006——Ni et al. (2024) 的模拟表明真实联合概率约 0.85--0.90。通过提高 $\tau_c$ 至 P95 或 P97.5，可达到 95% 联合保证水平。
3. 分位数间隙 $\Delta Q_{\tau}[t] = \hat{Q}_{0.9} - \hat{Q}_{0.1}$ 是预报不确定性的实时度量，可驱动 MPC 保守度的动态调整——大间隙时扩大安全裕度，小间隙时缩紧以节约成本。
4. 分位数感知调度相对于 P50 基准的额外运行成本约 2%--5%，同时将舒适违反率从 $\sim$50% 降至 $\sim$10%。成本-舒适权衡曲线可通过调节 $\tau_c$ 显式控制——$\tau_c = 0.90$ 是成本线性增长和舒适显著改善的折中点。
5. LP 接口以 `forecast`（三分位数数组）和 `comfort_quantile` / `storage_charge_quantile` / `storage_discharge_quantile`（可调参数）为输入，在装配约束矩阵时按决策域选择对应分位数的需求预报。动态分位数调整形成保守度反馈环。

---

## 10. 参考文献

1. Ni, Z., Zhang, C., Karlsson, M., & Gong, M. (2024). Quantile-based MPC with neural network forecasting for district heating. *Energy*, 290, 130123.
2. Koenker, R. (2005). *Quantile Regression*. Cambridge University Press. ISBN: 978-0-521-84573-1. §2.2（非对称损失下的最优分位数定理）.
3. Koenker, R., & Bassett, G. (1978). Regression quantiles. *Econometrica*, 46(1), 33--50. DOI: 10.2307/1913643.
4. Lim, B., Arik, S. O., Loeff, N., & Pfister, T. (2021). Temporal Fusion Transformers for interpretable multi-horizon time series forecasting. *International Journal of Forecasting*, 37(4), 1748--1764. DOI: 10.1016/j.ijforecast.2021.03.012.
5. 推导 A1：1R1C 建筑瞬态热模型，本体系。
6. 推导 A2：六类建筑原型参数化，本体系。
7. 推导 03：两阶段分解与典型日聚类，本体系。
8. 推导 08：建筑聚合线性性与方差标度，本体系。
9. 推导 09：MPC 递归可行性证明，本体系。
10. 推导 25：TFT 负荷预测架构与分位数回归，本体系。

---

*本推导用于竞赛报告附录 A.27，支撑 MPC 控制器从 TFT 分位数输出到分域决策的转换逻辑，并量化保守度-成本权衡。*
