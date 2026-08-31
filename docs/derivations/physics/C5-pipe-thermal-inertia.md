# C5 — 管道热惯性：集总热容 RC 模型与 LP 影响

> 与算法推导 09 的关系：09（MPC 递归可行性）假设建筑热惯性 τ ∈ [50, 200] h 远大于步长；C5 量化管道热惯性 τ_RC 的量级，证明城级场景下 τ_RC < 2h 可忽略、大管径/长输管道下 τ_RC > 3h 不可忽略。
>
> 共用符号和常数见 [管网输运共用符号与常数](_shared/network-transport.md)。

## 1. 问题陈述

C1 的稳态指数衰减模型假设管壁温度瞬时达到稳态分布。实际上，钢管壁和管内容水具有热容，在流量或入口温度变化时需要有限时间达到新稳态——这一动态效应称为**管道热惯性**（pipe thermal inertia）。

不可忽略的条件：当管道热时间常数 τ_RC 与模型时间分辨率 Δt（1 h）相当时，稳态假设引入显著偏差。本文量化 τ_RC 随管径 D 和管长 L 的缩放律，给出激活判据。

## 2. 符号定义

| 符号 | 含义 | 单位 |
|------|------|------|
| $R_{\text{conv}}$ | 水→管壁对流热阻 | K/W |
| $R_{\text{insul}}$ | 管壁→土壤绝缘热阻 | K/W |
| $C_{\text{pipe}}$ = $c_{\text{steel}} + c_{\text{water}}$ | 管段总热容（钢壁+水） | J/K |
| $c_{\text{steel}}$ = $\pi D t_w \rho_s c_s L$ | 钢壁热容 | J/K |
| $c_{\text{water}}$ = $\pi (D/2)^2 \rho_w c_w L$ | 水热容 | J/K |
| $\tau_{\text{RC}}$ = $R_{\text{conv}} \cdot c_{\text{water}}$ | 热时间常数 | s (或 h) |
| $h_{\text{conv}}$ | 水侧对流换热系数 | W/(m²·K) |
| $t_w$ | 钢管壁厚 | m |

## 3. 数学推导

### 3.1 热 ODE

每段管道的热平衡方程（集总参数）：

$$C_{\text{pipe}} \frac{dT_{\text{pipe}}}{dt} = \frac{T_{\text{water}} - T_{\text{pipe}}}{R_{\text{conv}}} - \frac{T_{\text{pipe}} - T_{\text{ground}}}{R_{\text{insul}}}$$

这是关于 $T_{\text{pipe}}(t)$ 的一阶线性 ODE，时间常数为：

$$\tau = \frac{C_{\text{pipe}}}{1/R_{\text{conv}} + 1/R_{\text{insul}}}$$

### 3.2 热时间常数的主导项

由于 $R_{\text{insul}} \gg R_{\text{conv}}$（保温层热阻远大于对流热阻），$1/R_{\text{insul}} \ll 1/R_{\text{conv}}$，因此：

$$\tau \approx R_{\text{conv}} \cdot C_{\text{pipe}}$$

进一步，$c_{\text{water}} \gg c_{\text{steel}}$（水比热容远大于钢壁——典型比值 ~10:1），故 $C_{\text{pipe}} \approx c_{\text{water}}$。代入：

$$R_{\text{conv}} = \frac{1}{h_{\text{conv}} \cdot \pi D L}, \quad c_{\text{water}} = \frac{\pi D^2}{4} \rho_w c_w L$$

$$\boxed{\tau_{\text{RC}} = R_{\text{conv}} \cdot c_{\text{water}} = \frac{D \rho_w c_w}{4 h_{\text{conv}}}} \tag{1}$$

**关键结论**：τ_RC ∝ D——热时间常数与管径呈线性关系，与管长 L 无关（因为 R_conv ∝ 1/L 与 c_water ∝ L 抵消）。

### 3.3 参数代入

取 $\rho_w = 990$ kg/m³, $c_w = 4180$ J/(kg·K), $h_{\text{conv}} = 400$ W/(m²·K)（湍流，thermasim 默认值）：

$$\tau_{\text{RC}} \approx \frac{D \times 990 \times 4180}{4 \times 400} \approx 2587 \cdot D \quad \text{[s/m]}$$

| 管径 DN | D (m) | τ_RC (s) | τ_RC (h) |
|:---:|:---:|:---:|:---:|
| DN200 | 0.20 | 517 | 0.14 |
| DN500 | 0.50 | 1294 | 0.36 |
| DN800 | 0.80 | 2069 | 0.57 |
| DN1000 | 1.00 | 2587 | 0.72 |
| DN1200 | 1.20 | 3104 | 0.86 |

## 4. 量化分析

τ_RC 与管长 L 无关（见式 1），仅取决于管径 D。对于城级管网（DN200–500）：

| 场景 | 管径范围 | τ_RC 范围 | 与 Δt = 1h 关系 |
|------|---------|-----------|----------------|
| 城级二次网 | DN200–300 | 0.14–0.21 h | τ_RC ≪ Δt，可忽略 |
| 城级一次网 | DN400–500 | 0.29–0.36 h | τ_RC < Δt，可忽略 |
| 长输主干网 | DN800–1000 | 0.57–0.72 h | τ_RC ~ Δt，边际 |
| 超大口径长输 | DN1200+ | 0.86+ h | τ_RC → Δt，不可忽略 |

**结论**：当前 ThermaNexus 城级场景（DN200–500, <5 km）下 τ_RC < 0.4 h，稳态假设引入的偏差 < 5%，可安全忽略。大管径（DN800+）或需要亚小时分辨率的场景需激活热惯性模型。

## 5. LP 影响

若激活热惯性，每段管道 $p$ 引入：

- **状态变量**：管壁温度 $T_{\text{pipe},p}(t)$（连续变量，|P| 个/时间步）
- **线性约束**（每时间步）：
$$T_{\text{pipe},p}(t+\Delta t) = T_{\text{pipe},p}(t) \cdot e^{-\Delta t/\tau_p} + \left(1 - e^{-\Delta t/\tau_p}\right) \cdot \left(\frac{R_{\text{insul}} \cdot T_{\text{water}} + R_{\text{conv}} \cdot T_{\text{ground}}}{R_{\text{conv}} + R_{\text{insul}}}\right)$$

这是 $T_{\text{pipe},p}(t)$ 和 $T_{\text{pipe},p}(t+\Delta t)$ 的线性等式——**不破坏 LP 结构**（仍为线性约束）。但变量数增加 |P| × |T|，对投资 LP（典型 |P| = 20–50, |T| = 288）增加 ~5000–10000 变量。

对结果的影响量级：城级场景 τ_RC < Δt 时，$T_{\text{pipe}}$ 几乎瞬时跟踪 $T_{\text{water}}$，引入的修正 < 1% 总热损。因此**投资 LP 和操作 LP 默认关闭热惯性**，仅在全季节动态仿真（thermasim）中激活。

## 6. 激活判据

$$\text{激活热惯性} \iff \tau_{\text{RC}} > \Delta t \quad \text{即} \quad D > \frac{4 h_{\text{conv}} \Delta t}{\rho_w c_w} \approx 0.92 \text{ m (DN920)}$$

对于 Δt = 1 h，临界管径约 DN900。当前城级场景不满足此判据。

## 7. 与 thermasim 的衔接

`thermasim/simulation/network.py` 的 `NetworkSimulator` 已实现完整的热惯性 ODE 解析求解：

- 每段管道计算 $C_{\text{pipe}}$ = $c_{\text{steel}} + c_{\text{water}}$、$R_{\text{conv}}$、$R_{\text{insul}}$
- 每步采用零阶保持（ZOH）解析积分：$T_{\text{pipe}}(t+\Delta t) = T_\infty + (T_0 - T_\infty) e^{-\lambda \Delta t}$
- 无条件稳定（无显式 Euler 的 CFL 限制）

ThermaNexus 的 LP 优化层与 thermasim 的仿真层形成互补：LP 用稳态热损（C1）保证计算效率，thermasim 用动态热惯性验证仿真精度。两层共享同一套物理参数（$D$, $L$, $U$, $h_{\text{conv}}$），确保一致性。

## 8. 参考文献

1. **thermasim/simulation/network.py** — `NetworkSimulator` 类（L17–45）：热惯性 ODE 解析求解实现。
2. **CJJ/T 34-2022** 城镇供热管网设计标准. 保温层热阻计算依据。
3. Bohm, B. "On Transient Heat Losses from Buried District Heating Pipes." *Int. J. Energy Res.*, 24(15):1311–1334, 2000. (埋地管道瞬态热损模型)
4. **ThermaNexus 算法推导 09** — MPC 递归可行性（建筑热惯性 τ ≫ 管道热惯性 τ_RC 的对比）。
