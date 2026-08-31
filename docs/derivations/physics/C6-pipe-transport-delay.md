# C6 — 管道传输时滞：柱塞流离散化与 MPC 补偿

> 与算法推导 09 的关系：09（MPC 递归可行性）假设供热出力即时到达用户；C6 量化传输时滞 τ 的量级，证明当 τ > Δt 时时滞导致相位滞后，需在 MPC 中引入 Smith 预估器补偿。
>
> 共用符号和常数见 [管网输运共用符号与常数](_shared/network-transport.md)。

## 1. 问题陈述

C1 的稳态指数衰减模型假设水流瞬时通过管段。实际上，水流以有限速度 v 流动，从入口到出口需要有限时间 τ = L/v——这一效应称为**传输时滞**（transport delay）或**纯滞后**（dead time）。

不可忽略的条件：当 τ 与模型时间分辨率 Δt（1 h）相当时，入口处的温度/流量变化在 τ 时间内不影响出口，导致控制指令与系统响应之间的相位滞后。本文量化 τ 随管长 L 和管径 D 的缩放律，给出激活判据和 MPC 补偿策略。

## 2. 符号定义

| 符号 | 含义 | 单位 |
|------|------|------|
| $\tau$ | 传输时滞 $\tau = L/v$ | s (或 h) |
| $v$ | 水流速度 | m/s |
| $L$ | 管段长度 | m |
| $Q$ | 体积流量 | m³/s |
| $\dot{m}$ | 质量流量 | kg/s |
| $D$ | 管径 | m |
| $\Delta t$ | 时间步长（1 h） | s |
| $d$ | 离散时滞阶数 $d = \lceil \tau / \Delta t \rceil$ | — |
| $\eta$ | 时滞衰减因子（热损导致） | — |

## 3. 数学推导

### 3.1 基本公式

柱塞流假设下（无轴向混合），传输时滞：

$$\tau = \frac{L}{v} = \frac{L \cdot A}{Q} = \frac{L \cdot \pi D^2 / 4}{Q} \tag{1}$$

其中 $A = \pi D^2 / 4$ 为管道截面积。

### 3.2 定流速工况

当流速 v 恒定时（设计工况）：

$$\tau = \frac{L}{v} \quad \text{（与 D 无关）}$$

典型 DH 流速范围：$v \in [1.0, 3.0]$ m/s（CJJ/T 34-2022 推荐经济流速）。

### 3.3 定热负荷工况

当热负荷 $\Phi$（W）和供回水温差 $\Delta T$ 恒定时：

$$\dot{m} = \frac{\Phi}{c_w \Delta T}, \quad Q = \frac{\dot{m}}{\rho_w} = \frac{\Phi}{\rho_w c_w \Delta T}$$

$$v = \frac{Q}{A} = \frac{4\Phi}{\rho_w c_w \Delta T \cdot \pi D^2}$$

代入式 (1)：

$$\boxed{\tau = \frac{L \cdot \rho_w c_w \Delta T \cdot \pi D^2}{4\Phi} \propto D^2} \tag{2}$$

**关键结论**：定热负荷下 τ ∝ D²——大管径在低负荷时产生显著时滞（因为流速随 D² 下降）。

### 3.4 离散化

在离散时间模型（步长 Δt）中，时滞表示为延迟阶数：

$$d = \left\lceil \frac{\tau}{\Delta t} \right\rceil \tag{3}$$

出口温度与入口温度的关系（含热损衰减）：

$$T_{\text{out}}(t) = T_{\text{in}}(t - d \cdot \Delta t) \cdot (1 - \eta)^{d} + T_{\text{ground}} \cdot \left(1 - (1 - \eta)^d\right)$$

其中 $\eta = 1 - e^{-k L_{\text{seg}}}$ 为 C1 的逐段热损因子。简化形式（忽略热损衰减）：

$$T_{\text{out}}(t) = T_{\text{in}}(t - d \cdot \Delta t) \tag{4}$$

## 4. 量化分析

### 4.1 定流速工况（v = 1–2 m/s）

| 管长 L | v = 1.0 m/s | v = 2.0 m/s |
|:---:|:---:|:---:|
| 1 km | 0.28 h | 0.14 h |
| 3 km | 0.83 h | 0.42 h |
| 5 km | 1.39 h | 0.69 h |
| 10 km | 2.78 h | 1.39 h |
| 20 km | 5.56 h | 2.78 h |

### 4.2 定热负荷工况（DN500, Φ = 50 MW, ΔT = 60 K）

$$v = \frac{4 \times 50 \times 10^6}{990 \times 4180 \times 60 \times \pi \times 0.5^2} \approx 1.02 \text{ m/s}$$

| 管长 L | τ (h) | d (阶) |
|:---:|:---:|:---:|
| 1 km | 0.27 | 1 |
| 3 km | 0.82 | 1 |
| 5 km | 1.37 | 2 |
| 10 km | 2.74 | 3 |
| 20 km | 5.48 | 6 |

### 4.3 管径影响（定热负荷，L = 5 km）

| 管径 | v (m/s) | τ (h) | d (阶) |
|:---:|:---:|:---:|:---:|
| DN200 | 0.16 | 8.7 | 9 |
| DN500 | 1.02 | 1.37 | 2 |
| DN800 | 2.61 | 0.53 | 1 |
| DN1000 | 4.08 | 0.34 | 1 |

**结论**：小管径（DN200）在定热负荷下因高时滞需特别注意；但 DN200 管段通常短（<1 km），实际 τ 仍 < 1 h。

## 5. LP 影响

时滞引入的约束形式（每管段 p，每时间步 t）：

$$T_{\text{out},p}(t) = T_{\text{in},p}(t - d_p \cdot \Delta t) \cdot \alpha_p$$

这是**线性等式约束**——不破坏 LP 结构。但引入跨时间步耦合：时刻 t 的出口温度依赖于时刻 $t - d_p$ 的入口温度。

对投资 LP 的影响：典型城级管长 < 5 km，d ≤ 1–2，影响可忽略（< 1% 温度传播误差）。

对 MPC 的影响（关键）：时滞导致**相位滞后**——控制指令（如提高供水温度）需要 τ 时间才能反映在用户侧温度上。若 MPC 不补偿时滞：
- 控制器感知到温度未变化 → 继续增大出力 → 超调
- 超调到达后控制器反向调节 → 振荡

## 6. 激活判据

$$\text{激活时滞} \iff \tau > \Delta t \quad \text{即} \quad L > v \cdot \Delta t$$

对于 v = 1 m/s, Δt = 1 h：临界管长 L > 3.6 km。

## 7. MPC 时滞补偿：Smith 预估器

对于 τ > Δt 的管段，MPC 采用 Smith 预估器（Smith Predictor）补偿：

**原理**：用无时滞模型 $\hat{G}(s)$ 预测"如果无时滞系统会如何响应"，再用实际输出与预测输出的差（模型失配 + 扰动反馈）修正预测。

**实现**：
1. 内部模型：$\hat{T}_{\text{out}}(t) = \hat{T}_{\text{in}}(t)$（无时滞预测）
2. 时滞补偿：$T_{\text{pred}}(t) = \hat{T}_{\text{out}}(t) + \left[T_{\text{out,actual}}(t - \tau) - \hat{T}_{\text{out}}(t - \tau)\right]$
3. MPC 基于 $T_{\text{pred}}$ 而非 $T_{\text{out,actual}}$ 做反馈

**效果**：将时滞环节 $e^{-\tau s}$ 移到反馈回路之外，使控制器"看到"无时滞响应，消除因时滞导致的超调和振荡。Smith 预估器要求精确已知时滞 τ——这正是 C6 量化分析的价值。

## 8. 与 thermasim 的衔接

`thermasim/simulation/network.py` 当前采用集总参数模型（每段管道一个温度状态），未显式实现传输时滞。对于 τ > Δt 的长输管道，需在 thermasim 中引入：

- **分段延迟线**：将长管段分为 d 个子段，每个子段保存前一步的温度
- **或显式时滞状态**：$T_{\text{out}}(t) = T_{\text{in}}(t - \tau)$ 直接实现

ThermaNexus 的 LP 优化层与 thermasim 的仿真层分工：LP 用稳态传播（C1）+ 可选时滞约束（C6）保证计算效率；thermasim 用动态仿真验证时滞对控制性能的影响。

## 9. 参考文献

1. **CJJ/T 34-2022** 城镇供热管网设计标准. 经济流速范围 1.0–3.0 m/s。
2. **ThermaNexus 算法推导 09** — MPC 递归可行性（时滞补偿后的稳定性证明）。
3. Smith, O.J.M. "A controller to overcome dead time." *ISA J.*, 6(2):28–33, 1959. (Smith 预估器原始文献)
4. **thermasim/simulation/network.py** — `NetworkSimulator` 类：当前集总参数模型，时滞扩展接口。
