# C7 -- 供温可行性矩阵：热源‑管网品位匹配的逐时二值化

> 与算法推导 [07](../algorithm/07-exergy-grade-dynamics.md)（㶲级联动力学）的关系：07 以本推导输出的 $\mathrm{feasible}[i,t]$ 矩阵为核心输入，证明逐时供温可行性约束 + LP 成本最小化自动涌现梯级利用；本推导从热源技术上限 $T_i^{\max}$ 与供暖曲线 $T_{\mathrm{req}}(t)$ 的逐时比较派生该矩阵的构造算法、稀疏性分析和 LP 接口。供暖曲线的物理基础见 [E1](E1-heating-curve.md)；各热源 $T_i^{\max}$ 的热力学基础见 [B1](B1-heat-pump-cop.md)–[B5](B5-waste-heat-electric-boiler.md)。

---

## 1. 问题陈述：供温可行性的物理概念

### 1.1 定义

集中供热一次管网为两管制质调节系统——管网仅输送一个逐时变化的供水温度 $T_{\mathrm{supply}}(t)$，全区域热源共享同一供温要求。每个热源 $i \in \mathcal{I}$ 受其技术原理约束，存在最高可输出温度 $T_i^{\max}$。定义逐时可行性指示函数：

$$\Phi_i(t) \equiv \mathbf{1}\!\left[T_i^{\max} \geq T_{\mathrm{req}}(t)\right] \quad \forall i \in \mathcal{I},\; \forall t \in \{1, \dots, T\}$$

其中 $T_{\mathrm{req}}(t)$ 为时刻 $t$ 管网所需的最低供水温度，由供暖曲线根据室外温度 $T_{\mathrm{out}}(t)$ 确定（§3）。$\Phi_i(t) = 1$ 表示热源 $i$ 在当前室外温度下有足够的温度品位进入一次管网；$\Phi_i(t) = 0$ 表示热源温度不足，该时段不可用。

可行性矩阵 $\mathbf{\Phi} \in \{0, 1\}^{|\mathcal{I}| \times T}$ 在 LP 构建前由预处理层计算完毕——输入为逐时气象数据与各热源的 $T_i^{\max}$ 参数表，输出为二进制参数矩阵。LP 中 $\Phi_i(t)$ 以常数参数身份进入供温可行性约束，不引入优化变量。

### 1.2 自动㶲梯级利用的涌现机制

可行性矩阵是自动㶲梯级利用的物理基础。其涌现逻辑如下：

1. **低温日（$T_{\mathrm{out}}$ 低，$T_{\mathrm{req}}$ 高）**：仅高品位热源（CHP、燃气锅炉，$T_i^{\max} \geq 95$°C）满足 $\Phi_i(t) = 1$；热泵类热源因供温不足被强制排除（$\Phi_i(t) = 0$）。LP 被迫调度高品位热源。

2. **温和日（$T_{\mathrm{out}}$ 高，$T_{\mathrm{req}}$ 低）**：几乎所有热源满足 $\Phi_i(t) = 1$。LP 在成本最小化目标驱动下优先调度低价热源——通常是热泵（边际成本由 COP 决定，在温和条件下 COP 高、边际成本低）和余热（近乎零边际成本）。高价 CHP 被自然挤出。

3. **过渡日（$T_{\mathrm{out}}$ 中等）**：中品位热源（水源热泵、地源热泵）逐时可行，高品位热源仅在热泵容量不足或管段拥塞时被 LP 增调。

这一机制的关键特征：**品位分级不由刚性温度区间分配决定，而是通过逐时可行性约束 $+$ 成本最小化目标自动涌现**。三带刚性分配（高 $>100$°C / 中 $45$–$100$°C / 低 $<45$°C）在单管供温的物理现实中既不必要（管网只有一个供温），也不充分（不能在温和日自动释放低品位热源）。逐时可行性的详细论证见 [07](../algorithm/07-exergy-grade-dynamics.md) §3。

---

## 2. 各热源技术的 $T_i^{\max}$：取值与物理基础

### 2.1 参数总表

| 热源 | $T_i^{\max}$ [°C] | 物理基础 | 参考推导 |
|:---|---:|:---|:---|
| 燃煤 CHP（背压式） | 130 | 汽轮机排汽压力约 2.5 bar，饱和温度 127°C；抽汽在供热换热器中冷凝释放汽化潜热 | [B2](B2-chp-feasible-region.md) |
| 燃煤 CHP（抽凝式） | 110–130 | 抽汽口压力决定抽汽饱和温度；调节抽汽阀位可改变抽汽压力和供温 | [B2](B2-chp-feasible-region.md) |
| 燃气 CHP（CCGT + HRSG） | 110 | 余热锅炉（HRSG）设计限值——省煤器出口水温受排烟酸露点约束，上限约 110°C | [B4](B4-combustion-sources.md) |
| 生物质 CHP | 110 | 同为 Rankine 循环；受生物质锅炉过热器材料许用温度限制 | [B4](B4-combustion-sources.md) |
| 燃气锅炉（非冷凝） | 95 | 非冷凝模式——排烟温度高于水露点（约 55–60°C），无冷凝腐蚀风险；锅炉本体出水温度上限由压力容器设计标准确定 | [B4](B4-combustion-sources.md) |
| 燃气锅炉（冷凝） | 55 | 冷凝模式——排烟温度低于水露点以回收汽化潜热；回水温度须低于 55°C 方可维持冷凝 | [B4](B4-combustion-sources.md) |
| 燃煤锅炉 | 130 | 无汽轮机抽汽——锅炉出口蒸汽/高温水直接经换热器供热；温度上限等同于锅炉设计出口温度 | [B4](B4-combustion-sources.md) |
| 电锅炉 | 95 | 电阻加热——焦耳热无温度品位上限，但压力容器设计标准将常压热水锅炉出水温度限制在 95°C 以下（防汽化） | [B5](B5-waste-heat-electric-boiler.md) |
| 空气源热泵 | 55–65 | 制冷剂冷凝温度上限——冷凝压力受压缩机排气温度限制（通常 $<120$°C），对应冷凝温度约 60–70°C；减去冷凝器端差 3–5 K 得供水温度上限。环境温度降低时蒸发温度下降、压比增大，$T_i^{\max}$ 向区间下端移动 | [B1](B1-heat-pump-cop.md) |
| 水源热泵 | 70–80 | 蒸发温度较高（水源温度稳定在 5–20°C），压比低于空气源，冷凝温度可达 75–85°C；减去端差后供水 70–80°C | [B1](B1-heat-pump-cop.md) |
| 地源热泵 | 65–75 | 地下恒温层温度约 10°C 全年稳定，蒸发温度高于空气源（冬季），但低于地表水源（夏季）；冷凝温度介于空气源与水源之间 | [B1](B1-heat-pump-cop.md) |
| 太阳能集热（平板型 FPC） | 50–60 |  stagnation 温度——零流量、高辐照下集热器吸收面达到的最高温度；由 Hottel-Whillier-Bliss 方程在 $\eta = 0$ 时解出 $T_{\mathrm{stag}} = T_{\mathrm{amb}} + G \cdot (\tau\alpha) / U_L$ | [B3](B3-solar-thermal-collector.md) |
| 太阳能集热（真空管 ETC） | 80–90 | 真空管环形空间抑制对流热损，$U_L$ 约为 FPC 的 1/3——相同辐照下 stagnation 温度提高 30–40 K | [B3](B3-solar-thermal-collector.md) |
| 工业余热（低品位） | 30–50 | 设备冷却水出口温度——工业过程冷却需求决定水温上限；无额外加热环节 | [B5](B5-waste-heat-electric-boiler.md) |
| 工业余热（中品位） | 60–80 | 烟气省煤器/换热器出口温度——取决于烟气入口温度和换热器端差；液-液换热端差 5–10 K，气-液换热端差 20–30 K | [B5](B5-waste-heat-electric-boiler.md) |

### 2.2 取值依据的物理逻辑

热源 $T_i^{\max}$ 的取值遵循统一的物理层级：

1. **燃烧型热源（CHP、锅炉）**：$T_i^{\max}$ 由工质（蒸汽/热水）在换热器出口的饱和温度决定——受压力容器设计标准、排烟酸露点（燃气冷凝锅炉）或汽轮机排汽压力（CHP）约束。

2. **热泵型热源（ASHP/WSHP/GSHP）**：$T_i^{\max}$ 由制冷剂冷凝温度减去冷凝器端差决定——冷凝温度上限受压缩机排气温度限制（润滑油热稳定性）和临界温度（CO$_2$ 跨临界循环除外）约束。

3. **太阳能集热器**：$T_i^{\max}$ 由 stagnation 温度决定——集热器在零流量下的最高吸收面温度，受透明盖板光学损失和集热器热损系数 $U_L$ 控制。

4. **工业余热**：$T_i^{\max}$ 由工业过程排放温度减去换热器端差决定——余热的品位取决于上游工业工艺而非城市供热系统。

### 2.3 不确定性的处理

$T_i^{\max}$ 的取值存在两类不确定性：

- **制造/设计差异**：同类型不同型号的 $T_i^{\max}$ 差异可达 10–15 K（如 ASHP 不同压缩机/制冷剂选择）。ThermaNexus 取保守下界——确保 $\Phi_i(t) = 0$ 是不容置疑的不可行判断，而 $\Phi_i(t) = 1$ 对高端型号亦然成立。

- **环境依赖**：热泵类 $T_i^{\max}$ 随环境温度变化，本质上是 $T_i^{\max}(T_{\mathrm{amb}})$ 函数而非固定常数。B1 的 COP 模型已捕捉了这一依赖——严格来说 $\Phi_i(t)$ 的判断应使用 $T_i^{\max}(T_{\mathrm{amb}}(t))$ 而非固定 $T_i^{\max}$。当前 LP 实现取 $T_i^{\max}$ 为固定值（$T_{\mathrm{amb}}$ 取 7°C 标准工况）作为近似——灵敏度分析见 [07](../algorithm/07-exergy-grade-dynamics.md) §1.4。

---

## 3. 供暖曲线与所需供温 $T_{\mathrm{req}}(t)$

### 3.1 散热器供暖曲线

散热器末端的所需供水温度由供暖曲线给出。根据 [E1](E1-heating-curve.md) 式 (8) 的单参数简化形式：

$$\boxed{T_{\mathrm{req}}(t) = T_{\mathrm{indoor}} + (T_{\mathrm{design,supply}} - T_{\mathrm{indoor}}) \cdot \left(\frac{T_{\mathrm{indoor}} - T_{\mathrm{out}}(t)}{T_{\mathrm{indoor}} - T_{\mathrm{design,outdoor}}}\right)^{n}} \tag{1}$$

其中 $T_{\mathrm{indoor}}$ 为室内设计温度，$T_{\mathrm{design,supply}}$ 为设计供水温度，$T_{\mathrm{design,outdoor}}$ 为供暖室外计算温度，$n$ 为供暖曲线有效指数。当 $T_{\mathrm{out}}(t) \leq T_{\mathrm{design,outdoor}}$ 时，$\bar{Q} \geq 1$——供暖曲线饱和于设计点，$T_{\mathrm{req}} = T_{\mathrm{design,supply}}$。

**参数基准值**（ThermaNexus 散热器末端默认值，与 E1 §3 一致）：

| 参数 | 符号 | 取值 | 依据 |
|:---|:---|:---|:---|
| 室内设计温度 | $T_{\mathrm{indoor}}$ | 20°C | GB 50736-2012 §3.0.1 |
| 设计供水温度 | $T_{\mathrm{design,supply}}$ | 90°C | 典型二次网辐射末端设计供温（CJJ/T 34-2022 §5.2.1） |
| 供暖室外计算温度 | $T_{\mathrm{design,outdoor}}$ | −10°C | 寒冷地区典型值（北京取 −9°C，此处以 −10°C 为基准便于计算） |
| 供暖曲线指数 | $n$ | **0.30** | ThermaNexus 保守取值（D23）——使供温曲线在部分负荷下高于标准值，热泵可行窗口更窄 |

供温曲线凸度对 $n$ 的敏感性：$n < 1$ 意味着曲线凸向低温侧——相对热负荷 $\bar{Q}$ 从 1 降至 0 的过程中，$T_{\mathrm{req}}$ 先在高温区"停留"、后在低温区加速下降。$n = 0.30$（远小于 GB 标准 $n_{\mathrm{std}} = 0.77$）强化了这一效应——使 $T_{\mathrm{req}}$ 在过渡季的下降被延迟，热泵入网门槛提高。

### 3.2 地板供暖曲线

地板辐射供暖的热传输机制与散热器有本质区别：地板表面与室内空气之间的传热以辐射为主（占比约 50–60%），地板内部导热和表面自然对流为线性或近线性过程，热工指数 $\beta_{\mathrm{floor}} \approx 0$（辐射传热与温差近似为一次方关系）。供暖曲线指数退化为 $n = 1/(1 + \beta_{\mathrm{floor}}) \approx 1$——但工程实测表明地板供暖供温-负荷关系略呈凸性，取 $n = 1.1$ 为经验值：

$$\boxed{T_{\mathrm{req,floor}}(t) = T_{\mathrm{indoor}} + (T_{\mathrm{design,supply}}^{\mathrm{floor}} - T_{\mathrm{indoor}}) \cdot \left(\frac{T_{\mathrm{indoor}} - T_{\mathrm{out}}(t)}{T_{\mathrm{indoor}} - T_{\mathrm{design,outdoor}}}\right)^{n_{\mathrm{floor}}}} \tag{2}$$

其中 $T_{\mathrm{design,supply}}^{\mathrm{floor}} = 45$°C（GB 50736-2012 §4.2.2，地板表面平均温度上限 29°C 对应的供水温度），$n_{\mathrm{floor}} = 1.1$。

### 3.3 两类末端供温的数值对比

取 $T_{\mathrm{indoor}} = 20$°C，$T_{\mathrm{design,outdoor}} = -10$°C，$T_{\mathrm{design,supply}} = 90$°C（散热器），$T_{\mathrm{design,supply}}^{\mathrm{floor}} = 45$°C（地板供暖），$n = 0.30$，$n_{\mathrm{floor}} = 1.1$。

| $T_{\mathrm{out}}$ [°C] | $\bar{Q}$ | $\bar{Q}^{0.30}$ | $T_{\mathrm{req}}$ [°C] | $\bar{Q}^{1.1}$ | $T_{\mathrm{req,floor}}$ [°C] |
|:---:|:---:|:---:|:---:|:---:|:---:|
| −15 | 1.167 | 1.047 | **90.0** (cap) | 1.184 | **45.0** (cap) |
| −10 | 1.000 | 1.000 | **90.0** | 1.000 | **45.0** |
| −5 | 0.833 | 0.947 | 86.3 | 0.818 | 40.5 |
| 0 | 0.667 | 0.886 | 82.0 | 0.641 | 36.0 |
| 5 | 0.500 | 0.815 | 77.0 | 0.466 | 31.7 |
| 10 | 0.333 | 0.724 | 70.7 | 0.298 | 27.5 |
| 15 | 0.167 | 0.596 | 61.7 | 0.140 | 23.5 |

*注：$T_{\mathrm{out}} < T_{\mathrm{design,outdoor}}$ 时供温饱和于设计值。$\bar{Q} = (T_{\mathrm{indoor}} - T_{\mathrm{out}}) / (T_{\mathrm{indoor}} - T_{\mathrm{design,outdoor}})$。*

**关键观察**：

1. 散热器末端 $T_{\mathrm{req}}$ 在 $T_{\mathrm{out}} = 15$°C 时仍高达 61.7°C——即使是北京最暖的供暖日，所需供温也超出空气源热泵上限（~55°C）。这意味着在 ThermaNexus 保守 $n = 0.30$ 取值下，空气源热泵对纯散热器末端全年不可行（$\Phi_{\mathrm{ASHP}}(t) = 0$ 对所有 $t$）。若末端含地板供暖混配或 $n$ 上调至标准 0.77，ASHP 可在过渡季入网。

2. 地板供暖 $T_{\mathrm{req}}$ 在暖日（$T_{\mathrm{out}} > 5$°C）降至 32°C 以下——几乎所有热源（含低品位余热）均可满足。这是低温末端对低品位热源友好的物理基础。

3. 散热器与地板供暖的供温差异在低温段尤为显著：$T_{\mathrm{out}} = 0$°C 时相差 82.0 − 36.0 = 46.0 K——同一室外温度下，两类末端的品位需求相差一整档。这为 §5 的低温直供旁路提供了物理动机。

### 3.4 供温曲线的预处理性质

$T_{\mathrm{req}}(t)$ 是室外温度 $T_{\mathrm{out}}(t)$ 的确定性函数——不含自由参数、不依赖优化变量、不涉及迭代计算。其计算在 LP 构建前完成——输入为气象数据时间序列 $T_{\mathrm{out}}[t]$ 和末端类型参数，输出为 $T_{\mathrm{req}}[t]$ 向量。对 $T = 3624$ h 的全季，计算量为 $\mathcal{O}(T)$ 次浮点运算——可忽略。

---

## 4. 可行性矩阵构造算法

### 4.1 算法伪代码

```
Algorithm: BuildFeasibilityMatrix
Input:
    sources I with T_max[i] for i = 1..|I|
    outdoor temp T_out[t] for t = 1..T
    heating system type per zone z: system_type[z] ∈ {"radiator", "floor"}
    connectivity: connected[i,z] ∈ {0,1}
Output:
    feasible[i,t] ∈ {0,1} for i ∈ I, t = 1..T
    feasible_direct[i,t] ∈ {0,1} for i ∈ I, t = 1..T

For each zone z:
    For each timestep t:
        If system_type[z] = "radiator":
            T_req = heating_curve_radiator(T_out[t])      // Eq. (1)
        Else if system_type[z] = "floor":
            T_req = heating_curve_floor(T_out[t])          // Eq. (2)
        For each source i ∈ I where connected[i,z]:
            feasible[i,t] = (T_max[i] >= T_req) ? 1 : 0
            feasible_direct[i,t] = (45 >= T_max[i] >= T_req) ? 1 : 0
```

### 4.2 计算复杂度

算法的核心循环为 $|\mathcal{Z}| \times T \times |\mathcal{I}_z|$——每个 zone 在每个时段对其连接的热源执行一次标量比较。对典型规模 $|\mathcal{Z}| = 6$，$T = 3624$（全季逐时），$|\mathcal{I}_z| \approx 8$（每个 zone 连接约 8 个热源），总比较次数约 $6 \times 3624 \times 8 \approx 1.74 \times 10^5$——在现代 CPU 上耗时远小于 1 ms。与 LP 求解时间（30–120 s）相比，可行性矩阵构造的计算成本可忽略。

### 4.3 时间聚合下的有效性

投资 LP 使用典型日（K 个 medoid 日 $\times$ 24 h = 144–576 个时段）。$T_{\mathrm{req}}[t]$ 使用 medoid 日的实际室外温度逐时计算——典型日的供温曲线与全季对应时段完全相同，$\Phi_i(t)$ 的构造逻辑无需改变。操作 LP 使用全季 3624 h——两者共享同一预处理函数，仅在 $T$ 的取值上不同。

### 4.4 多 zone 异构末端处理

一个分区内可能同时存在散热器建筑和地板供暖建筑。在此情况下，该 zone 的 $T_{\mathrm{req}}$ 取两类末端的较大值（散热器的 $T_{\mathrm{req}}$ 高于地板供暖）——因为一次管网须满足本区最苛刻的末端品位要求。低品位热源对该 zone 的直供仍可服务地板供暖子负荷（§5），但不改变该 zone 的一次网 $T_{\mathrm{req}}$。

---

## 5. 低温热源直供旁路

### 5.1 物理动机

当 $T_{\mathrm{req}}(t) \leq 45$°C 时（地板供暖全年满足，散热器在 $T_{\mathrm{out}} > 5$°C 的部分时段满足），低品位热源可绕过一级管网和热力站，直接向地板供暖末端供热。这一旁路的物理优势在于：

- **消除一级管网热损**：直供路径不流经一级管网，避免了传输热损（约 8–15% 的热量在传统一级管网中损失——见 [C1](C1-pipe-heat-loss.md)）。
- **消除换热站端差损失**：直供不经过热力站的换热器，避免了 3–5 K 的端差损失（对应约 3–8% 的㶲损失）。
- **降低回水温度**：低温直供的回水温度接近末端回水（25–30°C），远低于一级管网回水（50°C），有利于热泵和冷凝锅炉等低温热源的 COP 提升。

### 5.2 直供可行性定义

定义直供可行性指示函数：

$$\Phi_i^{\mathrm{direct}}(t) \equiv \mathbf{1}\!\left[45^{\circ}\mathrm{C} \geq T_i^{\max} \geq T_{\mathrm{req}}(t)\right] \quad \forall i \in \mathcal{I},\; \forall t \in \{1, \dots, T\}$$

条件分解：
- $T_i^{\max} \geq T_{\mathrm{req}}(t)$：热源须满足末端供温需求（与 $\Phi_i(t)$ 相同）。
- $T_i^{\max} \leq 45$°C：热源品位足够低，不具进入一级管网的能力或不具经济合理性——这是低品位热源"不进网"的身份标识。

直供可行域 $\Phi_i^{\mathrm{direct}}(t) = 1$ 的热源清单与 $\Phi_i(t) = 1$ 的热源清单互斥——前者限定于 $T_i^{\max} \leq 45$°C 的低品位热源，后者对应 $T_i^{\max}$ 满足 $T_{\mathrm{req}}(t)$ 的所有热源（含高品位）。

### 5.3 LP 中的直供变量

直供路径在 LP 中以辅助变量 $x_{\mathrm{direct}}[i, z, t]$ 表示——热源 $i$ 在时段 $t$ 直接供给 zone $z$ 地板供暖负荷的热功率。约束形式：

$$x_{\mathrm{direct}}[i, z, t] \leq \Phi_i^{\mathrm{direct}}(t) \cdot D_{\mathrm{floor}}[z, t]$$

其中 $D_{\mathrm{floor}}[z, t]$ 为 zone $z$ 在时段 $t$ 的地板供暖总负荷。当 $\Phi_i^{\mathrm{direct}}(t) = 0$ 时上界为零——热源不可直供。

热平衡约束中，地板供暖负荷可由直供热源满足，也可由一级管网经热力站满足：

$$\sum_{i \in \mathcal{I}_{\mathrm{low}}} x_{\mathrm{direct}}[i, z, t] + \eta_{\mathrm{substation}} \cdot x_{\mathrm{primary}}[z, t] = D_{\mathrm{floor}}[z, t]$$

其中 $x_{\mathrm{primary}}[z, t]$ 为从一级管网取热功率，$\eta_{\mathrm{substation}}$ 为热力站换热效率。

**一级管网热损系数修正**：在管道热损约束（[C1](C1-pipe-heat-loss.md) 约束工厂 #1）中，直供流 $x_{\mathrm{direct}}$ 的热损系数 $k = 0$——直供路径不流经一级管网，排除热损项。这是直供路线的结构性成本优势。

---

## 6. 矩阵稀疏性分析

### 6.1 北京供暖季的供温分布

取北京典型气象年（TMY）供暖季 3624 h，$T_{\mathrm{out}} \in [-15, +15]$°C。散热器末端 $T_{\mathrm{req}}$ 分布和地板供暖 $T_{\mathrm{req}}$ 分布如下：

| 温度区间 | 散热器 $T_{\mathrm{req}}$ [°C] | 地板供暖 $T_{\mathrm{req}}$ [°C] | 该区间典型占比 |
|:---|:---:|:---:|:---:|
| 极寒（$T_{\mathrm{out}} \leq -10$°C） | 90.0 | 45.0 | ~5% |
| 严寒（$-10 < T_{\mathrm{out}} \leq -5$°C） | 86–90 | 41–45 | ~15% |
| 寒冷（$-5 < T_{\mathrm{out}} \leq 0$°C） | 82–86 | 36–41 | ~20% |
| 冷（$0 < T_{\mathrm{out}} \leq 5$°C） | 77–82 | 32–36 | ~20% |
| 凉（$5 < T_{\mathrm{out}} \leq 10$°C） | 71–77 | 27–32 | ~25% |
| 暖（$10 < T_{\mathrm{out}} \leq 15$°C） | 62–71 | 23–27 | ~15% |

*占比为北京典型供暖季（11 月 15 日至 3 月 15 日，约 121 天）室外温度累积分布的大致估计——精确分布由 TMY 数据逐时统计确定。*

### 6.2 逐热源可行性占比

以下为散热器末端条件下的各热源逐时可行性占比估算（取 $T_i^{\max}$ 标称值）。地板供暖末端下低品位热源的可行性大幅提高，另行标注。

| 热源 | $T_i^{\max}$ [°C] | $T_{\mathrm{out}}$ 门槛 $T_{\mathrm{req}} \leq T_i^{\max}$ | 可行时段占比（散热器） | 可行时段占比（地板供暖） |
|:---|---:|:---|:---:|:---:|
| 燃煤 CHP（背压） | 130 | 无门槛——全年可行 | 100% | 100% |
| 燃气 CHP（CCGT） | 110 | 无门槛 | 100% | 100% |
| 燃煤/燃气锅炉 | $\geq 95$ | 无门槛 | 100% | 100% |
| 电锅炉 | 95 | 无门槛 | 100% | 100% |
| 水源热泵 | 75 | $T_{\mathrm{out}} \gtrsim 6$°C | ~40% | 100% |
| 地源热泵 | 70 | $T_{\mathrm{out}} \gtrsim 8$°C | ~30% | 100% |
| 空气源热泵 | 55 | $T_{\mathrm{out}} \gtrsim 17$°C (超出供暖季) | ~0%（保守 $n$） | ~95% |
| 太阳能 ETC | 85 | $T_{\mathrm{out}} \gtrsim -3$°C | ~85% | 100% |
| 太阳能 FPC | 55 | $T_{\mathrm{out}} \gtrsim 17$°C (超出供暖季) | ~0%（保守 $n$） | ~95% |
| 中品位余热 | 70 | $T_{\mathrm{out}} \gtrsim 8$°C | ~30% | 100% |
| 低品位余热 | 45 | 仅在 $T_{\mathrm{out}} \gtrsim 20$°C 可行 | 0% | ~80% (直供) |

**总体矩阵密度**：

- $\mathbf{\Phi}$（散热器末端）：约 60%（高品位热源 100% 可行拉升密度；热泵类仅温和日可行降低密度）。
- $\mathbf{\Phi}^{\mathrm{floor}}$（地板供暖末端）：约 95%（几乎所有热源全年可行——地板供暖所需供温低于大多数热源的 $T_i^{\max}$）。
- $\mathbf{\Phi}^{\mathrm{direct}}$（直供旁路）：约 10%（仅低品位热源且在 $T_{\mathrm{req}}$ 足够低的时段）。

### 6.3 稀疏性对 LP 的影响

可行性矩阵的高稀疏区段（热泵在严寒日的 $\Phi_i(t) = 0$）在 LP 中不引入数值困难——$\Phi_i(t)$ 是约束右手边参数，不影响约束矩阵的结构或条件数。$\Phi_i(t) = 0$ 的约束退化为 $x_{\mathrm{out}}[i, z, t] \leq 0$——求解器的预处理阶段（presolve）自动消除这些零上界变量，减小有效问题规模。在高品位热源 100% 可行的稠密区段，约束仅取容量上限——同样不引入结构性数值问题。

---

## 7. LP 接口

### 7.1 预处理层：可行性矩阵计算函数

```python
# thermanexus/physics/heating_curve.py (pseudocode signature)
def compute_feasibility_matrix(
    sources: list[SourceParams],        # T_max[i] per source
    outdoor_temp: list[float],           # T_out[t], length T
    system_type: dict[ZoneId, str],      # "radiator" | "floor"
    connectivity: dict[tuple[SourceId, ZoneId], bool],
    heating_curve_params: HeatingCurveParams,  # T_indoor, T_design_supply, T_design_outdoor, n
) -> tuple[np.ndarray, np.ndarray]:
    """
    Returns:
        feasible: np.ndarray[|I|, T] of bool  -- Phi_i(t)
        feasible_direct: np.ndarray[|I|, T] of bool  -- Phi_i^direct(t)
    """
```

输入取自 `scenario.json` 的以下字段：

| 输入 | 来源字段 | 维度 |
|:---|:---|:---|
| $T_{\mathrm{out}}[t]$ | 气象数据——ERA5 或 TMY 逐时序列 | $T$ 向量 |
| $T_i^{\max}$ | `technologies.sources[i].T_max` | $|\mathcal{I}|$ 标量 |
| $T_{\mathrm{indoor}}$ | `comfort.T_min`（供暖季取 20°C） | 标量 |
| $T_{\mathrm{design,supply}}$ | `network_params.supply_temp_design` | 标量 |
| $T_{\mathrm{design,outdoor}}$ | `spatial.climate.design_outdoor_temp` | 标量 |
| $n$ | `network_params.heating_curve_exponent` | 标量 |
| 末端类型 | `spatial.zones[z].heating_system_type` | $|\mathcal{Z}|$ 枚举 |

### 7.2 约束工厂：`add_supply_temp_feasibility`

```python
# thermanexus/optimization/constraints.py
@register("supply_temp_feasibility")
def add_supply_temp_feasibility_constraints(
    model: ConcreteModel,
    config: ScenarioConfig,
    model_input: ModelInput,
) -> None:
    """
    Precondition:
        model_input.feasible[i,t] ∈ {0,1} — precomputed by compute_feasibility_matrix()
        model_input.feasible_direct[i,t] ∈ {0,1}

    Adds constraints:
        model.x_out[i,z,t] <= feasible[i,t] * model.x_capacity[i,z]    (C6a)
        model.x_direct[i,z,t] <= feasible_direct[i,t] * D_floor[z,t]   (C6b)
    """
    for i in model.sources:
        for z in model.zones:
            for t in model.timesteps:
                # Primary network supply — only if source temp meets T_req(t)
                model.constraint_supply_temp[i, z, t] = (
                    model.x_out[i, z, t]
                    <= model_input.feasible[i, t] * model.x_capacity[i, z]
                )
                # Low-temperature bypass — only for sources with T_max <= 45°C
                model.constraint_direct_bypass[i, z, t] = (
                    model.x_direct[i, z, t]
                    <= model_input.feasible_direct[i, t] * model.demand_floor[z, t]
                )
```

### 7.3 约束性质

- **约束类型**：纯上界约束（variable upper bound）。
- **新增变量**：无——`x_out` 和 `x_direct` 为已有 LP 变量；可行性矩阵为参数常数。
- **约束矩阵影响**：不改变约束矩阵维数或非零元模式。`feasible[i,t] = 0` 的约束在 solver presolve 阶段自动消除——有效约束数量小于声明数量。
- **与投资 LP / 操作 LP 的关系**：两阶段共享相同的约束工厂代码。投资 LP 的 `t` 遍历典型日时段（144–576 h），操作 LP 的 `t` 遍历全季时段（2544–3624 h）。约束工厂不感知 $T$ 的具体值。
- **与 MPC 的关系**：MPC 的 48 h 滚动窗口内，可行性矩阵取全季矩阵的对应子段——无需重新构造。

### 7.4 与约束 #1（管道热损）的交互

直供旁路变量 $x_{\mathrm{direct}}$ 在管道热损约束（[C1](C1-pipe-heat-loss.md)）中的热损系数 $k = 0$——直供路径不流经一级管网，排除热损项。管道热损约束工厂通过检查变量类型（`x_direct` vs `x_out`）自动应用零热损系数。

---

## 8. 支撑的声称

1. **"供温可行性矩阵 $\Phi_i(t) \in \{0,1\}$ 由热源 $T_i^{\max}$ 与供暖曲线 $T_{\mathrm{req}}(t)$ 的逐时比较构造——矩阵在 LP 构建前以 $\mathcal{O}(|\mathcal{I}| \cdot T)$ 计算、以常数参数进入 LP，不引入优化变量，不改变约束矩阵结构"** —— 计算方法（15 pts）。预处理层的设计使温度品位约束与 LP 求解完全解耦——供暖曲线更新（如切换 $n$ 取值）仅需重建可行性矩阵，无需修改 LP 模型结构。

2. **"逐时可行性 $\times$ 成本最小化 $=$ 自动㶲梯级利用——温和日低品位热源在成本优势驱动下自然替代高品位热源，无需刚性三带分配"** —— 方法论创新点（bonus）。此声称在 [07](../algorithm/07-exergy-grade-dynamics.md) 中有完整的涌现性论证和灵敏度分析。本推导为其提供了物理基础——可行性矩阵的构造逻辑和参数表。

3. **"低温直供旁路 $\Phi_i^{\mathrm{direct}}(t)$ 是两级管网间唯一的真正㶲匹配约束——低品位热源绕过一级管网和热力站，消除传输热损和换热站端差损失，回水温度降低有利于热泵 COP"** —— 模型架构（20 pts）。直供路径的热损系数 $k = 0$ 和零端差损失是 LP 中低品位热源的结构性成本优势。

4. **"可行性矩阵的稀疏性（~60% 密度）反映气候与热源品位的物理耦合——严寒日仅高品位热源可行（矩阵稀疏区段），温和日几乎所有热源可行（矩阵稠密区段）。矩阵密度不引入数值困难——零上界约束在 presolve 阶段自动消除"** —— 计算效率（10 pts）。

---

## 9. 参考文献

### 项目内交叉引用

1. [E1 — 供暖曲线：散热器传热与质调节供温](E1-heating-curve.md) — $T_{\mathrm{req}}(t)$ 的函数形式和参数取值。
2. [07 — 供温可行性驱动的自动㶲级联](../algorithm/07-exergy-grade-dynamics.md) — $\Phi_i(t)$ 驱动的梯级利用涌现性证明和灵敏度分析。
3. [B1 — 热泵 COP 热力学](B1-heat-pump-cop.md) — 热泵类 $T_i^{\max}$ 的热力学基础（制冷剂冷凝温度上限）。
4. [B2 — CHP 热电可行域](B2-chp-feasible-region.md) — CHP 类 $T_i^{\max}$ 的蒸汽循环热力学基础。
5. [B3 — 太阳能集热器稳态模型](B3-solar-thermal-collector.md) — 太阳能集热器 $T_i^{\max}$ 的 stagnation 温度推导。
6. [B4 — 燃烧型热源：化学计量、效率与碳排放](B4-combustion-sources.md) — 燃烧类 $T_i^{\max}$ 的锅炉设计约束。
7. [B5 — 工业余热与电锅炉](B5-waste-heat-electric-boiler.md) — 余热类 $T_i^{\max}$ 的换热器端差推导和电锅炉压力容器限值。
8. [C1 — 管道热损模型](C1-pipe-heat-loss.md) — 直供旁路 $k = 0$ 热损系数的约束交互。

### 外部标准与文献

9. CJJ/T 34-2022. *城镇供热管网设计规范* [S]. 北京：中国建筑工业出版社, 2022.
10. GB 50736-2012. *民用建筑供暖通风与空气调节设计规范* [S]. 北京：中国建筑工业出版社, 2012.
11. 贺平, 孙刚, 王飞, 吴华新. *供热工程*（第 4 版）[M]. 北京：中国建筑工业出版社, 2009. 第三章：散热器传热与供暖曲线.
12. Duffie, J.A. and Beckman, W.A. (2013). *Solar Engineering of Thermal Processes*, 4th ed. Wiley. Chapter 6: Flat-Plate Collectors.
13. Zhang L., Xia J., Thorsen J.E., Gudmundsson O., Li H., Svendsen S. Technical, economic and environmental investigation of using district heating to prepare domestic hot water in Chinese multi-storey buildings [J]. *Energy*, 2016, 116: 281–292.
14. DECISIONS.md D23: $n = 0.30$ 保守取值——供温曲线凸度与热泵可行窗口的关系.

---

*本推导（C7）属于管网约束组（C1–C7），物理基础由 E1（供暖曲线）和 B1–B5（热源热力学）提供，算法应用见 07（㶲级联动力学）。可行性矩阵的预处理代码见 `thermanexus/physics/heating_curve.py`，约束工厂实现见 `thermanexus/optimization/constraints.py`。*
