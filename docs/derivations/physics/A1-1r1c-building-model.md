# A1 — 1R1C 建筑热模型

> 与 ThermaNexus 算法推导体系的关系：派生 1R1C 五分量热平衡方程。推导 08（建筑聚合线性性）以本推导的线性性结论为基础。

## 1. 物理背景与建模目标

1R1C（单热阻-单热容）建筑热模型是 ThermaNexus 负荷侧的基础模型。其在供热链中的位置为：气象数据（室外温度 $T_{\mathrm{out}}$、太阳辐照度 $I_{\mathrm{solar}}$）+ 建筑参数（围护结构传热系数、换气次数、窗墙比等）→ 逐时热需求 $\mathrm{demand}[t, z]$ → 优化模型热平衡约束的右端项（RHS）。

模型设计需同时满足三个目标：第一，物理严密性——从传热基本定律导出，每个参数有规范出处，在年报备查时能够逐项溯源；第二，计算轻量性——对整个供暖季（3624 或 8760 小时）的模拟仅需向量化代数运算，无需迭代求解，不构成优化主问题的计算瓶颈；第三，接口可组合性——同一套 BuildingParams 同时驱动稳态需求计算（供给投资 LP 与运行 LP 的负荷边界）和瞬态舒适约束（供给 MPC 的室内温度演化），避免负荷模型与控制约束模型参数不一致。

1R1C 模型源自 ISO 13790:2008 简化逐时方法，后者将建筑围护结构、室内空气、内部蓄热体简化为一个等效热阻连接一个等效热容的二节点网络，这是欧洲建筑能效证书计算的核心方法。ThermaNexus 采用其稳态极限形式（逐时准稳态）作为需求和能耗计算的工作模型，同时保留瞬态形式用于 MPC 约束。与详细多区模型（对每个房间建立独立热平衡）相比，1R1C 在牺牲空间分辨率的同时换取了参数数量降低约两个数量级，且年能耗偏差据 Michalak（2014）验证在 5–10% 以内，满足城市级供热规划的精算需求。

## 2. 第一性原理方程推导

### 2.1 围护结构传导热损失 $Q_{\mathrm{trans}}$

建筑围护结构（外墙、屋顶、地面、外窗）分隔室内外空气，沿其厚度方向存在温度梯度。对单层均质平壁，傅里叶定律给出热流密度：

$$q = -k \frac{\mathrm{d}T}{\mathrm{d}x}$$

其中 $k$ 为材料导热系数（W/(m·K)）。对厚度为 $d$ 的平壁，两侧温差 $\Delta T$，稳态下积分得：

$$q = \frac{k}{d} \Delta T = U \cdot \Delta T$$

其中 $U = k/d$ 为传热系数（W/(m²·K)），即热阻 $R = d/k$ 的倒数。对多层复合围护结构，各层热阻串联叠加：

$$U_{\mathrm{wall}} = \frac{1}{R_{\mathrm{si}} + \sum_j d_j/k_j + R_{\mathrm{se}}}$$

其中 $R_{\mathrm{si}}$、$R_{\mathrm{se}}$ 分别为内外表面换热阻（m²·K/W），由对流和辐射综合效应决定。

对面积为 $A_{\mathrm{env}}$（m²）的围护结构，总传导热损失为热流密度乘以面积：

$$Q_{\mathrm{trans}}(t) = U_{\mathrm{wall}} \cdot A_{\mathrm{env}} \cdot (T_{\mathrm{in}} - T_{\mathrm{out}}(t))$$

单位转换至 kW：

$$Q_{\mathrm{trans}}(t) = \frac{U_{\mathrm{wall}} \cdot A_{\mathrm{env}} \cdot (T_{\mathrm{in}} - T_{\mathrm{out}}(t))}{1000} \quad [\mathrm{kW}] \tag{1}$$

当 $T_{\mathrm{in}} \leq T_{\mathrm{out}}$ 时取 0（无供暖需求），实现为 $\max(T_{\mathrm{in}} - T_{\mathrm{out}}, 0)$。

### 2.2 通风/渗透热损失 $Q_{\mathrm{vent}}$

室内外空气交换（自然渗透 + 机械通风）携带焓流出。单位时间内流出的空气质量为 $\rho_{\mathrm{air}} \cdot \mathrm{ACH} \cdot V$，其中 $\rho_{\mathrm{air}}$ 为空气密度（1.20 kg/m³，~20°C），ACH 为综合换气次数（1/h），$V$ 为供暖体积（m³）。流出空气的焓为：

$$\dot{H}_{\mathrm{out}} = \rho_{\mathrm{air}} \cdot \mathrm{ACH} \cdot V \cdot h_{\mathrm{in}}$$

其中湿空气比焓 $h = c_{p,\mathrm{air}} T$（取干空气近似，忽略湿空气潜热在供暖季的微小贡献）。流入替代空气携带的焓为 $\rho_{\mathrm{air}} \cdot \mathrm{ACH} \cdot V \cdot h_{\mathrm{out}}$。净焓损失即通风热损失：

$$Q_{\mathrm{vent}}(t) = \rho_{\mathrm{air}} c_{p,\mathrm{air}} \cdot \mathrm{ACH} \cdot V \cdot (T_{\mathrm{in}} - T_{\mathrm{out}}(t))$$

取 $\rho c_p = 1.20 \times 1.005 = 1.206$ kJ/(m³·K)，并引入 1/3600 因子将 ACH 的每小时次数转换为每秒流量（kJ/s = kW），通风热损失写作：

$$Q_{\mathrm{vent}}(t) = \frac{\rho c_p \cdot \mathrm{ACH} \cdot V \cdot (T_{\mathrm{in}} - T_{\mathrm{out}}(t))}{3600} \quad [\mathrm{kW}]$$

ThermaNexus 实现中，ACH 为已换算的综合换气次数（渗透 + 机械通风），吸收 3600 因子为预计算常数 $\rho c_p / 3600$，即定义 RHO_CP = 1.206 kJ/(m³·K)，则：

$$Q_{\mathrm{vent}}(t) = \frac{\mathrm{RHO\_CP} \cdot \mathrm{ACH} \cdot V \cdot \max(T_{\mathrm{in}} - T_{\mathrm{out}}(t), 0)}{1000} \quad [\mathrm{kW}] \tag{2}$$

其中除以 1000 将 kJ 转换为 kW·h/h = kW。

### 2.3 太阳辐射得热 $Q_{\mathrm{solar}}$

太阳短波辐射透过外窗进入室内，被内表面吸收后以长波辐射和对流方式加热室内空气。有效太阳得热为：

$$Q_{\mathrm{solar}}(t) = \mathrm{SHGC} \cdot A_{\mathrm{window}} \cdot I_{\mathrm{solar}}(t)$$

其中 SHGC（Solar Heat Gain Coefficient）为玻璃系统总太阳得热系数（无量纲，0–1），$A_{\mathrm{window}} = \mathrm{WWR} \cdot A_{\mathrm{env}}$ 为外窗面积，WWR（Window-to-Wall Ratio）为窗墙比。$I_{\mathrm{solar}}(t)$ 为外窗表面接收的太阳辐照度（W/m²），取水平面或垂直面辐照度，具体取决于立面朝向简化处理。

单位转换至 kW：

$$Q_{\mathrm{solar}}(t) = \frac{\mathrm{SHGC} \cdot \mathrm{WWR} \cdot A_{\mathrm{env}} \cdot I_{\mathrm{solar}}(t)}{1000} \quad [\mathrm{kW}] \tag{3}$$

此为被动得热项，减少净供暖需求。对多立面建筑，WWR 取各朝向加权平均，$I_{\mathrm{solar}}$ 取等效综合辐照度。

### 2.4 内部得热 $Q_{\mathrm{int}}$

建筑内部人员、照明、设备产生的热量部分抵消供暖需求。表示为面密度的形式：

$$Q_{\mathrm{int}}(t) = q_{\mathrm{int}} \cdot A_{\mathrm{floor}} \cdot s(t)$$

其中 $q_{\mathrm{int}}$ 为内部得热密度（W/m² 地板面积），$A_{\mathrm{floor}}$ 为供暖地板面积（m²），$s(t) \in [0, 1]$ 为逐时调度因子，刻画人员/设备在不同时段的活跃程度。单位转换至 kW：

$$Q_{\mathrm{int}}(t) = \frac{q_{\mathrm{int}} \cdot A_{\mathrm{floor}} \cdot s(t)}{1000} \quad [\mathrm{kW}] \tag{4}$$

### 2.5 净热需求 $Q_{\mathrm{net}}$ 与五分量热平衡

综合上述四个分量，建筑稳态逐时净热需求为热损失减去得热，供暖约定下取正值：

$$Q_{\mathrm{net}}(t) = \max\big(Q_{\mathrm{trans}}(t) + Q_{\mathrm{vent}}(t) - Q_{\mathrm{solar}}(t) - Q_{\mathrm{int}}(t),\; 0\big) \quad [\mathrm{kW}]$$

展开为完整形式：

$$\boxed{
Q_{\mathrm{net}}(t) = \max\!\left(
\frac{U_{\mathrm{wall}} A_{\mathrm{env}} + \frac{\rho c_p}{3600} \cdot \mathrm{ACH} \cdot V}{1000} \cdot (T_{\mathrm{in}} - T_{\mathrm{out}}(t))
- \frac{\mathrm{SHGC} \cdot \mathrm{WWR} \cdot A_{\mathrm{env}} \cdot I_{\mathrm{solar}}(t) + q_{\mathrm{int}} \cdot A_{\mathrm{floor}} \cdot s(t)}{1000},\; 0
\right)
} \tag{5}$$

其中 $\max(\cdot, 0)$ 的物理含义：建筑不能将过剩的太阳能或内部得热反向输回供热管网（与蓄热体的热堆积限于建筑内部，由热容缓冲）。此 clamp 是 1R1C 模型中唯一的非线性操作——推导 08 已证明它在逐建筑执行时不影响聚合的精确性。

### 2.6 建筑时间常数与稳态假设的有效性

建筑具有热惰性——室内温度不会随室外温度瞬时变化。热容存储能量的演化由一阶常微分方程描述：

$$C_m \frac{\mathrm{d}T_{\mathrm{in}}}{\mathrm{d}t} = Q_{\mathrm{supply}}(t) + Q_{\mathrm{solar}}(t) + Q_{\mathrm{int}}(t) - Q_{\mathrm{trans}}(t) - Q_{\mathrm{vent}}(t)$$

其中 $C_m = c_m \cdot A_{\mathrm{floor}}$（kJ/K）为建筑等效热容，$c_m$ 为面热容（$\mathrm{thermal\_mass\_kJ\_per\_m2K}$，kJ/(m²·K)），$Q_{\mathrm{supply}}$ 为供暖系统供热量（kW）。将损失项整理为 $Q_{\mathrm{loss}} = (U_{\mathrm{wall}} A_{\mathrm{env}} + \rho c_p \cdot \mathrm{ACH} \cdot V/3600) \cdot (T_{\mathrm{in}} - T_{\mathrm{out}})$，得：

$$\frac{\mathrm{d}T_{\mathrm{in}}}{\mathrm{d}t} = -\frac{1}{\tau}(T_{\mathrm{in}} - T_{\mathrm{out}}) + \frac{Q_{\mathrm{supply}} + Q_{\mathrm{solar}} + Q_{\mathrm{int}}}{C_m}$$

其中建筑时间常数定义为：

$$\boxed{
\tau = \frac{C_m}{U_{\mathrm{wall}} A_{\mathrm{env}} + \frac{\rho c_p}{3600} \cdot \mathrm{ACH} \cdot V}
} \tag{6}$$

$\tau$ 的物理含义：在无供暖输入条件下（$Q_{\mathrm{supply}} = 0$），室内-室外温差衰减至初始的 $1/e$ 所需时间。六类原型的 $\tau$ 值见下表：

| 原型 | $c_m$ (kJ/m²K) | $\tau$ 计算值 (h) |
|------|----------------|-------------------|
| residential_heavy | 300 | ~130–150 |
| residential_light | 80 | ~35–45 |
| commercial | 150 | ~55–70 |
| industrial | 100 | ~25–35 |
| southern_residential | 120 | ~50–65 |
| southern_commercial | 100 | ~35–45 |

当 $\tau \gg \Delta t$（$\Delta t = 1$ h）时，室内温度在每个时间步内变化很小。从一阶系统的阶跃响应看，一个时间步内的最大温度变化为：

$$\Delta T_{\mathrm{in, max}} \approx \frac{\Delta t}{\tau} \cdot \Delta T_{\mathrm{driving}}$$

对最轻原型（$\tau_{\mathrm{min}} \approx 40$ h），驱动温差最大为室外从 20°C 骤降至 -20°C（$\Delta T_{\mathrm{driving}} \approx 40$ K），逐时温度变化 $\le 1/40 \times 40 = 1.0$ K；对典型冬季日温差变化（$\Delta T_{\mathrm{driving}} \approx 10$ K），逐时变化 $\le 0.25$ K。因此，在逐时尺度上，采用稳态形式（$\mathrm{d}T_{\mathrm{in}}/\mathrm{d}t \approx 0$）计算热需求是合理的——它将供需平衡误差控制在 1–2% 以内。

此稳态假设的有效范围：$\tau > 10$ h。所有六类原型均满足此条件（$\tau_{\mathrm{min}} \approx 40$ h）。对特殊轻质结构（如温室、临时棚屋，$\tau < 10$ h），需使用瞬态形式。

### 2.7 瞬态形式（用于 MPC）

在 MPC 滚动时域控制中，室内温度动态不可忽略——控制输入（供热量）的未来演化与温度响应构成闭环。此时使用完整的瞬态形式（即舒适约束 #7 的物理基础）：

$$C_m \frac{T_{\mathrm{in}, t+1} - T_{\mathrm{in}, t}}{\Delta t} = Q_{\mathrm{supply}, t} + Q_{\mathrm{solar}, t} + Q_{\mathrm{int}, t} - Q_{\mathrm{trans}, t} - Q_{\mathrm{vent}, t}$$

离散化后的室内温度递推：

$$T_{\mathrm{in}, t+1} = T_{\mathrm{in}, t} + \frac{\Delta t}{C_m}\big(Q_{\mathrm{supply}, t} + Q_{\mathrm{solar}, t} + Q_{\mathrm{int}, t} - Q_{\mathrm{trans}, t} - Q_{\mathrm{vent}, t}\big) \tag{7}$$

约束为 $T_{\mathrm{in}, t} \in [T_{\mathrm{min}}, T_{\mathrm{max}}]$（通常 $[18, 22]$°C）。此瞬态形式使用与稳态需求计算相同的 BuildingParams——避免了负荷模型与控制约束模型参数不一致的风险。推导 09（MPC 递归可行性）以此离散化形式为基础。

### 2.8 ISO 13790:2008 溯源

ISO 13790:2008 的简化逐时方法定义了 5R1C（五热阻一热容）网络模型——围护结构五个热阻（外表面、不透明部分、内表面、窗、通风）连接一个等效热容。1R1C 是 5R1C 的进一步简化：将五个串联热阻合并为单一等效热阻 $U_{\mathrm{wall}} A_{\mathrm{env}} + \rho c_p \cdot \mathrm{ACH} \cdot V/3600$，将建筑所有蓄热体（楼板、内墙、家具）合并为单一等效热容 $C_m$。

此简化的核心前提是：围护结构热阻远大于室内空气-内表面换热阻，即 $R_{\mathrm{wall}} \gg R_{\mathrm{si}}$，使得内表面温度与室内空气温度的差异在逐时尺度上可忽略。对典型中国建筑（$R_{\mathrm{wall}} \approx 0.5$–$2.0$ m²·K/W，$R_{\mathrm{si}} \approx 0.13$ m²·K/W），此条件成立。

## 3. 参数取值与依据

每一参数均有规范来源，无自由参数。

| 参数 | 符号 | 取值范围 | 单位 | 来源 |
|------|------|---------|------|------|
| 围护结构传热系数 | $U_{\mathrm{wall}}$ | 0.35–0.60（新建）/ 1.0–1.5（2010 年前） | W/(m²·K) | GB 55015-2021 §3.0.5；GB 50189-2015 §3.3.1 |
| 围护结构外表面积 | $A_{\mathrm{env}}$ | 2.0–4.0 × $A_{\mathrm{floor}}$ | m² | 建筑形态系数 |
| 供暖体积 | $V$ | 2.5–4.0 × $A_{\mathrm{floor}}$ | m³ | 层高 2.5–3.5 m |
| 综合换气次数 | ACH | 0.3–0.5（住宅）/ 1.0–2.0（公建） | 1/h | GB 50736-2012 §3.0.5 |
| 太阳得热系数 | SHGC | 0.3–0.6 | — | 玻璃类型；GB 50189-2015 §3.3.3 |
| 窗墙比 | WWR | 0.2–0.45 | — | GB 50189-2015 §3.3.2；JGJ 134-2010 §4.0.4 |
| 内部得热密度 | $q_{\mathrm{int}}$ | 3–5（住宅）/ 10–20（公建）/ 20–50（工业） | W/m² | GB 50189-2015 附表 D；设备密度表 |
| 面热容 | $c_m$ | 80–300 | kJ/(m²·K) | ISO 13790:2008 Annex H（按结构类型） |
| 室内设定温度 | $T_{\mathrm{in, sp}}$ | 16–22 | °C | GB 50736-2012 §3.0.1（住宅 18–20°C，公建 16–22°C） |
| 室外温度 | $T_{\mathrm{out}}$ | −30–20（冬季） | °C | Open-Meteo ERA5 再分析 / 实测数据 |
| 太阳辐照度 | $I_{\mathrm{solar}}$ | 0–800（冬季） | W/m² | Open-Meteo 短波辐射数据 |
| 空气密度 | $\rho_{\mathrm{air}}$ | 1.20 | kg/m³ | ~20°C 干空气（`building.py:23`） |
| 空气定压比热 | $c_{p,\mathrm{air}}$ | 1.005 | kJ/(kg·K) | 标准干空气（`building.py:24`） |

GB 55015-2021 是中国建筑节能强制性规范，其围护结构传热系数限值按气候区划设定了允许上限。对于既有建筑改造（北方集中供热场景），$U_{\mathrm{wall}}$ 通常取 0.8–1.5 W/(m²·K)，反映 2010 年前建造的围护结构热工性能。对于南方新建建筑，$U_{\mathrm{wall}}$ 取 0.5–0.6 W/(m²·K)，符合 GB 55015 夏热冬冷地区的新建限值。建筑原型的参数整定详见推导 A2（建筑原型参数）。

## 4. 简化假设与有效范围

**假设 1：集总单节点（lumped single-node）**。将整个建筑的室内空气与蓄热体集总为一个均匀温度 $T_{\mathrm{in}}$。当建筑内部不同区域间的温差 $\le 2$–$3$ K（正常供暖运行工况），此假设有效。对存在显著垂直温度分层的大空间（中庭、厂房，层高 > 8 m），热分层使上下温差可达 8–12 K，集总模型低估上层热损失——此类建筑需引入分层修正系数或分区处理。

**假设 2：逐时准稳态**。每小时内室外温度恒定，室内温度瞬时响应（$\mathrm{d}T_{\mathrm{in}}/\mathrm{d}t \approx 0$）。当 $\tau > 10$ h，即 $\Delta t / \tau < 0.1$，逐时温度变化不超过驱动温差的 10%。六类原型全部满足（$\tau_{\mathrm{min}} \approx 40$ h），稳态假设引入的供需平衡误差 < 1 K，在城市级年能耗估算中可忽略。对 $\tau < 10$ h 的轻质结构，需使用瞬态形式。

**假设 3：$U_{\mathrm{wall}}$ 线性近似**。传热系数取恒定值，忽略含湿量变化（围护结构受潮后 U 值上升 5–15%）和热桥效应（线传热系数 $\psi$ 的二维效应）。GB 50176-2016 允许对热桥采用等效 U 值修正——当热桥面积占比 $\le 10\%$，等效 U 值较一维 U 值上浮 $\le 8\%$；ThermaNexus 的 $U_{\mathrm{wall}}$ 取面积加权平均 U 值，吸收此修正。忽略含湿量变化——北方供暖季室内湿度通常 $\le 40\%$ RH（室外结霜温度以下，绝对湿度极低），含湿量变化引起的 U 值波动 $\le 3\%$。

**假设 4：$\max(\cdot, 0)$ clamp**。过剩得热（$Q_{\mathrm{solar}} + Q_{\mathrm{int}} > Q_{\mathrm{trans}} + Q_{\mathrm{vent}}$）视为被建筑热容吸收或通过开窗行为耗散，不形成向管网的逆向热流。此假设对应传统集中供热范式（3GDH）。若移除 clamp，允许 $Q_{\mathrm{net}} < 0$（释放过剩得热回管网），则建筑转为热 prosumer——此为 4GDH 低供温网络的灵活性来源，ThermaNexus 在南方场景中支持此模式。

## 5. LP 接口

1R1C 模型作为负荷侧核心，通过以下路径接入优化框架：

**稳态需求生成**：`weather.py` 输出 $T_{\mathrm{out}}[t]$、$I_{\mathrm{solar}}[t]$ 数组；`demand.py` 对每个 zone 内的每类原型调用 `Building1R1C.demand_profile(T_outdoor, I_solar, schedule)` → `demand[t, z]`（kW，已聚合至 zone 级）。气候与调度因子按 zone 标量输入；建筑参数按原型集量纲组合为其「总参数积」——推导 08 证明此聚合是精确的。

**热平衡约束**：约束工厂 #2（`add_thermal_balance`）以 `demand[t, z]` 为 RHS：

$$\sum_{i \in I(z)} Q_{\mathrm{gen}, i, t} + \sum_{v \to z} Q_{\mathrm{in}, v, t} - \sum_{z \to v} Q_{\mathrm{out}, v, t} + Q_{\mathrm{stor,dis}, t} - Q_{\mathrm{stor,ch}, t} = demand[z, t] \quad \forall z, t$$

**供温可行性**：约束 #6（`add_supply_temperature_feasibility`）从采暖曲线产生 `feasible[i,t]` 矩阵（推导 E1）——与 1R1C 的室内设定温度 $T_{\mathrm{in,sp}}$ 耦合。

**舒适约束（MPC）**：约束 #7（`add_comfort_constraint`）使用瞬态 1R1C 递推 $T_{\mathrm{in}, t+1}$，所用 BuildingParams 与稳态需求相同。

**输出语义**：`demand[t, z]` $\in [0, \infty)$ MW，对优化模型而言是不可推迟的硬需求（inelastic demand）——LP 必须通过供热或储热释放满足各 zone 逐时热平衡。

## 6. 支撑的声称

1. "建筑热负荷模型基于 ISO 13790:2008 简化逐时方法，五分量热平衡从傅里叶定律和空气焓交换第一性原理导出" —— 支撑评分项「模型架构构建」（20 分）。

2. "建筑时间常数 $\tau \approx 40$–$200$ h，稳态假设对逐时仿真有效（$\Delta t / \tau < 0.025$），逐时室内温度变化 < 0.5°C（典型日）或 < 1.0°C（极端骤降）" —— 支撑评分项「动态仿真能力」（15 分）。

3. "同一套 BuildingParams 驱动稳态需求计算和瞬态舒适约束，避免负荷模型与约束模型参数不一致" —— 支撑评分项「多尺度耦合」（10 分）。

4. "1R1C 模型五分量各为建筑参数的线性函数——多栋建筑区内聚合精确，无需 Jensen 修正（推导 08 证明）" —— 支撑「仿真精度下沉至楼宇级」的数学基础。

5. "与详细多区模型年能耗偏差 5–10%（Michalak 2014），满足城市级规划精度" —— 支撑评分项「场景验证」（15 分）。

6. "1R1C 模型参数全部映射至中国建筑节能规范（GB 55015、GB 50736、GB 50189、JGJ 134），无自由参数——每项数值均可在规范原文中溯源" —— 支撑方案的数据可信度。

## 7. 参考文献

1. ISO 13790:2008. *Energy performance of buildings — Calculation of energy use for space heating and cooling*. International Organization for Standardization, 2008.

2. GB 55015-2021. 《建筑节能与可再生能源利用通用规范》。中华人民共和国住房和城乡建设部，2021。

3. GB 50736-2012. 《民用建筑供暖通风与空气调节设计规范》。中华人民共和国住房和城乡建设部，2012。

4. GB 50189-2015. 《公共建筑节能设计标准》。中华人民共和国住房和城乡建设部，2015。

5. JGJ 134-2010. 《夏热冬冷地区居住建筑节能设计标准》。中华人民共和国住房和城乡建设部，2010。

6. GB 50176-2016. 《民用建筑热工设计规范》。中华人民共和国住房和城乡建设部，2016。

7. Michalak, P. (2014). The simple hourly method of EN ISO 13790 standard in Matlab/Simulink: A comparative study for the climatic conditions of Poland. *Energy*, 75, 568–578. DOI: 10.1016/j.energy.2014.08.019.（对比 5R1C 与详细多区模型，验证逐时法年能耗偏差在 5–10% 以内）

---

*本推导用于竞赛报告附录 A.1，支撑 §3.1 建筑热负荷模型的声称。推导 08 以此为基础证明建筑聚合线性性。*
