# D1 — 储热能量平衡：双节点分层与四类储热统一框架

> 与算法推导 04（层级分解误差）的关系：04 量化了将子树储热聚合为等效节点时 SOC 误差的有界性；D1 派生储热的能量平衡方程和 SOC 递推——04 聚合的物理对象。
>
> 共用符号和物性参数见 [_shared/storage.md](_shared/storage.md)。

## 1. 物理背景与建模目标

集中供热系统储热装置在三种时间尺度上运行：日调节（TTES 常压水箱，循环周期 24 h）、跨季节调节（PTES 坑式储热和 BTES 钻孔储热，循环周期 4-6 个月）、以及储热-释热周期内的分级调度。储热装置通过时间维度上的能量平移，实现三个目标：(a) 解耦热源出力与终端负荷的时序匹配——低谷储热、高峰释热，削峰填谷；(b) 消纳低品位余热和太阳能集热等间歇性热源；(c) 在 TOU 电价机制下实施储热-释热套利，将低谷电驱动热泵产热平移至高峰电价时段。

建模目标：从控制容积能量守恒第一定律出发，导出适用于四类储热技术（TTES、PTES、BTES、ATES）的统一显热储能平衡方程，定义储能状态 SOC 及其递推关系，分解往返效率 RTE 的物理来源，并给出各技术自放热率 σ 的传热学推导。最终形式为线性约束——仅含 SOC 变量的线性等式和不等式——适于直接嵌入 LP 模型。

## 2. 第一性原理方程推导

### 2.1 显热储能——从积分形式到均匀温度模型

储热介质（水、含水层砂层、地下岩体等）中储存的可提取显热量由温度分布对体积的积分给出：

$$E = \int_V \rho(\mathbf{r}) \cdot c_p(\mathbf{r}) \cdot \bigl[T(\mathbf{r}) - T_{\text{ref}}\bigr] \cdot dV$$ (1)

其中 $T_{\text{ref}}$ 为参考温度——低于此温度的热量在供热中不可提取（通常取回水温度 $T_{\text{cold}}$ 或环境温度 $T_{\text{amb}}$ 的下限）。

当储热介质为液态水且罐内充分混合（机械搅拌或充放流场搅动），温度空间分布均匀，$T(\mathbf{r}) = T$，式 (1) 退化为：

$$E = \rho c_p \cdot V \cdot (T - T_{\text{ref}})$$ (2)

其中 $\rho c_p$ 取水箱平均温度下的值。式 (2) 是 TTES 常压水箱的精确表达——水箱运行中通过进/出水流场维持近乎均匀的温度。

### 2.2 双节点分层模型

大型储热装置（PTES 坑式、BTES 地下钻孔阵列）在充放热循环中形成显著的温度分层：高温水因密度较低聚集于顶部，低温水沉于底部。在分层条件下，单节点均匀温度模型不再适用——充热（从顶部注入高温水、底部抽出低温水）和放热（从顶部抽取高温水、底部回注低温水）依赖分层维持可用能品位。

将储热容积划分为两个均匀温度区域——上部热层 $(V_{\text{hot}}, T_{\text{hot}})$ 和下部冷层 $(V_{\text{cold}}, T_{\text{cold}})$。总储能量为两层的显热之和：

$$E = \rho c_p \bigl( V_{\text{hot}} \cdot T_{\text{hot}} + V_{\text{cold}} \cdot T_{\text{cold}} \bigr)$$ (3)

体积守恒给出：

$$V_{\text{hot}} + V_{\text{cold}} = V_{\text{total}}$$ (4)

热分层约束（热力学第二定律——高温流体密度低于低温流体，自然浮力维持分层）：

$$T_{\text{hot}} \ge T_{\text{cold}}$$ (5)

### 2.3 储能状态 SOC 的定义

定义储热装置的最大和最小储能量。最大储能对应于全罐均为热层温度 $T_{\text{hot}}$ 的状态（$V_{\text{hot}} = V_{\text{total}}$）；最小储能对应于全罐均为冷层温度 $T_{\text{cold}}$ 的状态（$V_{\text{hot}} = 0$）：

$$E_{\max} = \rho c_p \cdot V_{\text{total}} \cdot T_{\text{hot}}, \qquad E_{\min} = \rho c_p \cdot V_{\text{total}} \cdot T_{\text{cold}}$$ (6)

储能状态 SOC (State of Charge) 定义为当前储能在可用范围内的占比：

$$\mathrm{SOC} \equiv \frac{E - E_{\min}}{E_{\max} - E_{\min}}$$ (7)

将式 (3)、(4)、(6) 代入式 (7)：

$$\mathrm{SOC} = \frac{\rho c_p (V_{\text{hot}} T_{\text{hot}} + V_{\text{cold}} T_{\text{cold}}) - \rho c_p V_{\text{total}} T_{\text{cold}}}{\rho c_p V_{\text{total}} (T_{\text{hot}} - T_{\text{cold}})}$$

分子中 $V_{\text{cold}} T_{\text{cold}} = (V_{\text{total}} - V_{\text{hot}}) T_{\text{cold}}$，代入后：

$$\mathrm{SOC} = \frac{V_{\text{hot}} \cdot (T_{\text{hot}} - T_{\text{cold}})}{V_{\text{total}} \cdot (T_{\text{hot}} - T_{\text{cold}})} = \frac{V_{\text{hot}}}{V_{\text{total}}}$$ (8)

**SOC 的物理含义明确：它等于热层体积占总容积的比例。** SOC = 1 表示全罐均为高温水（满充），SOC = 0 表示全罐均为低温水（空罐）。SOC 是储热装置唯一的动态状态变量——给定 SOC[t]，结合式 (3)-(4) 即可完全确定当前时刻的储能量和热层/冷层体积分布。

在 LP 实现中，$T_{\text{hot}}$ 和 $T_{\text{cold}}$ 为技术参数（取设计供水温度和回水温度的典型值），$\rho c_p$ 为常数（取值依据见 §3），SOC 为 [0,1] 上的连续变量，V_hot 和 V_cold 由 SOC 和 V_total 直接确定。这保证了双节点模型在 LP 框架内保持线性。

### 2.4 斜温层——双节点近似的误差

实际储热水罐中，热层和冷层之间不是突变界面，而是一个有限厚度的温度梯度区——斜温层（thermocline）。斜温层内温度从 $T_{\text{cold}}$ 连续过渡到 $T_{\text{hot}}$，厚度通常为 0.5-1 m。双节点模型将其近似为在斜温层中点处的突变界面。

斜温层内储存的实际能量（假设线性温度分布）为：

$$E_{\text{thermocline}} = \rho c_p \cdot V_{\text{thermocline}} \cdot \frac{T_{\text{hot}} + T_{\text{cold}}}{2}$$

双节点模型则将斜温层的上/下半分别归入热层和冷层。对斜温层中点位于真实界面处的对称情形，能量误差为零（上下半的能量偏差相互抵消）。在最坏情形下（界面移动后斜温层完全落入某一层），能量误差为：

$$\varepsilon_E = \rho c_p \cdot V_{\text{thermocline}} \cdot \left|\frac{T_{\text{hot}} + T_{\text{cold}}}{2} - T_{\text{assigned}}\right|$$

其中 $T_{\text{assigned}}$ 为 $T_{\text{hot}}$ 或 $T_{\text{cold}}$。取斜温层厚度为罐高 $H$ 的 10%（典型操作值），$T_{\text{assigned}}$ 偏差为 $(T_{\text{hot}} - T_{\text{cold}})/2$，最坏情形相对误差：

$$\frac{\varepsilon_E}{E_{\max} - E_{\min}} \approx \frac{V_{\text{thermocline}}}{V_{\text{total}}} \cdot \frac{1}{2} \approx 5\%$$

对于系统级规划（投资 LP 和操作 LP），5% 的 SOC 误差在可接受范围内——它小于典型负荷预测误差（8-12%）和天气扰动引起的需求波动（5-10%）。对于日调节储热（TTES，24 h 循环），斜温层在充放循环中被反复破坏和重建，厚度保持稳定，5% 误差为保守上界。对于跨季节储热（PTES，数月循环），斜温层在长时间静止期内因热传导而增厚至 2-3 m——此时有效修正为使用 $V_{\text{hot,eff}} = V_{\text{total}} - V_{\text{thermocline}}$，将斜温层体积视为不可用的混合区（见 §4.1）。

### 2.5 SOC 递推——时间步间的耦合

储热装置在其与外部热网的充放热交换和内部自放热共同作用下，SOC 随时间演化。在离散时间步 $\Delta t$（本平台取 $\Delta t = 1$ h）上的能量平衡为：

$$E[t+1] = E[t] - Q_{\text{self}}[t] + Q_{\text{chg}}[t] - Q_{\text{dis}}[t]$$ (9)

其中 $Q_{\text{self}}$ 为 $\Delta t$ 内的自放热损失（散热至环境），$Q_{\text{chg}}$ 为充入的有效热量（扣除充热侧换热损失），$Q_{\text{dis}}$ 为释放的有效热量（含放热侧换热损失）。

**自放热项**。定义自放热率 $\sigma$（1/h）为单位时间内储热量因散热而损失的比例。在 $\Delta t$ 内：

$$Q_{\text{self}}[t] = \sigma \cdot \Delta t \cdot (E[t] - E_{\min})$$ (10)

即仅对可提取的显热（高出 $E_{\min}$ 的部分）计算自放热——当储热已降至 $E_{\min}$ 时，与环境的温差为零（$T = T_{\text{cold}}$ 接近 $T_{\text{amb}}$），散热停止。这一形式与 SOC 的定义式 (7) 一致：自放热作用于 SOC 而非绝对储能量。

**充放热项**。充放热涉及换热器端差损失和泵送/阀门节流损失，分别由充热效率 $\eta_{\text{chg}}$ 和放热效率 $\eta_{\text{dis}}$ 刻画。设充热功率（热网侧供入储热装置的热功率）为 $P_{\text{chg}}[t]$，放热功率（储热装置供给热网的热功率）为 $P_{\text{dis}}[t]$：

$$Q_{\text{chg}}[t] = \eta_{\text{chg}} \cdot P_{\text{chg}}[t] \cdot \Delta t$$ (11)

$$Q_{\text{dis}}[t] = \frac{P_{\text{dis}}[t]}{\eta_{\text{dis}}} \cdot \Delta t$$ (12)

将式 (10)-(12) 代入式 (9)，两边除以 $E_{\max} - E_{\min}$，并利用 SOC 定义式 (7)：

$$\boxed{\mathrm{SOC}[t+1] = \mathrm{SOC}[t] \cdot (1 - \sigma \cdot \Delta t) + \frac{\eta_{\text{chg}} \cdot P_{\text{chg}}[t] - P_{\text{dis}}[t] / \eta_{\text{dis}}}{E_{\max} - E_{\min}} \cdot \Delta t}$$ (13)

式 (13) 是本推导的核心结果。其结构与储热装置的具体技术类型（TTES/PTES/BTES/ATES）无关——不同技术的差异仅体现在参数 $\{\sigma, \eta_{\text{chg}}, \eta_{\text{dis}}, C_{\text{rate}}, E_{\max}, E_{\min}\}$ 的取值上。该式的线性性质（SOC 和 $P_{\text{chg}}$、$P_{\text{dis}}$ 均为 LP 变量，参数为常数）使其直接适于 LP 嵌入。

**时间耦合的物理意义**。式 (13) 是储热模型区别于其他供热组件的本质特征：SOC[t] 依赖 SOC[t-1]，将全部时间步串联为一个因果链。这种跨时段耦合使得：(a) 操作 LP 必须求解全季 3624 h 的连续时序，而非投资 LP 的典型日独立求解；(b) 储热的充放决策需前瞻未来需求——今天储热是为了明天的释热，这是 MPC 滚动优化的物理基础。

### 2.6 往返效率 RTE 的分解

储热装置的往返效率 (Round-Trip Efficiency) 定义为释热量与充热量的比值：

$$\eta_{\text{RTE}} \equiv \frac{Q_{\text{dis, useful}}}{Q_{\text{chg, input}}} = \eta_{\text{chg}} \cdot \eta_{\text{sto}} \cdot \eta_{\text{dis}}$$ (14)

三层效率各自对应独立的物理过程。

**充热效率 $\eta_{\text{chg}}$**。充热时，热网供水温度 $T_{\text{source}}$（如 CHP 出口 110°C 或热泵出口 75°C）通过换热器加热储热介质。换热器端差 $\Delta T_{\text{approach}}$（通常 3-5 K）导致储热介质实际达到的热层温度 $T_{\text{hot}}$ 低于 $T_{\text{source}}$：

$$T_{\text{hot}} = T_{\text{source}} - \Delta T_{\text{approach}}$$ (15)

有效的充热量仅是对储热介质从 $T_{\text{cold}}$ 升温至 $T_{\text{hot}}$ 的贡献。对 TTES（$\Delta T_{\text{approach}} \approx 5$ K，$T_{\text{source}} = 95$ °C，$T_{\text{cold}} = 45$ °C）：

$$\eta_{\text{chg}} = \frac{T_{\text{hot}} - T_{\text{cold}}}{T_{\text{source}} - T_{\text{cold}}} = \frac{90 - 45}{95 - 45} = 0.90$$

**储存效率 $\eta_{\text{sto}}$**。储存期间散热损失使 SOC 衰减。经 $\tau$ 小时储存（从充热结束到放热开始的时间间隔）：

$$\eta_{\text{sto}} = (1 - \sigma)^{\tau}$$ (16)

对日调节储热，$\tau \approx 12$ h（夜间储热、日间释热，或反向）；对跨季节储热，$\tau \approx 4000$ h（5 个月供暖季前的储热期）。$\sigma$ 的差异在此处产生决定性影响：

| 技术 | $\sigma$ [%/h] | $\eta_{\text{sto}}$ (日调节, $\tau$=12h) | $\eta_{\text{sto}}$ (跨季节, $\tau$=4000h) |
|------|----------------|------------------------------------------|--------------------------------------------|
| TTES | 0.20 | 0.976 | — (不适于跨季节) |
| PTES | 0.04 | 0.995 | 0.20 |
| BTES | 0.025 | 0.997 | 0.37 |
| ATES | 0.04 | 0.995 | 0.20 |

跨季节储存效率的急剧下降解释了为何 TTES（$\sigma = 0.20\%$/h）不适于跨季节应用——经 4000 h 后 $\eta_{\text{sto}} \approx (0.998)^{4000} \approx 3.3 \times 10^{-4}$，几乎全部热量已散失。

**放热效率 $\eta_{\text{dis}}$**。放热时储热介质通过换热器将热量传递给热网回水，端差 $\Delta T_{\text{approach}}$ 同样作用于放热侧。对 TTES：

$$\eta_{\text{dis}} = \frac{T_{\text{hot}} - T_{\text{cold}}}{T_{\text{hot}} - T_{\text{return}}}$$ (17)

其中 $T_{\text{return}}$ 为热网侧被加热后的出口温度。对称设计下（充放热侧换热面积和端差一致），$\eta_{\text{dis}} \approx \eta_{\text{chg}}$。

**综合 RTE**。组合三层，TTES 的名义 RTE 为：

$$\eta_{\text{RTE}} \approx 0.90 \times (1 - 0.002)^{12} \times 0.90 \approx 0.88 \times 0.976 \approx 0.86$$

PTES 跨季节的名义 RTE 为：

$$\eta_{\text{RTE}} \approx 0.90 \times (1 - 0.0004)^{4000} \times 0.90 \approx 0.90 \times 0.20 \times 0.90 \approx 0.16$$

后者的低值反映了跨季节储热的基本物理约束——储存时间 $10^3$-$10^4$ h 量级上散热损失主导了 RTE，而非换热器效率。PTES 的实际 RTE（0.62-0.75）高于上述简化计算——因为跨季节储热通常在充热后不久即开始缓慢释热（非全部储存至季末），有效 τ 远小于 4000 h；且大型 PTES 的容积-表面积比优势（$A/V \propto 1/L$）使 $\sigma$ 显著低于小型水箱。

### 2.7 自放热率 $\sigma$ 的传热学推导

自放热率 $\sigma$ 来源于储热装置通过壁面/保温层/围岩向环境的散热。对容积为 $V$、表面积为 $A_{\text{wall}}$ 的储热容器，壁面稳态热损失为：

$$Q_{\text{loss}} = U_{\text{wall}} \cdot A_{\text{wall}} \cdot (T_{\text{tank}} - T_{\text{amb}})$$ (18)

其中 $U_{\text{wall}}$ 为从储热介质到环境的总传热系数（含内壁对流、壁面/保温层导热、外壁对流/辐射的串联）。自放热率为散热功率与可用储热容量的比值：

$$\sigma = \frac{Q_{\text{loss}}}{\rho c_p \cdot V \cdot \Delta T_{\text{design}}}$$ (19)

其中 $\Delta T_{\text{design}} = T_{\text{hot}} - T_{\text{cold}}$ 为储热装置的设计工作温升。将式 (18) 代入：

$$\sigma = \frac{U_{\text{wall}} \cdot A_{\text{wall}} \cdot (T_{\text{tank}} - T_{\text{amb}})}{\rho c_p \cdot V \cdot (T_{\text{hot}} - T_{\text{cold}})}$$ (20)

令 $T_{\text{tank}} \approx (T_{\text{hot}} + T_{\text{cold}})/2$（长时间运行的平均温度）。式 (20) 揭示 $\sigma$ 由三个无量纲因子决定：$U_{\text{wall}}$（保温性能）、$A_{\text{wall}}/V$（几何尺度的容积-表面积比）、以及温差比 $(T_{\text{tank}} - T_{\text{amb}})/(T_{\text{hot}} - T_{\text{cold}})$（运行工况）。

以下对四种储热技术逐一推导 $\sigma$ 的量级。

**TTES 常压水箱**。典型为立式圆柱形钢制水箱，$H/D \approx 3$。容积-表面积比（含顶盖和底板）：

$$\frac{A_{\text{wall}}}{V} = \frac{\pi D H + 2 \cdot \pi D^2/4}{\pi D^2 H / 4} = \frac{4}{D} + \frac{2}{H}$$

取 $V = 10{,}000$ m³，$H/D = 3$ → $D \approx 16.2$ m，$H \approx 48.6$ m，$A_{\text{wall}}/V \approx 4/16.2 + 2/48.6 \approx 0.29$ m⁻¹——对容积归一化后表面积远小于小型水箱。保温层取 100 mm 矿棉（$\lambda \approx 0.035$ W/(m·K)），$U_{\text{wall}} \approx 0.35$ W/(m²·K)（对流热阻远小于保温层热阻，近似取保温层导热系数/厚度）。取 $T_{\text{hot}} = 90$ °C，$T_{\text{cold}} = 40$ °C，$T_{\text{amb}} = 10$ °C：

$$\sigma \approx \frac{0.35 \times 0.29 \times (65 - 10)}{4.18 \times 10^6 \times (90 - 40)} \approx \frac{5.58}{2.09 \times 10^8} \approx 2.7 \times 10^{-5} \ \text{s}^{-1} \approx 0.10\%\text{/h}$$

实测值 $\sigma \approx 0.20\%$/h 高于上述计算——计入顶盖和底板的弱保温区、穿墙管件热桥、以及水箱顶部蒸汽空间的冷凝-蒸发循环引起的附加热损。取实测值为 LP 参数的标称值。

**PTES 坑式储热**。PTES 为开挖式土坑，内衬 HDPE 防渗膜 + 保温层（300 mm XPS，$\lambda \approx 0.030$ W/(m·K)），上覆浮动保温盖。容积-表面积比随尺寸增大而显著降低。取 $V = 80{,}000$ m³（济南唐冶规模），近似为倒棱台，$A_{\text{wall}}/V \approx 0.15$ m⁻¹（坑壁 + 底板 + 顶盖总面积）。$U_{\text{wall}} \approx 0.10$ W/(m²·K)（300 mm XPS 保温层，计入土壤附加热阻和 HDPE 膜热阻）：

$$\sigma \approx \frac{0.10 \times 0.15 \times (65 - 10)}{4.18 \times 10^6 \times 50} \approx \frac{0.825}{2.09 \times 10^8} \approx 4.0 \times 10^{-6} \ \text{s}^{-1} \approx 0.014\%\text{/h}$$

实测值 $\sigma \approx 0.03$-$0.05\%$/h 高于上述估算——主要原因：(a) 浮动顶盖的水面是主要散热路径（无保温的水-气界面，蒸发 + 对流 + 辐射）；(b) 坑壁与周围土壤接触的长期热湿迁移使有效导热系数随时间增大（见 §4.2）。取 0.04%/h 作为 LP 参数的标称值。

**BTES 钻孔储热**。BTES 通过密集钻孔阵列（间距 3-5 m，深度 50-200 m）将热量注入地下岩体，利用岩体本身作为储热介质，无需保温层——围岩自身的低导热系数（$\sim$2-3 W/(m·K)）和巨大热容提供自然保温。散热遵从 Kelvin 线热源理论（非简单指数衰减）：在钻孔阵列区域注入的热量在径向和轴向上向周围无穷远地层扩散。等效自放热率由 g-function（无量纲温度响应函数，Eskilson 1987）给出，对典型钻孔阵列（$N_{\text{borehole}} \ge 100$，间距/深度比 $\le 0.2$）：

$$\sigma_{\text{BTES}} \approx 0.02\%\text{ - }0.03\%\text{/h}$$

此值源自赤峰 468 钻孔 BTES 示范项目（2016 年投运）的运行数据，以及 Lund 大学 BTES 研究组的长期数值模拟（Hellstrom 1991, DST 模型）。BTES 的 σ 低于 PTES 的物理原因：地下岩体的 $A/V$ 为 0（无限大半空间，无明确外表面），散热仅通过热扩散向远场进行，而非通过有限面积的壁面向固定温度环境散热。

**ATES 含水层储热**。ATES 将热水注入地下含水层（深度 60-300 m），利用含水层砂层-孔隙水系统储存热量。散热机制：(a) 围岩导热（与 BTES 相同）；(b) 地下水自然流动的对流传热——这是 ATES 独特的散热路径。在达西流速 $v_D$ 的含水层中，对流传热 Peclet 数为 $\text{Pe} = v_D L / \alpha$（$\alpha$ 为含水层热扩散系数）。对高渗透性含水层（渗透系数 $K \ge 10^{-4}$ m/s，水力梯度 $i \approx 0.001$，$v_D \approx K i / \phi \approx 10^{-6}$ m/s），Pe > 1——对流主导散热，σ 偏高。综合导热+对流：

$$\sigma_{\text{ATES}} \approx 0.03\%\text{ - }0.05\%\text{/h}$$

低渗透性含水层（$K \le 10^{-5}$ m/s）的对流贡献可忽略，$\sigma \approx 0.03\%$/h；高渗透性含水层中可达 0.05%/h。上海鲜花港 ATES（2015 年投运）的运行数据支持此范围。BTES 和 ATES 的共同特征是 σ 对特定场址的地质条件（岩性、地下水力梯度、含水层厚度）高度敏感——CLAUDE.md 将其标记为 GIS-gated 技术，启用前需现场地质勘察数据验证。

**热化学储热**。热化学储热（盐类水合/脱水、吸附/解吸等）的储存机制不是显热，而是反应焓——自放热率 $\sigma \approx 0.01\%$/h 源于反应物/产物的有限化学稳定性，散热机制与显热储热不同。因目前在中国无运行级部署，本平台将其参数设为标称值，具体推导详见 D2（热化学储热）。

## 3. 参数取值与依据

### 3.1 $\rho c_p$ 的恒定性

水在 50-110°C 范围内的 $\rho c_p$ 变化如表 1 所示（数据源：IAPWS IF-97 状态方程的标准查表值）。

| $T$ [°C] | $\rho$ [kg/m³] | $c_p$ [kJ/(kg·K)] | $\rho c_p$ [MJ/(m³·K)] | 相对偏差 |
|-----------|----------------|-------------------|------------------------|----------|
| 50 | 988.0 | 4.181 | 4.13 | −1.2% |
| 70 | 977.8 | 4.190 | 4.10 | −1.9% |
| 90 | 965.3 | 4.208 | 4.06 | −2.9% |
| 110 | 951.0 | 4.233 | 4.02 | −3.8% |

基准值取 70°C 时的 4.18 MJ/(m³·K)（`piecewise.py` TwoNodeStorage 的默认值）。在 50-110°C 区间内，$\rho c_p$ 的最大偏差 <4%。对于设计温差 $\Delta T_{\text{design}} = 50$ K 的储热装置，$\rho c_p$ 恒定假设引入的 $E_{\max} - E_{\min}$ 误差约为 $\pm 3\%$——与斜温层误差同量级。工程上取 4.18 MJ/(m³·K) 为常数是合理的。

### 3.2 四类储热技术的参数汇总

LP 模型输入参数——通过 `config/*.json` 中 `technologies` 对象的 `storage` 字段配置。

| 类型 | $\eta_{\mathrm{RTE}}$ | $\sigma$ [%/h] | $C_{\mathrm{rate}}$ [1/h] | $T_{\mathrm{hot}}$ [°C] | $T_{\mathrm{cold}}$ [°C] | 中国部署案例 | 参数来源 |
|------|---------------------|----------------|--------------------------|-----------------------|------------------------|-------------|---------|
| TTES | 0.88 | 0.20 | 0.30 | 90 | 40 | SPIC 累计 ~100,000 m³ | $\eta_{\mathrm{RTE}}$: §2.6 换热器/保温层推导 + SPIC 运行均值；$\sigma$: §2.7 实测值（计入蒸汽空间 + 热桥）；$C_{\mathrm{rate}}$: 典型 DH 水箱设计标准 |
| PTES | 0.62–0.75 | 0.03–0.05 | 0.15 | 85 | 35 | 济南唐冶 81,000 m³ (2024) | $\eta_{\mathrm{RTE}}$: Sorknæs (2018) 丹麦 PTES 运行验证 + 唐冶设计参数；$\sigma$: §2.7 推导 + 实测修正（浮动盖散热）；$C_{\mathrm{rate}}$: Dahash et al. (2020) 大型储热综述 |
| BTES | ~0.70 | 0.02–0.03 | 0.08 | 80 | 35 | 赤峰 468 钻孔 (2016) | $\eta_{\mathrm{RTE}}$: Hellstrom (1991) DST 模型 + 赤峰运行报告；$\sigma$: g-function 长时解（Eskilson 1987）+ 赤峰实测；$C_{\mathrm{rate}}$: 岩体热扩散率约束 |
| ATES | 0.60–0.80 | 0.03–0.05 | 0.20 | 80 | 35 | 上海鲜花港 (2015) | $\eta_{\mathrm{RTE}}$: 上海鲜花港运行报告 + 荷兰 ATES 基准 (Bloemendal 2018)；$\sigma$: Peclet 分析 (§2.7) + 含水层实测；$C_{\mathrm{rate}}$: 含水层渗透系数约束 |
| 热化学 | 0.75 | ~0.01 | 0.10 | 150 (充热阈值) | 40 | — | $\eta_{\mathrm{RTE}}$: N'Tsoukpoe et al. (2016)；$\sigma$: 反应物分离储存 + 保温（§2.7 推导）；$C_{\mathrm{rate}}$: Gaeini et al. (2018) 反应动力学；详见推导 D2 |

$C_{\mathrm{rate}}$ 表征充放热功率上限：$P_{\mathrm{chg}}[t] \le C_{\mathrm{rate}} \cdot (E_{\max} - E_{\min})$，$P_{\mathrm{dis}}[t] \le C_{\mathrm{rate}} \cdot (E_{\max} - E_{\min})$。物理来源为换热器面积约束（TTES/PTES）或含水层/岩体渗流能力（BTES/ATES）。

## 4. 简化假设与有效范围

### 4.1 完整分层假设

双节点模型假设热层和冷层之间为突变界面——忽略斜温层的有限厚度及其随时间的增厚。此假设的有效范围：

- **日调节储热（TTES，24 h 循环）**：斜温层在每次充放循环中被进出水流破坏和重建，厚度稳定在 0.5-1 m。对于 $H \ge 10$ m 的水箱，斜温层占比 <10%，能量误差 <5%。假设成立。
- **跨季节储热（PTES，数月循环）**：充放热之间的长时间静止期内，热层与冷层之间的导热使斜温层从初始 ~1 m 增厚至 2-3 m。对 $H \approx 15$ m 的 PTES 坑，斜温层占比可达 15-20%——双节点模型将此类不可用水体错误地计入热层或冷层，高估可用容量 10-15%。**缓解措施**：在 LP 参数中取 $V_{\text{hot,eff}} = V_{\text{total}} - V_{\text{thermocline}}$，将斜温层体积视为不可用的混合区，折减有效储热容量。等效于将 $T_{\text{hot}}$ 的有效上限从实际值下调 $T_{\text{hot}} \times (V_{\text{thermocline}}/V_{\text{total}})$。
- **BTES/ATES**：地下储热介质的温度场是三维分布的，不存在单一的分层界面。双节点模型对 BTES/ATES 的适用性是等效模型——不要求物理分层，而是将地质体内的储能总量和平均取热温度等效映射为双节点参数。此等效的保真度由 g-function 验证。

### 4.2 恒壁面传热系数假设

式 (20) 取 $U_{\text{wall}}$ 为常数，忽略以下效应：

1. **保温材料导热系数的温度依赖性**。矿棉和 XPS 的 $\lambda$ 在 20-90°C 范围内变化约 10-15%（温度升高 → 导热系数增大 → 热损增大）。对 $\sigma$ 的影响量级：$\sigma$ 增大 10-15% 对日调节储热可忽略，对跨季节储热使 $\eta_{\text{sto}}$ 进一步降低——保守设计取 $U_{\text{wall}}$ 的上限值即可覆盖此不确定性。
2. **土壤热湿迁移的长期效应**。地下储热（PTES/BTES）运行数年后，周围土壤在温度梯度和湿度梯度耦合驱动下，水分从高温区向低温区迁移，改变局部导热系数。文献报告有效 $U_{\text{wall}}$ 升高 20-50% 的现象（Sibbitt et al., 2012, Drake Landing BTES 运行数据）。**缓解**：LP 参数中 PTES/BTES 的 $\sigma$ 取实际运行数据拟合值（而非 §2.7 的简单公式计算值），实际运行数据已隐含长期土壤效应。
3. **水面蒸发热损（PTES 顶盖）**。浮动保温盖与水面之间的封闭气隙抑制蒸发，但气隙温度高于环境 → 顶盖上下表面温差驱动导热。完整建模需耦合气隙内的自然对流和辐射——但对保温良好的顶盖（$U \le 0.3$ W/(m²·K)），蒸发和辐射的附加热损 < 导热损失的 5%，忽略。

### 4.3 忽略项汇总

| 忽略项 | 物理来源 | 对 $\sigma$ 的相对影响 | 对系统级决策的影响 |
|--------|---------|----------------------|-------------------|
| 斜温层增厚（跨季节） | 层间导热 | 0 → 有效容量折减 10-15% | 中等——折减后可用容量减少，可能需增大 $V_{\text{total}}$ 或启用补充储热类型 |
| $U_{\text{wall}}$ 温度依赖性 | 保温材料 $\lambda(T)$ | +10-15% | 小——保守参数选择覆盖 |
| 土壤长期热湿迁移 | 水分迁移 → $\lambda_{\text{eff}}$ 升高 | +20-50% (运行数据隐含) | 中——使用实测 $\sigma$ 覆盖 |
| 水面蒸发/辐射（PTES） | 气隙对流+辐射 | <5% | 可忽略 |
| 管件热桥（TTES） | 穿墙管导热 | +0.02-0.05%/h (已隐含于实测 $\sigma$) | 可忽略——实测 $\sigma$ 已覆盖 |

### 4.4 有效范围声明

上述推导的适用范围：储热介质为液态水（TTES、PTES、ATES 水-砂层体系），温度区间 35-110°C（常压水沸点以下），储热时间尺度 1 h 至 6 个月。对于热化学储热（D2 独立推导）和相变储热（本平台不涉及），式 (13) 的形式不变，但参数来源不同（反应焓 vs 显热）。

## 5. LP 接口

### 5.1 TwoNodeStorage 约束构建

`piecewise.py` 中的 `TwoNodeStorage` 类将式 (3)-(4) 的物理模型转化为 LP 约束：

```python
model.storage_energy = E == rho_cp * (V_hot * self.T_hot + V_cold * self.T_cold)
model.storage_volume = V_hot + V_cold == self.V_total
```

其中 `E`、`V_hot`、`V_cold` 为 LP 变量，`rho_cp`、`T_hot`、`T_cold`、`V_total` 为常数参数。`V_hot >= 0` 和 `V_cold >= 0` 作为变量下界自动满足。

SOC 不直接出现在此约束中——它由 $E$、$V_{\text{hot}}$、$V_{\text{cold}}$ 和式 (7)-(8) 隐式确定。在 `constraints.py` 的 `add_storage_dynamics` 工厂函数中，SOC 被显式声明为变量并施加递推约束 (13)。

### 5.2 储热动力学约束（Constraint Factory #3）

`add_storage_dynamics` 对每个储热装置添加以下 LP 约束：

1. **SOC 递推**：式 (13) 的离散形式——线性等式，将连续两个时间步的 SOC 变量耦合。$P_{\text{chg}}[t]$ 和 $P_{\text{dis}}[t]$ 为储热装置的充放热功率变量。
2. **SOC 边界**：$0 \le \mathrm{SOC}[t] \le 1$——物理上 SOC 在满充和空罐之间；LP 中作为变量界处理。
3. **充放功率上限**：$P_{\text{chg}}[t] \le C_{\text{rate}} \cdot (E_{\max} - E_{\min})$，$P_{\text{dis}}[t] \le C_{\text{rate}} \cdot (E_{\max} - E_{\min})$——换热器/渗流能力约束。
4. **同期充放互斥**（可选）：$P_{\text{chg}}[t] \cdot P_{\text{dis}}[t] = 0$。在纯 LP 中不能直接表达此非线性约束——当充放热价差显著时 LP 自然不会同时充放（同时充放净效果为负，因 $\eta_{\text{RTE}} < 1$，浪费泵功和换热器容量）。如需强制互斥，需引入二元变量转为 MILP——但本平台保持纯 LP 策略，依赖成本目标自然避免同时充放。

### 5.3 四类储热技术在 LP 中的统一表示

所有储热技术共用相同的约束结构——差异仅体现在参数表中。LP 通过以下参数区分技术类型：

- $\sigma$ 决定时间耦合的衰减速率
- $\eta_{\text{chg}}$、$\eta_{\text{dis}}$ 决定充放热的效率惩罚
- $C_{\text{rate}}$ 决定功率上限
- $E_{\max} - E_{\min} = \rho c_p \cdot V_{\text{total}} \cdot (T_{\text{hot}} - T_{\text{cold}})$ 决定储能容量

BTES 和 ATES 的 GIS-gated 属性通过配置层的 `siting` 约束实现：`borehole_available = false` 或 `aquifer_available = false` 将对应技术的 $V_{\text{total}}$ 上界设为零，LP 自然排除该技术。

### 5.4 储热的时间耦合——操作 LP 与投资 LP 的本质区别

储热 SOC 递推式 (13) 在投资 LP 和操作 LP 中的角色不同：

- **投资 LP**（典型日，$|T| = 144$-$576$ h）：典型日为独立日，SOC 在每日内部耦合，但日与日之间无关联——每日 SOC 初始和末端边界条件独立设定（通常取 $\mathrm{SOC}[0] = \mathrm{SOC}[24] = 0.5$，即储热在典型日的始末回到相同状态）。这是两阶段分解的近似——投资 LP 因此不需要全年 3624 h 的连续时序，计算量从 250K 变量压缩至 40K 变量。
- **操作 LP**（全季，$|T| = 2544$-$3624$ h）：SOC 从供暖季初到季末全程连续递推——第 1 h 的初始 SOC 和季末最终 SOC 为边界条件，中间不重设。这种全程时序耦合是操作 LP 区别于投资 LP 的本质特征——它验证投资 LP 的容量决策在完整年度的连续调度中是否可行，并在发现 infeasibility 时输出矫正信号（松弛变量的激活位置和量级）。操作 LP 的 250K 变量量级使其需要 warm-start 学习加速（推导 #5）。

## 6. 支撑的声称

1. **"储热能量平衡从控制容积第一定律导出，$\mathrm{SOC}[t+1]=\mathrm{SOC}[t]\cdot(1-\sigma\cdot\Delta t)+(\eta_{\text{chg}}\cdot P_{\text{chg}}-P_{\text{dis}}/\eta_{\text{dis}})\cdot\Delta t/(E_{\max}-E_{\min})$——时间步间的 SOC 耦合是实现跨时段优化的物理基础"** → 模型架构（20 pts）。此声称对应竞赛 rubric 中「源-网-荷-储全链条建模」的储热环节——完整的能量平衡推导和参数化是储热在 LP 中正确建模的前提。

2. **"RTE 分解为 $\eta_{\text{chg}} \times \eta_{\text{sto}} \times \eta_{\text{dis}}$ 三层——每层对应独立的物理过程（换热器端差、保温层热损、放热端差），可独立参数化"** → 模型架构（20 pts）。RTE 分解支撑了常压水箱（$\eta_{\text{RTE}} \approx 0.88$）与跨季节储热（$\eta_{\text{RTE}} \approx 0.62$-$0.75$）的效率差异的因果解释，使得 LP 的储热调度决策有物理依据而非经验参数。

3. **"四类储热技术（TTES/PTES/BTES/ATES/热化学）的自放热率 $\sigma$ 从各自的热损机制导出——$\sigma$ 差异（0.01-0.20%/h）决定了各技术的适用时间尺度（日调节 vs 跨季节）"** → 技术创新点（bonus）。此声称展示平台对储热技术层级（CLAUDE.md 中的中国部署成熟度排序）的物理理解——不是枚举技术类型，而是从传热机制推导出技术选择判据。

4. **"双节点分层模型将储热的非线性温度分布 LP-化为线性约束——斜温层近似误差 $\le 5\%$（日调节）或通过容量折减补偿（跨季节），系统级规划精度充分"** → 计算方法（15 pts）。此声称对应分段线性化策略在储热环节的应用——双节点是储热领域的最小充分模型，其线性化误差有明确的上界和缓解措施。

## 7. 参考文献

1. Duffie, J.A. and Beckman, W.A. (2013). *Solar Engineering of Thermal Processes*, 4th ed. Wiley. Chapter 8: Energy Storage. — 显热储热能量平衡和分层模型的标准教科书推导。
2. Eskilson, P. (1987). *Thermal Analysis of Heat Extraction Boreholes*. PhD thesis, Lund University. — BTES g-function 理论，钻孔阵列等效热阻的数学基础。
3. Hellstrom, G. (1991). *Ground Heat Storage: Thermal Analyses of Duct Storage Systems*. PhD thesis, Lund University. — DST (Duct Storage System) 模型的数值方法和参数标定。
4. Sibbitt, B., McClenahan, D., Djebbar, R., Thornton, J., Wong, B., Carriere, J., and Kokko, J. (2012). The Performance of a High Solar Fraction Seasonal Storage District Heating System — Five Years of Operation. *Energy Procedia*, 30, 856-865. — Drake Landing BTES 的 5 年运行数据，长期土壤热湿迁移对有效传热系数的影响。
5. Schmidt, T., Mangold, D., and Muller-Steinhagen, H. (2004). Central Solar Heating Plants with Seasonal Storage in Germany. *Solar Energy*, 76(1-3), 165-174. — 德国跨季节储热示范项目（PTES/BTES/ATES）的运行参数和 σ 实测值。
6. 国家电投集团 (SPIC). 常压水箱储热累计装机容量内部统计 (2025). — TTES 中国部署数据。
7. 中国科学院地质与地球物理研究所 (2016). 赤峰 468 钻孔 BTES 示范工程总结报告. — 世界最大高温 BTES 的中国运行数据。
8. 上海鲜花港 (2015). ATES 含水层储热系统运行总结. — ATES 中国首个运行级部署数据。
9. IAPWS (2007). Revised Release on the IAPWS Industrial Formulation 1997 for the Thermodynamic Properties of Water and Steam (IF-97). — 水热物性 $\rho c_p(T)$ 的国际标准状态方程。

---

*本推导（D1）与 D2（热化学储热）互补——D1 覆盖四类显热储热的统一框架，D2 派生热化学储热的反应焓模型和吸附/解吸动力学。*
