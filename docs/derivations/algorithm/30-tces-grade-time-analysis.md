# TCES 品位-时间图分析与品位约束经济代价

> 与推导 D2（热化学储热：反应热力学与品位约束）的关系：D2 从 Clausius-Clapeyron 方程导出 TCES 充热阈值 $T_{\text{charge}} \approx 150$ °C 并建立高品位充能约束 $P_{\text{chg}}^{\text{TCES}}[t] \leq \sum_{i \in \mathcal{I}_{\text{high-grade}}} P_{\text{out}}[i,t]$。本推导（算法 #30）将 D2 的高品位约束转化为可视化分析工具——品位-时间图——量化 TCES 跨季节高品位能量转移的时间分布、CHP 盈余可充能量、以及品位约束的经济代价。
>
> 与推导 D1（储热能量平衡）的关系：D1 定义了统一的 SOC 递推框架——品位-时间图以 SOC 曲线为基线，叠加充放热事件的品位带标注，展示 TCES 在时间-温度-能量三维空间中的独特性。
>
> 与推导 B2（CHP 热电可行域）的关系：B2 的抽凝线 $P_e \leq P_{e,\max} - \beta P_h$ 定义了 CHP 抽汽供热与发电的替代关系——品位约束的经济代价即源于此替代：抽汽用于 TCES 充热意味着放弃 LP 级发电收益。

## 目录

1. [问题陈述](#1-问题陈述)
2. [品位带定义](#2-品位带定义)
3. [CHP 盈余与 TCES 充热可行域](#3-chp-盈余与-tces-充热可行域)
4. [品位-时间图构造](#4-品位-时间图构造)
5. [品位约束的经济代价](#5-品位约束的经济代价)
6. [LP 接口与可视化](#6-lp-接口与可视化)
7. [参考文献](#7-参考文献)

---

## 1. 问题陈述

ThermaNexus 中四类储热技术各具不同的温度品位需求：TTES 和 PTES 以显热方式储存 45–90 °C 的中品位热量；BTES 和 ATES 储存 35–80 °C 的中低品位热量。TCES（热化学储热）因其储热机制为化学反应焓而非显热，充热需克服脱水反应热力学势垒——仅 $T \geq T_{\text{charge}} \approx 150$ °C 的热源可充能（D2 §2.6）。这使 TCES 成为唯一可跨季节储存高品位热的技术选项，其能量来源被结构性约束于 CHP 抽汽、燃气锅炉烟气、生物质锅炉和高温工业余热这四个高温热源。

TCES 在 ThermaNexus 优化框架中的角色引出了四个必须量化的问题：

1. **高品位能量可获得性**：供暖季各时段有多少 $T \geq 150$ °C 的热源出力可用于 TCES 充热？这些高温出力在全年时序中的分布如何？
2. **充热时间窗口**：CHP 在夏季和过渡季因热需求低而存在出力盈余——该盈余在何时、以多大功率可用？充热窗口的持续时间是否足够 TCES 在夏季完成满充？
3. **释热时间匹配**：TCES 在冬季高峰时段释热，但释热温度为 ~100 °C（通过水蒸气分压调控，D2 §2.4）——该温度是否与 DH 供水温度需求匹配？释热的时序分布是否有效削峰？
4. **品位约束的经济代价**：将 CHP 抽汽从发电路径（通过 LP 级继续膨胀至凝汽器）转移至 TCES 充热路径，意味着放弃该部分蒸汽的 LP 级发电收益——这一机会成本在全年尺度上的总量是多少？相对于 TCES 带来的冬季峰荷削减收益，该代价是否可接受？

品位-时间图（Grade-Time Diagram）以二维可视化同时回答上述四个问题。其数学构造遵循算法推导的标准格式——问题、定义、构造、LP 接口、参考文献——生成的结果可直接嵌入竞赛报告的技术分析章节和前端可视化面板。

---

## 2. 品位带定义

### 2.1 品位划分的物理依据

储热技术的品位需求由其储热机制决定。对显热储热（TTES、PTES、BTES、ATES），储热温度 $T_{\text{hot}}$ 决定可用能品位——充热热源温度仅需高于 $T_{\text{hot}} + \Delta T_{\text{approach}}$（换热器端差，约 5 K），效率随温差降低而下降但非二元。对热化学储热（TCES），充热条件由 Clausius-Clapeyron 方程控制：$P_{\text{H}_2\text{O}} < P_{\text{H}_2\text{O}}^{\text{eq}}(T)$（D2 式 (1)）。若 $T_{\text{source}} < T_{\text{charge}}$，则 $P_{\text{H}_2\text{O}}^{\text{eq}}(T_{\text{source}}) < P_{\text{H}_2\text{O}}$（操作分压），平衡向水合方向移动——脱水无法启动。这是热力学方向性的硬约束，非效率问题。

基于上述物理差异，定义三个品位带：

| 品位带 | 温度范围 [°C] | 对应热源 | 储热匹配 |
|:---|:---|:---|:---|
| 高品位 (high-grade) | $T \geq 100$ | CHP 抽汽（≥4 bar，~160 °C）、燃气锅炉烟气（~180 °C）、生物质锅炉（>200 °C）、高温工业余热 | TCES 充热（需 $T \geq 150$ °C 的子集）、TTES/PTES 充热（效率高） |
| 中品位 (medium-grade) | $45 \leq T < 100$ | HP 出水（65–90 °C）、中温余热（50–80 °C）、太阳能 ETC（60–90 °C）、CHP 抽汽经换热后 | TTES、PTES、BTES、ATES 充热 |
| 低品位 (low-grade) | $T < 45$ | 低温余热（数据中心 ~35 °C）、太阳能 FPC（30–50 °C）、环境环路 | 需 HP 提质后方可储热或直接利用 |

**高品位子带**：在高品位带内进一步划分 TCES 充热可行子带 $T \geq T_{\text{charge}} \approx 150$ °C。此子带仅包含 CHP 抽汽（≥4 bar，饱和温度 ≥151 °C）、燃气锅炉烟气（~180 °C）、生物质锅炉（>200 °C）和高温工业余热（>200 °C）。热泵（$T_{\max} \approx 90$ °C）、太阳能非聚光集热（$T_{\max} \approx 100$ °C）、电锅炉常压出水（$T_{\max} \approx 110$ °C）均被排除——参见 D2 §2.6 的技术筛选表。

### 2.2 品位函数

定义品位函数 $\Gamma: \mathbb{R}_{\geq 0} \to \{L, M, H\}$，将热源出口温度映射到品位带：

$$\Gamma(T) = \begin{cases}
H & \text{if } T \geq 100 \text{ °C} \\
M & \text{if } 45 \leq T < 100 \text{ °C} \\
L & \text{if } T < 45 \text{ °C}
\end{cases} \tag{1}$$

对 TCES 充热可行子带，定义示性函数：

$$\mathbf{1}_{\text{TCES}}[t] = \begin{cases}
1 & \text{if } \exists i \in \mathcal{I}: P_{\text{out}}[i,t] > 0 \land T_i^{\max} \geq 150 \text{ °C} \\
0 & \text{otherwise}
\end{cases} \tag{2}$$

在品位-时间图中，$\mathbf{1}_{\text{TCES}}[t] = 1$ 的时段以橙色（充热可行窗口）标注；若该时段 TCES 实际充热功率 $P_{\text{chg}}^{\text{TCES}}[t] > 0$，则加深为充热事件标记。

---

## 3. CHP 盈余与 TCES 充热可行域

### 3.1 CHP 出力盈余定义

CHP 机组的逐时供热出力 $P_h^{\text{CHP}}[t]$ 由 LP 在热电可行域内调度决定（B2 §2.6）。定义 CHP 供热出力盈余为最大供热能力与实际调度出力之差：

$$\Delta P_h^{\text{CHP}}[t] = P_{h,\max}^{\text{CHP}} - P_h^{\text{CHP}}[t] \tag{3}$$

其中 $P_{h,\max}^{\text{CHP}}$ 为 CHP 机组在全抽汽工况下的最大供热出力（B2 顶点 B 的 $P_h$ 坐标）。

CHP 运行于部分负荷（$\Delta P_h^{\text{CHP}}[t] > 0$）的原因有三：

1. **热需求低谷**：夏季和过渡季（4–5 月、9–10 月）DH 热需求仅为冬季峰值的 10–20%，CHP 被迫降负荷或停机。
2. **经济调度替代**：LP 按边际成本排序热源——当 HP（COP > 3 时边际成本 < CHP 燃料成本）或余热（零燃料成本）可用时，CHP 在调度中被挤至更低出力。
3. **排放约束绑定**：在 $\varepsilon$-约束法（#02）遍历的严排放上限下，碳密集型 CHP 被约束限出力，余量由低碳热源填补。

### 3.2 抽汽盈余——TCES 可充能量

CHP 供热出力盈余并不直接等价于 TCES 可充能量。TCES 充热需要高品位蒸汽（$T \geq 150$ °C），而 CHP 抽汽参数（压力、温度）决定了实际可用的高品位热功率：

$$\Delta P_{\text{TCES}}[t] = \min\left(\Delta P_h^{\text{CHP}}[t], \; P_{h,\max}^{\text{steam}}[t]\right) \tag{4}$$

其中 $P_{h,\max}^{\text{steam}}[t]$ 为时刻 $t$ CHP 可提供的满足 $T \geq 150$ °C 的抽汽热功率上限。该上限受汽轮机最小凝汽流量约束（B2 §2.6 顶点 C 的 $P_h$ 坐标即为 $P_{h,\max}$——全抽汽工况下的最大供热出力，此时 LP 级流量为零，$P_e = \alpha P_{h,\max}$）：

$$P_{h,\max}^{\text{steam}}[t] = \min\left(P_{h,\max}^{\text{CHP}}, \; \frac{\dot{m}_{\text{steam}}[t]}{\dot{m}_{\text{steam}}^{\text{rated}}} \cdot P_{h,\max}^{\text{rated}}\right) \tag{5}$$

其中 $\dot{m}_{\text{steam}}[t]$ 为时刻 $t$ 的实际主蒸汽流量，$\dot{m}_{\text{steam}}^{\text{rated}}$ 为额定值。式 (5) 的第二项反映部分负荷下主蒸汽流量降低导致的最大抽汽能力下降。

### 3.3 典型规模下的盈余量级

以 200 MW$_e$ 抽凝 CHP（$P_{h,\max} \approx 300$ MW$_h$，$\beta \approx 0.26$，B2 §3.3）为例，在不同季节的典型盈余如下：

| 季节 | 月份 | 日均热需求 [MW] | CHP 日均出力 [MW] | $\Delta P_h^{\text{CHP}}$ [MW] | 可用充热窗口 [h/day] | 日均可充能量 [MWh/day] |
|:---|:---|:---:|:---:|:---:|:---:|:---:|
| 冬季尖峰 | 12–2 | 250–300 | 280–300 | 0–20 | 0–4 | 0–80 |
| 冬季基荷 | 11, 3 | 150–220 | 180–250 | 50–120 | 8–16 | 400–1920 |
| 过渡季 | 4, 10 | 60–100 | 80–150 | 150–220 | 12–20 | 1800–4400 |
| 夏季低谷 | 5–9 | 20–50 | 40–80 | 220–260 | 16–24 | 3520–6240 |

**关键结论**：过渡季和夏季的 CHP 盈余可提供 3520–6240 MWh/day 的 TCES 充热潜力。若 TCES 设计容量为 5000 MWh（对应约 10,000 m³ Mg(OH)$_2$ 床层，$\rho_E \approx 500$ kWh/m³，D2 §2.5），则在过渡季的 2–3 天内即可完成满充。这意味着 TCES 的充热时间窗口由热源可用性（而非充热功率瓶颈，$C_{\text{rate}} = 0.10$ h$^{-1}$ 对应 10 h 满充）决定——对于 200 MW CHP，过渡季每天仅需 2–3 h 的抽汽即可充满 TCES。

### 3.4 非 CHP 高温热源的充热贡献

在 CHP 不可用或排放约束禁止其运行时，其他高温热源可填补 TCES 充热缺口：

$$\Delta P_{\text{TCES}}[t] = \min\left(\sum_{i \in \mathcal{I}_{\text{high-grade}}} \max(0, P_i^{\max} - P_i[t]), \; P_{\text{chg}}^{\max, \text{TCES}}\right) \tag{6}$$

其中 $\mathcal{I}_{\text{high-grade}} = \{i \mid T_i^{\max} \geq 150 \text{ °C}\}$。在 ThermaNexus 默认技术目录中，此集合包含 CHP、燃气锅炉、生物质锅炉，以及可选的高温工业余热（若场景配置中包含）。

实际调度中，燃气锅炉和生物质锅炉通常作为调峰热源在冬季运行——它们的高温出力在冬季就已被 DH 直接利用，而非闲置可充 TCES。因此，**CHP 抽汽是 TCES 充热的实际主力**——CHP 在夏季和过渡季因热需求低而被迫降负荷，其空闲的抽汽能力是 TCES 跨季节充热的物理基础。

---

## 4. 品位-时间图构造

### 4.1 坐标系与维度

品位-时间图是定义在时间-品位二维平面上的堆叠面积图加曲线叠加的复合可视化：

- **横轴**：时间 $t$（h），覆盖供暖季完整时序。典型范围为 10 月 15 日 – 次年 4 月 15 日，共 $T = 3624$ h（$\Delta t = 1$ h）。
- **纵轴**：温度品位带，分为三个离散带——低品位（$T < 45$ °C，底部，浅灰色）、中品位（$45 \leq T < 100$ °C，中部，浅蓝色）、高品位（$T \geq 100$ °C，顶部，分为两个子带——100–150 °C 浅橙色，$\geq 150$ °C 深橙色）。
- **堆叠面积**：每时间步 $t$ 的 TCES SOC 变化量 $\Delta \text{SOC}[t] = \text{SOC}[t] - \text{SOC}[t-1]$ 以柱状图形式绘制在对应品位带上——充热（$\Delta \text{SOC} > 0$）为正向柱（橙色），释热（$\Delta \text{SOC} < 0$）为负向柱（蓝色）。
- **叠加曲线**：$\text{SOC}[t]$ 以黑色实线叠加，左纵轴标注 0–1（或 0–100%）。
- **热源盈余指示**：在图表顶部以热力图或柱状图显示 $\mathbf{1}_{\text{TCES}}[t] \cdot \Delta P_h^{\text{CHP}}[t]$——即 TCES 充热可行窗口内 CHP 的实际可用盈余功率。

### 4.2 构造算法

设从 LP 解中提取的时间序列数据：

| 变量 | 含义 | 来源 |
|:---|:---|:---|
| $\text{SOC}[t]$ | TCES 储能状态，$t \in \{0, 1, \ldots, T\}$ | D1 式 (13) |
| $P_{\text{chg}}^{\text{TCES}}[t]$ | TCES 充热功率 [MW] | LP 决策变量 |
| $P_{\text{dis}}^{\text{TCES}}[t]$ | TCES 释热功率 [MW] | LP 决策变量 |
| $P_h^{\text{CHP}}[t]$ | CHP 供热出力 [MW] | LP 决策变量 |
| $\mathbf{1}_{\text{TCES}}[t]$ | 充热可行窗口示性函数 | 式 (2) |

**算法**：品位-时间图数据构造

```
输入: SOC[0..T], P_chg[1..T], P_dis[1..T], P_h_CHP[1..T], 1_TCES[1..T]
输出: grade_time_data（用于 matplotlib 堆叠面积图的数据结构）

# 初始化
charge_high  = zeros(T)   # 高品位充热量 (≥150°C)
charge_mid   = zeros(T)   # 中品位充热量 (100–150°C，TCES 不可用但仍记录)
discharge    = zeros(T)   # 释热量 (~100°C，高品位带)
chp_surplus  = zeros(T)   # CHP 盈余（TCES 充热可行窗口内的盈余功率）
grade_cost   = zeros(T)   # 逐时品位约束经济代价 [CNY]

# 逐时构造
for t in 1..T:
    # 1. CHP 盈余计算
    chp_surplus[t] = 1_TCES[t] * (P_h_max_CHP - P_h_CHP[t])

    # 2. TCES SOC 变化量
    delta_SOC = SOC[t] - SOC[t-1]

    # 3. 品位带分配
    if delta_SOC > 0:           # 净充热
        # TCES 充热均为高品位 (≥150°C)——来自 D2 高品位充能约束
        charge_high[t] = delta_SOC * E_max  # 转换为能量 (MWh)
        # 品位约束经济代价（详见 §5）
        grade_cost[t] = p_elec[t] * beta * charge_high[t] / eta_chg

    elif delta_SOC < 0:         # 净释热
        # TCES 释热温度 ~100°C（D2 §2.4），属于高品位带
        discharge[t] = -delta_SOC * E_max
        grade_cost[t] = 0       # 释热无品位代价

    # else: SOC 不变，无柱状图

# 4. 累积量计算（用于堆叠面积图）
charge_high_cum  = cumsum(charge_high)
discharge_cum    = cumsum(discharge)

# 5. 品位约束总经济代价
total_grade_cost = sum(grade_cost)
```

其中 $E_{\max} = \rho_E \cdot V_{\text{total}}$ 为 TCES 最大储能容量 [MWh]（D1 式 (6)），$\eta_{\text{chg}} \approx 0.866$ 为充热效率（D2 §5），$\beta$ 为功率损失系数（B2 式 (4)）。

### 4.3 图的解读——四个分析维度

品位-时间图同时支持以下四个分析维度：

**(a) 高品位能量可获得性**：橙色柱的高度和分布密度直接展示高品位充热事件的时序——集中在过渡季（10–11 月、3–4 月）和夏季（5–9 月）。顶部热力图显示 CHP 盈余的丰度——过渡季盈余最大（150–260 MW），夏季次之（220–260 MW 但持续时间更长），冬季尖峰时段盈余趋近于零。

**(b) 充热时间窗口**：橙色密集区对应 CHP 热需求低谷——夏季 6–8 月因 DH 仅供应生活热水（~5–10% 峰值），CHP 盈余持续 18–24 h/day。过渡季 4 月和 10 月盈余为 12–16 h/day。冬季 12–2 月的橙色柱稀少且矮——充热窗口收窄至 0–4 h/day，且盈余量小（0–20 MW），无法支持大规模充热。

**(c) 释热时间匹配**：蓝色柱集中于冬季高峰时段（12–2 月）——TCES 在 CHP 接近满负荷时释热，补充供热缺口。释热位置与橙色柱形成季节对称——夏季充、冬季放，跨季节能量平移一目了然。释热温度 ~100 °C 的位置处于高品位带上部，可满足 DH 一次网供水温度需求（典型设计 110–130 °C，CJJ 28-2014），无需额外提质。

**(d) 品位约束经济代价**：图表附带的 `grade_cost[t]` 时间序列在充热时段非零，其累积值标注于图例中。过渡季充热时电价通常为平段或谷段（300–500 CNY/MWh），品位代价相对较低；若 LP 出于碳约束将充热推迟至冬季（电价峰值 800–1000 CNY/MWh），品位代价显著升高——品位-时间图通过橙色柱在时间轴上的分布直观显示这一调度决策的后果。

### 4.4 与 TTES/PTES 品位-时间图的对比

为突出 TCES 的独特性，可并行绘制 TTES 或 PTES 的品位-时间图作为对照：

| 特征 | TCES | TTES / PTES |
|:---|:---|:---|
| 充热品位带 | 高品位（≥150 °C） | 中品位（45–100 °C） |
| 充热热源 | 仅 CHP 抽汽、燃气锅炉等高温源 | CHP、HP、余热、太阳能均可 |
| 充热季节 | 夏季 + 过渡季（CHP 盈余期） | 任何热源盈余时段 |
| 释热品位带 | 高品位（~100 °C） | 中品位（45–90 °C） |
| 跨季节能力 | 是（$\sigma \approx 0.01\%$/h） | PTES 有限（$\sigma = 0.04\%$/h，一年剩 ~20%）；TTES 不可（$\sigma = 0.20\%$/h） |
| 品位约束代价 | 有——放弃 LP 级发电 | 无——中品位热源无发电机会成本 |

对照图揭示 TCES 与显热储热的根本分工：TCES 专门储存 CHP 在非供暖季被迫闲置的高品位抽汽能力；TTES/PTES 储存各种中品位热源（HP、余热、太阳能）的盈余。两者的品位-时间图在纵轴上占据不同的带——TCES 独占高品位上部（橙色），TTES/PTES 占据中品位（蓝色），互不重叠。

---

## 5. 品位约束的经济代价

### 5.1 机会成本模型

TCES 品位约束的经济代价源于 CHP 抽汽的热-电替代关系。当 1 MWh 的蒸汽从发电路径（经过 HP + LP 两级膨胀至凝汽器）转移至 TCES 充热路径（仅经过 HP 级，在抽汽点被提取），LP 级损失 $\beta$ MWh 的发电出力（B2 式 (4)–(5)）。这部分损失的电量可以按市场电价出售——品位约束的机会成本即为放弃的电费收入。

定义逐时品位约束经济代价：

$$C_{\text{grade}}[t] = p_{\text{elec}}[t] \cdot \Delta P_{e,\text{lost}}[t] \tag{7}$$

其中 $p_{\text{elec}}[t]$ 为时刻 $t$ 的上网电价 [CNY/MWh]，$\Delta P_{e,\text{lost}}[t]$ 为因抽汽用于 TCES 充热而放弃的发电出力 [MW]：

$$\Delta P_{e,\text{lost}}[t] = \beta \cdot \frac{P_{\text{chg}}^{\text{TCES}}[t]}{\eta_{\text{chg}}} \tag{8}$$

这里 $\beta$ 为 B2 定义的功率损失系数——每 MWh 抽汽供热导致 $\beta$ MWh 发电损失（$\beta \approx 0.26$ 对国内典型超高压 200 MW 抽凝机组，B2 §3.2）。除以 $\eta_{\text{chg}}$ 是因为 $P_{\text{chg}}^{\text{TCES}}[t]$ 是净充入 TCES 的热功率，而抽汽热功率需大于此值以覆盖充热侧换热损失（D1 式 (11)）。

**全年总品位约束经济代价**：

$$C_{\text{grade}}^{\text{total}} = \sum_{t \in \mathcal{T}_{\text{charge}}} p_{\text{elec}}[t] \cdot \beta \cdot \frac{P_{\text{chg}}^{\text{TCES}}[t]}{\eta_{\text{chg}}} \cdot \Delta t \tag{9}$$

其中 $\mathcal{T}_{\text{charge}} = \{t \mid P_{\text{chg}}^{\text{TCES}}[t] > 0\}$ 为充热时段集合，$\Delta t = 1$ h。

### 5.2 CHP 发电-抽汽替代的热力学细节

式 (8) 隐含假设抽汽用于 TCES 充热与抽汽用于 DH 直接供热对发电的影响完全相同——即每 MWh 抽汽的 LP 级发电损失均为 $\beta$ MWh。此假设在抽汽压力相同时严格成立。实践中，CHP 向 DH 供热通常使用 2.5 bar 抽汽（饱和温度 ~127 °C，对应 DH 供水 110–130 °C），而 TCES 充热需要 $\geq 4$ bar 抽汽（饱和温度 ~151 °C，D2 §2.6）。更高的抽汽压力意味着蒸汽在 HP 级膨胀较少（$h_{\text{ext}}$ 更高），LP 级焓降 ($h_{\text{ext}} - h_{\text{cond}}$) 更小，因此 $\beta$ 略低：

$$\beta(p_{\text{ext}}) = \frac{h_{\text{ext}}(p_{\text{ext}}) - h_{\text{cond}}}{h_{\text{ext}}(p_{\text{ext}}) - h_{\text{return}}(p_{\text{ext}})} \cdot \eta_m \eta_g \tag{10}$$

对 $p_{\text{ext}} = 4$ bar（TCES 充热）vs $p_{\text{ext}} = 2.5$ bar（DH 直接供热），以 IAPWS IF-97 状态方程计算得：

| $p_{\text{ext}}$ | $h_{\text{ext}}$ [kJ/kg] | $h_{\text{return}}$ [kJ/kg] | $\beta_{\text{thermal}}$ | $\beta$ (含 $\eta_m \eta_g = 0.93$) |
|:---:|:---:|:---:|:---:|:---:|
| 2.5 bar | ~2950 | ~535 | $681/2415 \approx 0.282$ | **0.262** |
| 4.0 bar | ~3040 | ~605 | $591/2435 \approx 0.243$ | **0.226** |

TCES 充热因需要更高抽汽压力，$\beta$ 从 0.262 降至 0.226——每 MWh 抽汽的发电损失反而更小。但这被充热侧换热损失（$\eta_{\text{chg}} \approx 0.866$）部分抵消——净单位充热量的发电损失为 $\beta / \eta_{\text{chg}} = 0.226 / 0.866 \approx 0.261$ MWh$_e$ / MWh$_{\text{TCES stored}}$，与 DH 直接供热的 $\beta = 0.262$ 几乎持平。

为简化计算，品位-时间图分析采用统一的 $\beta \approx 0.26$（保守取 DH 抽汽的较高值）。若需高精度经济核算，可按实际抽汽压力分别计算 $\beta$ 值。

### 5.3 量级估算与敏感性

以典型场景参数估算全年品位约束总代价：

| 参数 | 值 | 来源 |
|:---|:---|:---|
| TCES 设计容量 | 5000 MWh | 约 10,000 m³ Mg(OH)$_2$ 床层 |
| 年充热总量 | 6000 MWh（含充放损失） | LP 优化结果（典型值） |
| $\beta$（功率损失系数） | 0.26 | B2 §3.2 |
| $\eta_{\text{chg}}$（充热效率） | 0.866 | D2 §5 |
| 平均充热时段电价 | 450 CNY/MWh | 过渡季平段 + 夏季谷段加权平均 |
| 平均释热时段电价 | 800 CNY/MWh | 冬季尖峰/峰段 |

**品位约束年代价**：

$$C_{\text{grade}}^{\text{total}} = 6000 \times 0.26 / 0.866 \times 450 \approx 6000 \times 0.300 \times 450 \approx 810{,}000 \text{ CNY/年}$$

即约 81 万元/年。相对量：

- 占 CHP 年燃料成本的约 0.5–1.5%（200 MW CHP 年耗煤约 30–40 万吨，煤价 800 CNY/t，燃料成本 2.4–3.2 亿元/年）。
- 占 TCES 投资年化成本的约 10–20%（5000 MWh TCES 投资约 3000–5000 万元，年化 8% × 30 年 ≈ 240–400 万元/年）。
- TCES 冬季释热替代尖峰燃气锅炉——若燃气锅炉边际成本为 400 CNY/MWh（含碳价），5000 MWh 释热节省 200 万元/年——品位约束代价（81 万元/年）占节省额的约 40%，净节省约 119 万元/年。

**敏感性分析**：

| 变动因素 | 变动方向 | $C_{\text{grade}}^{\text{total}}$ 变化 | 幅度 |
|:---|:---|:---|:---|
| 电价上涨 20% | 450 → 540 CNY/MWh | +20%（81 → 97 万元） | 线性 |
| $\beta$ 下降至 0.20（抽汽压力 5 bar） | — | −23%（81 → 62 万元） | 近似线性 |
| TCES 容量翻倍至 10000 MWh | — | 若充热也翻倍，+100% | 线性（与充热量成正比） |
| 排放约束收紧使充热推迟至冬季 | 电价 450 → 800 CNY/MWh | +78%（81 → 144 万元） | 非线性——取决于 $\varepsilon$ 约束的具体路径 |

电价敏感性为线性（代价 $\propto p_{\text{elec}}$），但 $\varepsilon$ 约束路径的敏感性更强——若排放约束迫使 TCES 在冬季电价高峰时段充热（而非过渡季低谷），品位代价可能翻倍。这恰好是品位-时间图的价值所在：它使这一调度后果可视化，辅助决策者在排放约束松紧与品位代价之间权衡。

### 5.4 品位约束代价与非 TCES 替代方案的比较

若不部署 TCES，替代方案为：

1. **燃气锅炉尖峰供热**：冬季高峰缺额由燃气锅炉填补。燃气锅炉无品位约束代价（无需因充热而损失发电），但燃料成本高（~400 CNY/MWh 含碳价），且增加碳排放（~0.2 tCO$_2$/MWh）。
2. **增大 CHP 容量**：新增 CHP 容量覆盖冬季高峰，代价为额外投资（~5000 CNY/kW$_h$）和全年更高的最小技术出力（增大夏季弃热）。
3. **增大 PTES 容量**：PTES 替代 TCES 跨季节储热——PTES 的投资成本（~200–400 CNY/m³，D1 参数表）低于 TCES（~3000–5000 CNY/m³ 估计），但 $\sigma = 0.04\%$/h 使跨季节储存效率仅约 20%（D1 §2.6 表）——储存 1 MWh 至供暖季需充入 5 MWh，充热热源需求 5 倍于 TCES。

TCES 的独特价值不在于品位约束代价为零，而在于**以有限的品位约束代价换取大容量跨季节高品位能量平移**——这是其他储热技术无法提供的功能。品位-时间图将这一权衡量化并可视化。

---

## 6. LP 接口与可视化

### 6.1 数据提取函数

从 LP 解（`SolveResult`）和模型输入（`ModelInput`）中提取品位-时间图所需的全部时间序列数据：

```python
from dataclasses import dataclass
from typing import Optional
import numpy as np

@dataclass
class TCESGradeTimeData:
    """TCES 品位-时间图数据结构。
    
    Attributes:
        t: 时间步索引，0..T
        soc: SOC[t] 时间序列，长度 T+1
        charge_energy: 逐时充热量 [MWh]，长度 T（仅 TCES 充热时段非零）
        discharge_energy: 逐时释热量 [MWh]，长度 T
        chp_surplus: CHP 盈余功率 [MW]（充热可行窗口内），长度 T
        grade_cost: 逐时品位约束经济代价 [CNY]，长度 T
        tces_charge_window: 充热可行窗口示性，长度 T
        total_grade_cost: 全年总品位约束经济代价 [CNY]
        total_charge_energy: 全年总充热量 [MWh]
        total_discharge_energy: 全年总释热量 [MWh]
        eta_rt_actual: 实际往返效率 (total_discharge / total_charge)
    """
    t: np.ndarray
    soc: np.ndarray
    charge_energy: np.ndarray
    discharge_energy: np.ndarray
    chp_surplus: np.ndarray
    grade_cost: np.ndarray
    tces_charge_window: np.ndarray
    total_grade_cost: float
    total_charge_energy: float
    total_discharge_energy: float
    eta_rt_actual: float


def compute_tces_grade_time_data(
    solve_result,      # SolveResult: LP 解的数据类
    model_input,        # ModelInput: 模型输入（含电价、技术参数）
    chp_idx: int = 0,   # CHP 机组在热源列表中的索引
) -> TCESGradeTimeData:
    """从 LP 解提取 TCES 品位-时间图数据。
    
    提取 SOC、充放热功率、CHP 出力、电价等时间序列，
    构造品位带分配、CHP 盈余和品位约束经济代价。
    
    Args:
        solve_result: 操作 LP 的 SolveResult，含完整的 T 时段解
        model_input: 对应的 ModelInput，含电价时间序列和技术参数
        chp_idx: CHP 热源在 model_input.sources 中的索引
    
    Returns:
        TCESGradeTimeData: 品位-时间图所需的全部数组和统计量
    """
    T = solve_result.num_timesteps
    dt = model_input.dt  # 时间步长 [h]，通常 1.0
    
    # 提取 LP 解的时间序列
    soc = solve_result.storage_soc["TCES"]           # [0..T]
    P_chg = solve_result.storage_charge["TCES"]      # [1..T]
    P_dis = solve_result.storage_discharge["TCES"]   # [1..T]
    P_h_chp = solve_result.source_heat_output[chp_idx]  # [1..T]
    p_elec = model_input.electricity_price             # [1..T]
    
    # 技术参数
    E_max = model_input.storage_capacity["TCES"]       # MWh
    eta_chg = model_input.storage_eta_chg["TCES"]
    beta = model_input.chp_power_loss_coeff[chp_idx]   # B2 功率损失系数
    P_h_max_chp = model_input.chp_max_heat_output[chp_idx]
    T_charge = 150.0  # °C, TCES 充热阈值 (D2 §2.3)
    
    # 确定充热可行窗口
    high_grade_sources = [
        i for i, src in enumerate(model_input.sources)
        if src.T_max >= T_charge
    ]
    tces_charge_window = np.zeros(T, dtype=bool)
    for i in high_grade_sources:
        tces_charge_window |= (solve_result.source_heat_output[i] > 0)
    
    # 初始化输出数组
    charge_energy = np.zeros(T)
    discharge_energy = np.zeros(T)
    chp_surplus = np.zeros(T)
    grade_cost = np.zeros(T)
    
    for t in range(T):
        # CHP 盈余
        chp_surplus[t] = tces_charge_window[t] * max(0, P_h_max_chp - P_h_chp[t])
        
        # SOC 变化
        delta_soc = soc[t+1] - soc[t]
        
        if delta_soc > 0:
            # 净充热 → 高品位带 (TCES 充热必为高品位)
            charge_energy[t] = delta_soc * E_max
            # 品位约束经济代价（式 7–8）
            grade_cost[t] = p_elec[t] * beta * charge_energy[t] / eta_chg
        
        elif delta_soc < 0:
            # 净释热 → 高品位带 (~100°C)
            discharge_energy[t] = -delta_soc * E_max
    
    total_charge = charge_energy.sum()
    total_discharge = discharge_energy.sum()
    
    return TCESGradeTimeData(
        t=np.arange(T + 1),
        soc=soc,
        charge_energy=charge_energy,
        discharge_energy=discharge_energy,
        chp_surplus=chp_surplus,
        grade_cost=grade_cost,
        tces_charge_window=tces_charge_window,
        total_grade_cost=grade_cost.sum(),
        total_charge_energy=total_charge,
        total_discharge_energy=total_discharge,
        eta_rt_actual=total_discharge / total_charge if total_charge > 0 else 0.0,
    )
```

### 6.2 matplotlib 可视化

```python
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
from matplotlib.ticker import FuncFormatter


def plot_grade_time_diagram(
    data: TCESGradeTimeData,
    figsize: tuple = (16, 8),
    save_path: Optional[str] = None,
):
    """绘制 TCES 品位-时间图。
    
    生成由三个子图组成的复合图：
    (a) 上层：CHP 盈余功率 + 充热可行窗口指示
    (b) 中层：TCES SOC 曲线 + 充/释热事件堆叠面积
    (c) 下层：逐时品位约束经济代价
    
    Args:
        data: compute_tces_grade_time_data 的输出
        figsize: 图尺寸 (width, height) in inches
        save_path: 若提供，保存 SVG + PNG 至该路径
    """
    T = len(data.charge_energy)
    t_hours = np.arange(T)
    time_labels = _generate_time_labels(T)  # 转换为日期标注
    
    fig, (ax1, ax2, ax3) = plt.subplots(
        3, 1, figsize=figsize,
        gridspec_kw={'height_ratios': [1, 2, 1]},
        sharex=True
    )
    
    # ---- 上层：CHP 盈余 + 充热可行窗口 ----
    ax1.fill_between(
        t_hours, 0, data.chp_surplus,
        where=data.tces_charge_window,
        color='darkorange', alpha=0.3,
        label='TCES 充热可行窗口内 CHP 盈余'
    )
    ax1.fill_between(
        t_hours, 0, data.chp_surplus,
        where=~data.tces_charge_window,
        color='lightgray', alpha=0.2,
        label='无高温热源可用（充热不可行）'
    )
    ax1.set_ylabel('CHP 盈余功率 [MW]', fontsize=11)
    ax1.legend(loc='upper right', fontsize=9, framealpha=0.8)
    ax1.set_ylim(0, None)
    
    # ---- 中层：SOC 曲线 + 充/释热堆叠面积 ----
    # 充热柱（橙色，正方向）
    ax2.bar(
        t_hours, data.charge_energy, width=1.0,
        color='darkorange', alpha=0.7,
        label='TCES 充热（高品位，$\\geq$150 °C）'
    )
    # 释热柱（蓝色，负方向）
    ax2.bar(
        t_hours, -data.discharge_energy, width=1.0,
        color='steelblue', alpha=0.7,
        label='TCES 释热（高品位，~100 °C）'
    )
    
    # SOC 曲线（双纵轴）
    ax2b = ax2.twinx()
    ax2b.plot(
        t_hours, data.soc[1:] * 100, 'k-', linewidth=1.5,
        label='SOC [%]'
    )
    ax2b.set_ylabel('SOC [%]', fontsize=11)
    ax2b.set_ylim(0, 105)
    ax2b.legend(loc='upper left', fontsize=9)
    
    ax2.set_ylabel('充/释热量 [MWh/h]', fontsize=11)
    ax2.legend(loc='upper right', fontsize=9, framealpha=0.8)
    ax2.axhline(y=0, color='gray', linewidth=0.5, linestyle='--')
    
    # 品位带背景标注
    ax2.text(0.02, 0.95, '高品位带\n($\\geq$100 °C)',
             transform=ax2.transAxes, fontsize=9,
             verticalalignment='top', color='darkorange')
    
    # ---- 下层：品位约束经济代价 ----
    ax3.fill_between(
        t_hours, 0, data.grade_cost,
        color='crimson', alpha=0.5,
        label='逐时品位约束代价'
    )
    ax3.set_ylabel('品位约束代价 [CNY/h]', fontsize=11)
    ax3.set_xlabel('时间', fontsize=11)
    ax3.legend(loc='upper right', fontsize=9)
    
    # 标注总代价
    ax3.text(
        0.98, 0.95,
        f'全年总品位约束代价:\n{data.total_grade_cost:,.0f} CNY '
        f'({data.total_grade_cost / 1e4:.1f} 万元)',
        transform=ax3.transAxes, fontsize=10,
        verticalalignment='top', horizontalalignment='right',
        bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8)
    )
    
    # SOC 积分统计标注在中层
    ax2.text(
        0.98, 0.05,
        f'总充热: {data.total_charge_energy:,.0f} MWh\n'
        f'总释热: {data.total_discharge_energy:,.0f} MWh\n'
        f'实际 RTE: {data.eta_rt_actual:.2%}',
        transform=ax2.transAxes, fontsize=9,
        verticalalignment='bottom', horizontalalignment='right',
        bbox=dict(boxstyle='round', facecolor='lightcyan', alpha=0.8)
    )
    
    fig.suptitle(
        'TCES 品位-时间图 —— 高品位跨季节能量平移',
        fontsize=13, fontweight='bold', y=0.98
    )
    fig.tight_layout()
    
    if save_path:
        fig.savefig(f'{save_path}.svg', dpi=300, bbox_inches='tight')
        fig.savefig(f'{save_path}.png', dpi=300, bbox_inches='tight')
    
    return fig
```

### 6.3 与投资 LP 的接口

品位-时间图依赖操作 LP 的时序解（全季 3624 h），而非投资 LP 的典型日解（144–576 h）。原因：TCES 的跨季节充放模式——夏季充、冬季放——在典型日（24 h 循环）内不可见；必须求解完整的年度时序 LP 才能获取充放事件在季节间的分布。

投资 LP 提供 TCES 容量（$E_{\max}$）和 CHP 容量（$P_{h,\max}^{\text{CHP}}$）——这些容量参数输入操作 LP，操作 LP 生成品位-时间图所需的时序解。这是两阶段分解的标准流程（#03）：投资 LP 决定容量配置，操作 LP 验证可调度性并生成时序分析数据。

---

## 7. 参考文献

1. **推导 D2** — 热化学储热：反应热力学与品位约束。`docs/derivations/physics/D2-thermochemical-storage.md`。
   - TCES 充热阈值 $T_{\text{charge}} \approx 150$ °C 的 Clausius-Clapeyron 推导、高品位充能约束 $P_{\text{chg}}^{\text{TCES}}[t] \leq \sum_{i \in \mathcal{I}_{\text{high-grade}}} P_{\text{out}}[i,t]$ 的物理来源、以及技术参数表（$\Delta H^\circ = 81$ kJ/mol，$\rho_E \approx 500$ kWh/m³，$\sigma \approx 0.01\%$/h）。

2. **推导 D1** — 储热能量平衡：双节点分层与四类储热统一框架。`docs/derivations/physics/D1-storage-energy-balance.md`。
   - SOC 递推方程 $\mathrm{SOC}[t+1] = \mathrm{SOC}[t] \cdot (1 - \sigma \Delta t) + (\eta_{\text{chg}} P_{\text{chg}} - P_{\text{dis}} / \eta_{\text{dis}}) \Delta t / (E_{\max} - E_{\min})$、四类储热参数表、以及 TCES 在统一框架中的参数差异。

3. **推导 B2** — CHP 热电可行域。`docs/derivations/physics/B2-chp-feasible-region.md`。
   - 功率损失系数 $\beta$ 的推导（式 (4)，$\beta \approx 0.26$）、抽凝线 $P_e \leq P_{e,\max} - \beta P_h$、以及最大供热出力 $P_{h,\max}$ 的物理含义（全抽汽工况，B2 顶点 B）。

4. **推导 07** — 供温可行性驱动的自动㶲级联。`docs/derivations/algorithm/07-exergy-grade-dynamics.md`。
   - 供温曲线 $T_{\text{supply}}(t)$ 与各级热源温度上限决定热源入网窗口。TCES 的高品位充能约束是此级联框架在储热侧的极端延伸——低温热源连充能都不可。

5. **推导 02** — ε-约束法非凸 Pareto 前沿可达性证明。`docs/derivations/algorithm/02-epsilon-constraint-pareto.md`。
   - ε-约束法遍历排放上限时，品位约束的硬性保证每个 $\varepsilon_k$ 下的解不包含物理不可行的 TCES 充热事件。品位-时间图在每个 $\varepsilon_k$ 下独立生成，展示排放约束路径对品位代价的影响。

6. **N'Tsoukpoe, K. E., Schmidt, T., Rammelberg, H. U., Watts, B. A., & Ruck, W. K. L.** (2014). A systematic multi-step screening of numerous salt hydrates for low temperature thermochemical energy storage. *Applied Energy*, 124, 1–16.
   - Mg(OH)$_2$/MgO 热力学参数（$\Delta H^\circ = 81$ kJ/mol，$\Delta S^\circ = 133$ J/(mol$\cdot$K)）的实验来源。支撑 $T_{\text{charge}} \approx 150$ °C 的工程可行下限。

7. **Gaeini, M., Saris, B., Zondag, H. A., & Rindt, C. C. M.** (2018). Effect of kinetics on the thermal performance of a sorption heat storage reactor. *Applied Thermal Engineering*, 140, 462–471.
   - 欧洲 REACT 项目 Mg(OH)$_2$/MgO 反应器 10 kW 级示范数据。支撑 $C_{\text{rate}} = 0.10$ h$^{-1}$ 和 $\tau_{\text{reaction}} \approx 10$–$30$ min 的动力学参数。

8. **Zhou, Z., et al.** (2026). Performance enhancement strategies for magnesium oxide water based thermochemical energy storage. *Renewable and Sustainable Energy Reviews*, 117161.
   - MgO/Mg(OH)$_2$ 热化学储热增强策略综述（2026）——对 D2 全部性能声称的交叉验证。

9. **CJJ 28-2014** — 城镇供热管网工程设计规范。中华人民共和国住房和城乡建设部。
   - DH 一次网设计供水温度 110–130 °C（第 5.1.3 条）。TCES 释热温度 ~100 °C（D2 §2.4）与一次网供水温度的匹配依据。

10. **Mavrotas, G.** (2009). Effective implementation of the ε-constraint method in multi-objective mathematical programming problems. *Applied Mathematics and Computation*, 213(2), 455–465.
    - 增广 ε-约束法的算法实现——为品位-时间图在多个 $\varepsilon_k$ 下的并行生成提供方法基础。

---

*本推导（算法 #30）将 D2 的高品位充能约束从 LP 约束形式转化为时空可视化——品位-时间图。它与推导 D1（储热 SOC 动态）、D2（TCES 热力学）、B2（CHP 热电替代）、07（㶲级联）和 02（ε-约束 Pareto）构成完整的推导引用链。在竞赛报告中，品位-时间图作为 §4.3「TCES 跨季节高品位能量转移分析」的核心图示出现。*
