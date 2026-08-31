# 㶲效率三组分分解：品位匹配 · 技术效率 · 时间匹配

> 与推导体系的关系：㶲与 Carnot 因子的定义来自 E2（㶲分析基础）；供温可行性驱动的自动㶲级联机制来自推导 07（㶲级联动力学）；热泵 COP 与供温关系来自 B1（热泵 COP 曲线）；CHP 可行域来自 B2（CHP 热力学边界）；燃烧源温度特性来自 B4（燃烧源参数）。本推导将 E2 的单数㶲效率指标扩展为三组分乘积分解，为 LP 后处理层提供可逐源、逐时计算的工程工具。

## 问题

㶲效率 $\eta_{\text{ex}} = Ex_{\text{delivered}} / Ex_{\text{input}}$ 从热力学第二定律视角揭示了能量转换的品质退降——E2 已证明集中供热系统能量效率约 83% 而㶲效率仅约 20–27%。但单一 $\eta_{\text{ex}}$ 数值混淆了三种性质不同的损失机制：(a) 热源品位与管网供温之间的温度差——燃烧 1000°C 以上的火焰来制造 60°C 热水，Carnot 因子从 0.77 降至 0.25；(b) 技术在给定工作温度下的不可逆性——热泵实际 COP 与 Carnot COP 的差距，CHP 㶲分配中的不可逆损失；(c) 储热在时间维度上的㶲损失——充放热循环中温度退降导致的㶲破坏。

若仅报告 $\eta_{\text{ex}} \approx 0.27$（燃气锅炉），决策者无法区分：这是燃料品位过高导致的（可通过切换热源改善），还是锅炉本身的效率问题（可通过技术升级改善），还是储热损失（可通过储热策略改善）。需要将 $\eta_{\text{ex}}$ 分解为三个可独立归因的分量。

---

## 1 三组分乘积分解

### 1.1 定义

将㶲效率分解为三个因子的乘积：

$$\eta_{\text{ex}} = \eta_{\text{grade}} \cdot \eta_{\text{tech}} \cdot \eta_{\text{time}} \tag{1}$$

其中：

| 因子 | 名称 | 含义 | 可归因于 |
|------|------|------|---------|
| $\eta_{\text{grade}}$ | 品位匹配效率 | Carnot 因子之比：供温品位 / 热源品位 | 热源种类选择（燃烧 vs. 热泵 vs. 余热） |
| $\eta_{\text{tech}}$ | 技术效率 | 实际输出 / 该温度下的理想输出 | 设备技术水平（COP、锅炉效率、CHP 㶲分配） |
| $\eta_{\text{time}}$ | 时间匹配效率 | 需求时段㶲输出 / 总㶲输出 | 储热策略、充放热时序 |

三项乘积构成完整的㶲效率：$\eta_{\text{ex}}$ 低可能是品位错配（高温火焰烧低温水），可能是技术落后（老旧锅炉），可能是储热损失大（季节储热温度退降）——或三者叠加。逐因子诊断使改进方向可量化。

### 1.2 品位匹配效率 $\eta_{\text{grade}}$

$$\eta_{\text{grade}} = \frac{cf(T_{\text{supply}})}{cf(T_{\text{source}})} = \frac{1 - T_0 / T_{\text{supply}}}{1 - T_0 / T_{\text{source}}} \tag{2}$$

其中：

- $T_{\text{source}}$ — 热源产生热量的工作温度 [K]。燃烧源取绝热火焰温度（~1200 K，煤粉燃烧；~2000 K，天然气），CHP 取汽轮机抽汽/排汽温度（~400–500 K），热泵取制冷剂冷凝温度（~328–338 K，对应 55–65°C），余热取原始排放温度（~323–353 K）
- $T_{\text{supply}}$ — 管网供水温度 [K]，由供暖曲线 $T_{\text{supply}}(t)$ 给出（推导 E1）
- $T_0 = 273.15\,\text{K}$（0°C），环境参考死态温度，按 E2 §3.1 取保守常数

$\eta_{\text{grade}}$ 的物理含义：从热源品位 $cf(T_{\text{source}})$ 到供温品位 $cf(T_{\text{supply}})$ 的过程中，品的保持率。$\eta_{\text{grade}} \to 1$ 当 $T_{\text{source}} \to T_{\text{supply}}$——热源产热温度与管网供温越接近，品位损失越小。$\eta_{\text{grade}} \ll 1$ 意味着高品位热源用于低品位需求——"高能低用"，大量㶲在热源内部换热过程中不可逆退化为㷛。

**燃气锅炉算例**：$T_{\text{source}} \approx 1200\,\text{K}$（煤粉绝热火焰温度），$T_{\text{supply}} = 363\,\text{K}$（90°C 供温），$T_0 = 273\,\text{K}$。

$$cf(1200) = 1 - \frac{273}{1200} = 0.773, \quad cf(363) = 1 - \frac{273}{363} = 0.248$$

$$\eta_{\text{grade}} = \frac{0.248}{0.773} = 0.321 \approx 0.32$$

仅 32% 的火焰㶲在降至供温后仍存留。其余 68% 的㶲在燃烧室—换热器环节不可逆退化为㷛——这是"燃烧 1000°C 火焰制造 60°C 热水"的热力学代价，不取决于锅炉效率的高低。

**废热算例**：$T_{\text{source}} = 323\,\text{K}$（50°C 工业余热），$T_{\text{supply}} = 318\,\text{K}$（45°C 低温供暖）。

$$cf(323) = 1 - \frac{273}{323} = 0.155, \quad cf(318) = 1 - \frac{273}{318} = 0.141$$

$$\eta_{\text{grade}} = \frac{0.141}{0.155} = 0.910 \approx 0.91$$

品位保持率达 91%——工业余热的温度天然接近供暖需求温度，几乎无品位错配损失。这是余热在㶲效率上远超燃烧源的根本原因。

### 1.3 技术效率 $\eta_{\text{tech}}$

$$\eta_{\text{tech}} = \frac{\text{实际有用能输出}}{\text{该温度下的理想最大输出}} \tag{3}$$

$\eta_{\text{tech}}$ 衡量在**给定工作温度下**设备的不可逆程度。与 $\eta_{\text{grade}}$ 的分工是：品位错配导致的㶲损失归入 $\eta_{\text{grade}}$，设备内部的摩擦、传热温差、非等熵过程归入 $\eta_{\text{tech}}$。

各技术类型的 $\eta_{\text{tech}}$ 定义：

**热泵**。$\eta_{\text{tech}} = \text{COP}_{\text{actual}} / \text{COP}_{\text{Carnot}}$。Carnot COP 为逆 Carnot 循环在 $T_{\text{supply}}$ 与 $T_{\text{source,ambient}}$ 之间的理论上限：

$$\text{COP}_{\text{Carnot}} = \frac{T_{\text{supply}}}{T_{\text{supply}} - T_{\text{source,ambient}}} \tag{4}$$

其中 $T_{\text{source,ambient}}$ 为低温热源温度（空气源取室外空气温度，水源取地下水/地表水温度）。空气源热泵在 $T_{\text{amb}} = 0°\text{C} = 273\,\text{K}$、$T_{\text{supply}} = 333\,\text{K}$（60°C）下：$\text{COP}_{\text{Carnot}} = 333/(333-273) = 5.55$。若实际 COP ≈ 3.0，则 $\eta_{\text{tech}} = 3.0/5.55 \approx 0.54$——热泵内部制冷剂循环的不可逆性（压缩机的非等熵效率、换热器传热温差）将 COP 拉低至理论值的约 54%。水源热泵因 $T_{\text{source,ambient}}$ 较高（10°C），Carnot COP 降低（$333/(333-283) = 6.66$），但实际 COP 也相应提高（≈4.0），$\eta_{\text{tech}}$ 略高（≈0.60）。

**CHP**。$\eta_{\text{tech}} = (W_{\text{elec}} + Ex_{\text{heat}}) / Ex_{\text{fuel}}$，其中 $Ex_{\text{heat}} = Q_{\text{heat}} \cdot cf(T_{\text{extraction}})$，$Ex_{\text{fuel}}$ 取燃料化学㶲（燃煤取 0.95 LHV，天然气取 0.92 LHV）。背压 CHP 的 $\eta_{\text{tech}} \approx 0.70\text{--}0.85$：汽轮机内部损失 + 换热器传热不可逆性将燃料㶲中 15–30% 转化为不可逆㶲损失。

**锅炉**。$\eta_{\text{tech}} \approx \eta_{\text{energy}} \cdot (\text{燃烧㶲保持因子})$。锅炉能量效率 $\eta_{\text{energy}} \approx 0.85\text{--}0.95$ 涵盖排烟损失、散热损失、不完全燃烧损失。但燃烧㶲保持因子 < 1 反映燃烧室内部不可逆性已在 $\eta_{\text{grade}}$ 中部分体现——需注意避免重复计算。在分解框架中，$\eta_{\text{tech}}$ 严格取实际输出与**该供温下**理想输出的比值：若锅炉输出 $Q$ 的热水在 $T_{\text{supply}}$ 下，理想输出即为 $Q$（能量守恒），故 $\eta_{\text{tech}} = \eta_{\text{energy}}$ 本身——燃烧㶲退降完全由 $\eta_{\text{grade}}$ 承担。$\eta_{\text{tech}} \approx 0.85$ 对应非冷凝燃气锅炉——排烟温度 120–180°C 造成的排烟损失约 10–15%，另有散热损失 1–2%。

**废热换热器**。$\eta_{\text{tech}} \approx 0.95$：仅有换热器传热温差造成的少量㶲损失。

### 1.4 时间匹配效率 $\eta_{\text{time}}$

$$\eta_{\text{time}} = \frac{\sum_{t \in \mathcal{T}_{\text{demand}}} Ex_{\text{out}}(t)}{\sum_{t \in \mathcal{T}} Ex_{\text{out}}(t)} = 1 - \frac{\Delta Ex_{\text{storage}}}{\sum_t Ex_{\text{out}}(t)} \tag{5}$$

其中 $Ex_{\text{out}}(t) = Q_{\text{out}}(t) \cdot cf(T_{\text{supply}}(t))$ 为热源在时段 $t$ 输出的㶲，$\Delta Ex_{\text{storage}}$ 为储热循环中的㶲损失。

无储热时，热源即产即用，$\eta_{\text{time}} \equiv 1$——所有㶲输出均与需求时段同步。有储热时：

- **显热储热**（TTES、PTES）：充热温度 T_charge > 放热温度 T_discharge，温差导致㶲退降。若储热循环的充放热温差为 $\Delta T$（典型 5–15 K），则单次充放循环的㶲保持率约 $cf(T_{\text{discharge}}) / cf(T_{\text{charge}})$
- **热化学储热**（TCTS）：充能反应需高温驱动（>100°C），充放热温度差可达 30–60 K，㶲损失更大——但能量密度优势（>500 kWh/m³）可部分补偿
- **跨季节储热**（TTES 季节储热）：最不利情形——充热在夏季（高 T_0，cf 较高），放热在深冬（低 T_0，cf 较低），加上长时间储热的散热损失，$\eta_{\text{time}}$ 可降至 0.85–0.92

$\eta_{\text{time}}$ 的计算在 LP 后处理中逐时段累积：LP 给出各时段的储热充放功率和 SOC，结合充放热温度计算每步的㶲损失，汇总后按式 (5) 得到。

---

## 2 各类技术的三组分分解

### 2.1 典型工况下的分解结果

以北方集中供热典型工况计算各技术的三组分分解。参数取值：$T_0 = 273\,\text{K}$；燃气锅炉 $T_{\text{source}} = 1200\,\text{K}$（火焰），$T_{\text{supply}} = 363\,\text{K}$（90°C）；CHP $T_{\text{source}} = 493\,\text{K}$（220°C 抽汽），$T_{\text{supply}} = 383\,\text{K}$（110°C）；空气源热泵 $T_{\text{source}} = 333\,\text{K}$（60°C 冷凝），$T_{\text{supply}} = 316\,\text{K}$（43°C 低温供暖）；水源热泵 $T_{\text{source}} = 338\,\text{K}$（65°C 冷凝），$T_{\text{supply}} = 333\,\text{K}$（60°C）；太阳能+TTES 季节储热取 $\eta_{\text{time}} = 0.92$（§1.4 跨季节储热损失）；废热 $T_{\text{source}} = 323\,\text{K}$（50°C），$T_{\text{supply}} = 318\,\text{K}$（45°C）。

| 技术 | $\eta_{\text{grade}}$ | $\eta_{\text{tech}}$ | $\eta_{\text{time}}$ | $\eta_{\text{ex}}$ | 主导损失 |
|------|:--:|:--:|:--:|:--:|------|
| 燃气锅炉（非冷凝） | 0.32 | 0.85 | 1.0 | **0.27** | 品位错配——火焰㶲退降 68% |
| 燃煤 CHP（背压） | 0.55 | 0.78 | 1.0 | **0.43** | 兼有品位错配与汽轮机损失 |
| 空气源热泵（0°C） | 0.75 | 0.54 | 1.0 | **0.41** | 技术效率——实际 COP 仅为 Carnot 的 54% |
| 水源热泵（10°C） | 0.70 | 0.60 | 1.0 | **0.42** | 技术效率主导，品位匹配优于 ASHP |
| 太阳能集热 + TTES | 0.60 | 0.70 | 0.92 | **0.39** | 三重损失均显著——品位+集热器效率+储热退降 |
| 工业余热（50°C） | 0.90 | 0.95 | 1.0 | **0.86** | 近乎理想——品位天然匹配 |

### 2.2 关键观察

**废热㶲效率最高**（0.86）。不是因为技术先进，而是因为 $T_{\text{source}} \approx T_{\text{supply}}$——热源温度天然匹配需求温度，品位匹配损失近乎为零。这一结果反直觉：在能量效率框架下，废热利用的"效率"通常不高（低温热源的单位质量流量含热量低）；但在㶲效率框架下，废热因品位匹配而胜出。此为"温度对口，梯级利用"原则的数值验证。

**燃气锅炉㶲效率最低**（0.27）。能量效率 90% 的锅炉在㶲效率上表现最差——$\eta_{\text{grade}} = 0.32$ 揭示热力学实质：燃烧 1200 K 火焰产生 363 K 热水的品位退降消耗了大部分燃料㶲。锅炉能量效率仅在 $\eta_{\text{tech}} = 0.85$ 中体现（排烟与散热损失），远非㶲损失的主要来源。

**CHP 㶲效率中等**（0.43）。高于锅炉是因为抽汽温度（~220°C）远低于火焰温度——"先发电、后用热"的能源梯级利用减少了品位错配。但 CHP 的 $\eta_{\text{ex}}$ 仍然不高，主因是汽轮机不可逆损失（$\eta_{\text{tech}} = 0.78$）和抽汽温度仍高于理想供温。

**热泵㶲效率居中**（0.41–0.42）。技术效率（0.54–0.60）是主要瓶颈——压缩机等熵效率、换热器传热温差将实际 COP 拉低至理论值的一半左右。品位匹配效率（0.70–0.75）较好，因为热泵通过逆 Carnot 循环将低温热升级——冷凝温度（55–65°C）本身已接近供温需求。

**储热引入时间维度损失**。太阳能集热+TTES 的 $\eta_{\text{time}} = 0.92$ 反映了跨季节储热的㶲退降——夏季充入的热在深冬取出时，已损失了 8% 的㶲。无储热技术的 $\eta_{\text{time}} \equiv 1$——这是储热的㶲代价，不应被视为系统缺陷，而应作为储热策略设计的优化变量。

---

## 3 LP 后处理中的逐时逐源分解

### 3.1 从 LP 解中提取 $\eta_{\text{grade}}$

LP 求解后，对每个热源 $i$ 和时段 $t$，可从解中读取出力 $x_{\text{out}}[i, z, t]$ 和对应的供温 $T_{\text{supply}}(t)$。品位匹配效率的**逐时逐源**形式：

$$\eta_{\text{grade}}[i, t] = \frac{cf(T_{\text{supply}}(t))}{cf(T_i^{\max})} = \frac{1 - T_0 / T_{\text{supply}}(t)}{1 - T_0 / T_i^{\max}} \tag{6}$$

其中 $T_i^{\max}$ 为热源 $i$ 的最高可达供温（即 B 系列推导中各技术特性给出的温度上限），替代了 §1.2 中使用的 $T_{\text{source}}$。理由：LP 层面不建模热源内部换热过程——$T_{\text{source}}$（火焰温度、抽汽温度等）在 LP 的建模边界之外。$T_i^{\max}$ 是 LP 中实际使用的热源品位参数（进入 $\Phi_i(t)$ 可行性矩阵——推导 07 §2），在此替代 $T_{\text{source}}$ 作为㶲分析中热源品位的代理。误差分析见 §3.3。

**全季聚合**：以出力加权平均聚合热源 $i$ 的品位匹配效率：

$$\bar{\eta}_{\text{grade}}[i] = \frac{\sum_{t} x_{\text{out}}[i, t] \cdot \eta_{\text{grade}}[i, t]}{\sum_{t} x_{\text{out}}[i, t]} \tag{7}$$

其中 $x_{\text{out}}[i, t] = \sum_z x_{\text{out}}[i, z, t]$ 为热源 $i$ 在时段 $t$ 的总出力（所有 zone 之和）。

**系统品位匹配效率**：以所有热源的出力加权聚合：

$$\bar{\eta}_{\text{grade}}^{\text{sys}} = \frac{\sum_{i,t} x_{\text{out}}[i, t] \cdot \eta_{\text{grade}}[i, t]}{\sum_{i,t} x_{\text{out}}[i, t]} \tag{8}$$

### 3.2 供温可行性约束的㶲解释

推导 07 证明了供温可行性约束 $\Phi_i(t) = \mathbf{1}[T_i^{\max} \geq T_{\text{supply}}(t)]$ 与 LP 成本最小化联合驱动自动㶲级联。在分解框架下，$\Phi_i(t)$ 与 $\eta_{\text{grade}}$ 的关系是：

- $\Phi_i(t) = 0 \implies$ 热源 $i$ 在时段 $t$ 不可行（$T_i^{\max} < T_{\text{supply}}(t)$）→ 对应的 $\eta_{\text{grade}}[i, t]$ 无定义（该热源此时段不出力）
- $\Phi_i(t) = 1 \implies$ 热源可行。若 $T_i^{\max} \gg T_{\text{supply}}(t)$（高品位热源在温和日），$\eta_{\text{grade}}[i, t]$ 低——品位匹配差。LP 成本最小化会优先调度 $\eta_{\text{grade}}[i, t]$ 高且 $\eta_{\text{tech}}[i]$ 高（即品匹配好且技术效率高——综合边际成本低）的热源

因此，$\eta_{\text{grade}}[i, t]$ 的逐时变化定量刻画了 $\Phi_i(t)$ 约束背后的热力学实质：可行性矩阵的 0/1 二值判定可理解为 $\eta_{\text{grade}}[i, t]$ 的阶跃函数（$T_i^{\max} < T_{\text{supply}} \implies \eta_{\text{grade}}[i, t] = 0$——热源出力为零，故加权平均中零贡献；$T_i^{\max} \geq T_{\text{supply}} \implies \eta_{\text{grade}}[i, t] \in (0, 1]$——品位匹配效率连续映射可行性裕度）。

### 3.3 使用 $T_i^{\max}$ 替代 $T_{\text{source}}$ 的误差

燃烧源：$T_i^{\max}$（锅炉出口供温上限，一般 120–150°C = 393–423 K）显著低于 $T_{\text{source}}$（火焰温度 ~1200 K）。使用 $T_i^{\max}$ 替代 $T_{\text{source}}$ 会**高估** $\eta_{\text{grade}}$：

$$\eta_{\text{grade}}^{T_i^{\max}} = \frac{cf(T_{\text{supply}})}{cf(T_i^{\max})} > \frac{cf(T_{\text{supply}})}{cf(T_{\text{source}})} = \eta_{\text{grade}}^{T_{\text{source}}}$$

因为 $T_i^{\max} < T_{\text{source}} \implies cf(T_i^{\max}) < cf(T_{\text{source}})$。以上述燃气锅炉为例：

$$\eta_{\text{grade}}^{T_{\text{source}}} = \frac{0.248}{0.773} = 0.32, \quad \eta_{\text{grade}}^{T_i^{\max}=423\,\text{K}} = \frac{0.248}{0.355} = 0.70$$

高估超过两倍。这意味着**若 LP 后处理仅使用 $T_i^{\max}$，燃烧源的品位匹配效率将被严重高估，无法揭示火焰→供温的㶲退降**。

修正方案：对燃烧源（含 CHP 和锅炉），在后处理中引入独立的 $T_i^{\text{source}}$ 参数——来自 B4（燃烧源物理温度）和 B2（CHP 抽汽温度）——专用于 $\eta_{\text{grade}}$ 计算。LP 约束仍使用 $T_i^{\max}$（管网供温上限），㶲分析使用 $T_i^{\text{source}}$（热源产热温度）。两个温度参数的物理含义不同，不可混用。

对非燃烧源（热泵、余热、太阳能、电锅炉），$T_i^{\max}$ 与 $T_i^{\text{source}}$ 的差异较小——热泵冷凝温度（55–65°C）接近其供温上限，余热排放温度即其供温上限。此类热源可直接使用 $T_i^{\max}$ 近似 $T_i^{\text{source}}$，误差在 ±5% 以内。

### 3.4 $\eta_{\text{tech}}$ 和 $\eta_{\text{time}}$ 的提取

$\eta_{\text{tech}}[i]$ 是热源 $i$ 的**静态参数**——不随时段变化。各技术类型的 $\eta_{\text{tech}}$ 预计算并存储于热源参数表（`source_params`），来自 B1–B5 各推导给出的技术性能参数。LP 不重新计算 $\eta_{\text{tech}}$——它是后处理中的乘性因子。

$\eta_{\text{time}}[i]$ 需从 LP 解的储热变量中计算：

$$\eta_{\text{time}}[i] = 1 - \frac{\sum_{t} \Delta Ex_{\text{storage}}[s, t]}{\sum_{t} x_{\text{out}}[i, t] \cdot cf(T_{\text{supply}}(t))} \tag{9}$$

其中 $\Delta Ex_{\text{storage}}[s, t]$ 为储热设备 $s$ 在时段 $t$ 的㶲损失，由充放热功率和温度计算（参见 D1 储热能量平衡推导中的温度分层模型）。对无储热的热源，$\eta_{\text{time}}[i] \equiv 1$。

### 3.5 系统级聚合

系统总㶲效率由各热源的出力加权聚合：

$$\eta_{\text{ex}}^{\text{sys}} = \frac{\sum_{i,t} x_{\text{out}}[i, t] \cdot cf(T_{\text{supply}}(t))}{\sum_{i,t} F_i(t) \cdot \varepsilon_i^{\text{fuel}}} \tag{10}$$

其中 $F_i(t)$ 为热源 $i$ 在时段 $t$ 的燃料消耗（燃烧源取燃料 LHV，热泵取耗电量，废热取零——废热的燃料㶲在产生废热的工业过程中已被计入，不在 DH 系统边界内重复计算），$\varepsilon_i^{\text{fuel}}$ 为燃料的㶲因子（燃烧源取 0.95，电力取 1.0——电是纯㶲）。

式 (10) 等价于 E2 §5.2 的系统㶲效率公式，但此处通过三组分分解，可将分母㶲输入按源分解，逐源归因品位、技术和时间三因素的贡献。

---

## 4 LP 接口

```python
from dataclasses import dataclass
from typing import Dict, Optional

@dataclass
class ExergyDecomposition:
    """Per-source three-component exergy efficiency decomposition."""
    source_id: str
    eta_grade: float       # 品位匹配效率 (0–1)
    eta_tech: float        # 技术效率 (0–1)
    eta_time: float        # 时间匹配效率 (0–1)
    eta_ex: float          # 综合㶲效率 = eta_grade × eta_tech × eta_time
    exergy_output: float   # 㶲输出 [MWh_ex] = Σ_t x_out[t] × cf(T_supply(t))
    exergy_input: float    # 㶲输入 [MWh_ex] = Σ_t F(t) × ε_fuel
    avg_T_supply: float    # 出力加权平均供温 [K]
    T_source: float        # 热源产热温度 [K]（㶲分析专用）


def compute_exergy_decomposition(
    solve_result,            # SolveResult (operation LP 求解结果)
    source_params: dict,     # dict[source_id, SourceParams] — 含 T_max, T_source, eta_tech, fuel_exergy_factor
    T_supply: list[float],   # 逐时供温序列 [K], length = H
    T_0: float = 273.15,     # 环境死态温度 [K]
    storage_losses: Optional[dict] = None,  # dict[storage_id, list[float]] — 逐时储热㶲损失
) -> tuple[dict[str, ExergyDecomposition], dict]:
    """后处理 LP 求解结果，计算三组分㶲效率分解。

    Args:
        solve_result: 操作 LP 的 SolveResult，含 x_out[i, z, t] 和 F_i(t)
        source_params: 各热源的静态参数（T_max, T_source, eta_tech, fuel_exergy_factor）
        T_supply: 逐时供温序列 [K]，长度 H，来自供暖曲线预处理
        T_0: 环境死态温度 [K]，默认 273.15（0°C）
        storage_losses: 各储热设备逐时㶲损失 [MWh_ex]，若无储热则为 None

    Returns:
        per_source: dict[source_id, ExergyDecomposition] — 逐源分解结果
        system_level: dict — 系统级聚合指标
            {
                'eta_ex_sys': float,         # 系统综合㶲效率
                'eta_grade_sys': float,      # 系统品位匹配效率（出力加权平均）
                'eta_tech_sys': float,       # 系统技术效率（出力加权平均）
                'eta_time_sys': float,       # 系统时间匹配效率
                'total_exergy_output': float, # 总㶲输出 [MWh_ex]
                'total_exergy_input': float,  # 总㶲输入 [MWh_ex]
                'exergy_destruction_breakdown': dict,  # 㶲破坏按类型分解
            }

    Raises:
        ValueError: 若 T_supply 长度与 solve_result 的时段数不一致

    Note:
        - 燃烧源使用 T_source（火焰/抽汽温度），非 T_max（管网供温上限）——避免 §3.3 所述高估
        - 非燃烧源可令 T_source = T_max，误差在 ±5% 以内
        - 废热的 fuel_exergy_factor = 0（燃料㶲在工业过程中已计入）
    """
    ...
```

接口设计遵循四条原则：(1) 输入全部来自 LP 解或预处理层——㶲分析不进入优化循环；(2) 燃烧源的 $T_{\text{source}}$ 与 $T_{\max}$ 分离——避免高估品位匹配效率（§3.3）；(3) 储热㶲损失由调用方预计算（基于 D1–D3 的温度分层模型），`compute_exergy_decomposition` 仅负责加权聚合；(4) 返回的 `per_source` 字典可直接序列化为 API 响应，前端仪表板展示逐源㶲效率分解。

---

## 5 结论

1. **单一 $\eta_{\text{ex}}$ 数值混淆三种损失**。三组分分解 $\eta_{\text{ex}} = \eta_{\text{grade}} \cdot \eta_{\text{tech}} \cdot \eta_{\text{time}}$ 使每种损失的物理归因可独立诊断——品位错配指向热源种类选择，技术效率指向设备水平，时间匹配指向储热策略。

2. **废热㶲效率最高**（0.86），**燃气锅炉最低**（0.27）。品位匹配（$\eta_{\text{grade}}$）是燃烧源㶲效率低的主导因素——火焰→供温的 Carnot 因子从 0.77 降至 0.25，68% 的㶲在此环节退降。能量效率完全无法捕捉这一损失。

3. **供温可行性矩阵 $\Phi_i(t)$ 与 $\eta_{\text{grade}}[i, t]$ 互补**。$\Phi_i(t)$ 是 0/1 二值可行/不可行判定，$\eta_{\text{grade}}[i, t]$ 是在可行区间内的连续品位匹配度量。两者共同支撑推导 07 的自动㶲级联机制——$\Phi_i(t)$ 排除了不可行热源，$\eta_{\text{grade}}[i, t]$ 量化了可行热源的品位匹配程度，LP 成本最小化选择综合最优的调度方案。

4. **$T_i^{\max}$ 不可替代 $T_i^{\text{source}}$ 用于燃烧源㶲分析**。LP 约束使用 $T_i^{\max}$（管网供温上限），㶲分析须使用 $T_i^{\text{source}}$（热源产热温度）。对燃烧源，两者差异巨大（~400 K vs. ~1200 K），混用将导致 $\eta_{\text{grade}}$ 高估 2 倍以上。非燃烧源可使用 $T_i^{\max}$ 近似 $T_i^{\text{source}}$。

5. **分解框架为竞赛提供第二定律视角的决策支持**。三组分分解使"梯级利用"和"㶲效率最大化"从定性描述转化为可逐源逐时计算的工程指标。前端仪表板可展示每个热源的 $\eta_{\text{grade}}$、$\eta_{\text{tech}}$、$\eta_{\text{time}}$ 及乘积 $\eta_{\text{ex}}$，使评审直观看到品位匹配、技术性能、储热策略的各自贡献。

---

## 参考文献

- Bejan, A. (2016). *Advanced Engineering Thermodynamics* (4th ed.). Wiley. — 第 3 章：㶲分析的热力学基础，包括热量㶲的 Carnot 因子推导和 Gouy–Stodola 定理。
- Szargut, J., Morris, D. R., & Steward, F. R. (1988). *Exergy Analysis of Thermal, Chemical, and Metallurgical Processes*. Hemisphere. — 燃料标准化学㶲参考表；固体燃料化学㶲 ≈ 0.95 LHV 的经验近似（Rant 近似）。
- 吴仲华 (1980s). 总能系统理论（Total Energy System）. — "温度对口，梯级利用"原则的原始出处；热源品位由其工作温度决定，需求品位由末端温度决定——两者 Carnot 因子的差距即不可逆性的度量。
- Linnhoff, B., & Flower, J. R. (1978). Synthesis of heat exchanger networks: I. Systematic generation of energy optimal networks. *AIChE Journal*, 24(4), 633–642. — 夹点分析：热交换网络中夹点两侧热流不可跨越——夹点理论为品位匹配提供了温度区间约束的严格形式。
- Mavrotas, G. (2009). Effective implementation of the ε-constraint method in multi-objective mathematical programming problems. *Applied Mathematics and Computation*, 213(2), 455–465. — 增广 ε-约束法中目标归一化的处理方法，与本文三组分归一化分解的精神一致。
- Tereshchenko, T., & Nord, N. (2015). Uncertainty of the allocation factors of heat and electricity production of combined heat and power plants. *Applied Thermal Engineering*, 76, 462–471. — CHP 热电㶲分配因子的不确定性分析；不同分配方法（能量法、㶲法、替代法）对㶲效率归因的影响。
- 推导 E2（㶲分析基础）：Carnot 因子、㶲效率与能量效率的差异、混合㶲损失、三品位框架。ThermaNexus docs/derivations/physics/E2-exergy-fundamentals.md。
- 推导 07（㶲级联动力学）：供温可行性驱动的自动㶲级联——逐时 $\Phi_i(t)$ 与 LP 成本最小化的涌现性。ThermaNexus docs/derivations/algorithm/07-exergy-grade-dynamics.md。
- 推导 B1（热泵 COP 曲线）：空气源/水源热泵 COP 与供温、环境温度的关系——$\eta_{\text{tech}}$ 计算所需的 COP_actual 和 COP_Carnot 来源。
- 推导 B2（CHP 可行域）：背压/抽凝 CHP 的热电可行域——$T_{\text{source}}$（抽汽温度）和 $\eta_{\text{tech}}$ 的参数依据。
- 推导 B4（燃烧源参数）：锅炉与 CHP 的燃烧温度、燃料㶲因子——$T_{\text{source}}$（火焰温度）和 $\varepsilon_i^{\text{fuel}}$ 的参数依据。

---

*本推导用于竞赛报告附录 A.28，以及正文 §4.4（㶲效率后处理）的工程实现基础。*
