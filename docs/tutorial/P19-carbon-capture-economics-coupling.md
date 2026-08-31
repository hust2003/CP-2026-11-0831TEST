# P19: 碳捕集——物理、经济与耦合分解 (Carbon Capture: Physics, Economics, and Coupling Decomposition)

> 面向：全体队员 · 前置：P4 供热物理、P5 热源与储热、P6 㶲分析、P2 高级 LP · 关联模块：C9 碳捕集约束、推导 G1/29/21

---

## 1 碳捕集物理——化学吸收法

### 1.1 胺法捕集流程

燃烧后化学吸收（post-combustion chemical absorption）是当前唯一达到商业规模（>= 1 MtCO2/yr）的烟气碳捕集路线。30 wt% 单乙醇胺（MEA）作为主吸收剂，其工艺链包含四个环节：

1. **吸收塔**（absorber, ~40 deg C）：烟气与贫液（lean amine, CO2 负载低）逆流接触，CO2 化学结合为氨基甲酸盐：

   $$\mathrm{CO_2 + 2RNH_2 \rightleftharpoons RNH_3^+ + RNHCOO^-}$$

   此反应在低温下正向进行（放热），每摩尔 CO2 消耗 2 摩尔 MEA——一个胺基亲核攻击 CO2，另一个作为质子受体。

2. **贫富液换热器**（cross-flow heat exchanger）：富液（rich amine, 高 CO2 负载, ~40 deg C）与解吸塔底流出的热贫液（~120 deg C）交叉换热，回收显热，减少再沸器蒸汽需求。换热温差 $\Delta T_{\text{approach}} \approx 5$--$10$ K。

3. **解吸塔**（stripper, ~120 deg C）：富液被再沸器蒸汽加热至 ~120 deg C，氨基甲酸盐分解、CO2 释放、MEA 再生。反应逆向进行（吸热），需要持续供入高品位热量。

4. **CO2 压缩**：释放的 CO2（纯度 > 99%）经压缩至 ~11 MPa（超临界管道输送压力），外输至封存或利用终端。

### 1.2 再生热三分量分解（G1）

碳捕集的核心能源代价是**再生热负荷** $Q_{\text{regen}}$——运行成本的最大单项，约占运营成本 50--60%。从物理第一性原理出发，再生热由三个独立分量组成（推导 [G1](../derivations/physics/G1-carbon-capture.md) §2.2）：

**分量一：溶剂显热** $Q_{\text{sens}}$。溶剂从 40 deg C 加热至 120 deg C 的显热：

$$Q_{\text{sens}} = \frac{\dot{m}_{\text{solvent}}}{\dot{m}_{\text{CO_2}}} \cdot c_{p,\text{solvent}} \cdot (T_{\text{stripper}} - T_{\text{absorber}}) = 3 \times 3.5 \times 80 = 840\ \text{kJ/kgCO}_2 = 0.84\ \text{GJ/tCO}_2$$

其中液气比 L/G = 3 kg/kg（现代优化工艺，取贫液负载 ~0.25、富液负载 ~0.48 mol/mol 的优化操作窗口），$c_{p,\text{solvent}} \approx 3.5$ kJ/(kg.K)。

**分量二：汽化热** $Q_{\text{vap}}$。再沸器产生汽提蒸汽，既提供热量又降低气相 CO2 分压驱动解吸。汽提蒸汽与 CO2 的摩尔比 $S/C \approx 4.0$：

$$Q_{\text{vap}} = (S/C) \cdot \frac{\Delta H_{\text{vap,H_2O}}}{M_{\text{CO_2}}} \approx 1.5\ \text{GJ/tCO}_2$$

此为再生热的**最大单一分量**——蒸汽同时扮演热载体和质量传递驱动力的双重角色。

**分量三：脱附反应焓** $Q_{\text{des}}$。氨基甲酸盐中 C--N 键断裂的反应焓——~80 kJ/mol CO2（Jou et al. 1995；Kohl & Nielsen 1997）：

$$Q_{\text{des}} = \frac{80\ \text{kJ/mol}}{0.044\ \text{kg/mol}} \times 10^{-6}\ \text{GJ/kJ} = 1.82\ \text{GJ/tCO}_2$$

此分量在物理上不可削减——任何溶剂改进都无法消除此能量需求，只能通过改变反应路径降低。

三分量合计 4.16 GJ/tCO2。文献对标准 30 wt% MEA 的共识值为 3.5--4.0 GJ/tCO2（Abu-Zahra et al. 2007; IEAGHG 2018）。项目取 $Q_{\text{regen}} = 3.8$ GJ/tCO2（= 1.06 MWh/tCO2）作为标称值——此值已包含贫富液换热器对显热的内部回收（3.8 而非 4.16 的差额）。

### 1.3 热回收与净寄生热

碳捕集再生热的能量品位（~120 deg C 解吸温度，贫液出口 ~55 deg C，蒸汽冷凝液 ~100 deg C）恰与集中供热管网的温度范围重合——这使得再生热的余热可回收注入 DH 系统。Beiron et al.（2023）对 CHP--碳捕集集成系统的过程模拟给出面向 DH 的热回收率 $\eta_{\text{recovery}} = 0.64$--$0.67$。项目取 $\eta_{\text{recovery}} = 0.65$。

**回收链包含两个并联热源**：

- 贫液出口余热（经贫富液换热器后 ~55 deg C）：可注入 DH 回水管（~50 deg C）预热回水
- 蒸汽冷凝液（~100 deg C）：可直接注入 DH 供水管（90--130 deg C）

**净寄生热**：碳捕集对供热系统的净热惩罚为：

$$Q_{\text{parasitic}} = Q_{\text{regen}} \times (1 - \eta_{\text{recovery}}) = 3.8 \times 0.35 = 1.33\ \text{GJ/tCO}_2 = 0.37\ \text{MWh/tCO}_2$$

此 0.37 MWh/tCO2 是 CHP 热输出中不可回收的净扣除——直接减少可供给建筑的热量，形成了"减排 vs. 供热"的物理权衡。

**温度兼容性的季节性**：贫液出口流股（~55 deg C）的热回收仅在 DH 回水温度 <= 50 deg C 时有效（$\Delta T$ 驱动温差 >= 5 K）。严寒期回水温度升高至 55--60 deg C 时，此流股的部分热量不可回收。蒸汽冷凝液（~100 deg C）在所有季节均可回收。LP 模型中 $Q_{\text{parasitic}}$ 取年平均值 0.37 MWh/tCO2，季节偏差通过 MPC 逐时修正（推导 G1 §5 假设 5）。

### 1.4 电力寄生负荷

碳捕集装置的电力消耗（推导 [G1](../derivations/physics/G1-carbon-capture.md) §2.5）：

| 部件 | 电力消耗 (MWh/tCO2) | 物理来源 |
|------|:-------------------:|---------|
| 烟气风机 | 0.03--0.05 | 克服吸收塔填料压降 (~5--10 kPa) |
| 溶剂循环泵 | 0.02--0.03 | 泵送溶剂克服高度差和管道摩擦 |
| CO2 压缩机 | 0.08--0.12 | 压缩 CO2 至 11 MPa（管道输送压力） |
| **合计** | **~0.15** | IEAGHG (2018) |

此电力负荷从 CHP 发电自用电或电网购电中扣除——在 LP 模型中作为电力平衡约束（C11）的附加负荷项。

---

## 2 LP 中的碳捕集建模

### 2.1 约束 C9：碳捕集约束工厂

碳捕集通过约束工厂 C9（`add_carbon_capture_constraints`，位于 `optimization/constraints/_capture.py`）接入 LP 模型。此约束工厂对投资 LP、运行 LP 和 MPC 统一适用。

**变量定义**（推导 G1 §5）：

| 变量 | 符号 | 单位 | 含义 |
|------|------|------|------|
| 捕集量 | $\text{capture}[i, t]$ | tCO2/h | 热源 $i$ 在时段 $t$ 捕获的 CO2 质量 |
| 寄生热抽取 | $Q_{\text{CC}}[i, t]$ | MW | 从 CHP 热输出中抽取的净热量 |
| 电力消耗 | $P_{\text{CC}}[i, t]$ | MW | 碳捕集装置的电力负荷 |

**约束 1：捕集率上限**。捕集的 CO2 不能超过燃烧产生的 CO2（排放因子由推导 B4 提供）：

$$\text{capture}[i, t] \leq \text{CO}_2^{\text{produced}}[i, t] \quad \forall i \in \mathcal{I}_{\text{comb}}, \forall t$$

其中 $\text{CO}_2^{\text{produced}}[i, t] = \text{fuel}[i, t] \cdot \text{EF}_i$。

**约束 2：寄生热与捕集率的关系**：

$$Q_{\text{CC}}[i, t] = \text{capture}[i, t] \times 0.37\ \text{MWh/tCO}_2$$

此线性关系将捕集量映射为 CHP 有效供热量的扣减。

**约束 3：电力平衡**：

$$P_{\text{CC}}[i, t] = \text{capture}[i, t] \times 0.15\ \text{MWh/tCO}_2$$

### 2.2 碳捕集与热平衡的耦合

碳捕集寄生热进入热平衡约束（C2）的源项——作为负的热源出力：

$$Q_{\text{CHP,net}}[i, t] = Q_{\text{CHP,gross}}[i, t] - Q_{\text{CC}}[i, t]$$

CHP 的热输出被分为三个去向：集中供热（$Q_{\text{CHP,net}}$）、碳捕集再生（$Q_{\text{CC}}$）、自耗和损失。

### 2.3 碳质量平衡与 epsilon-约束

碳捕集后的净排放进入 epsilon-约束（P2）：

$$\text{CO}_2^{\text{emitted}} = \text{CO}_2^{\text{produced}} - \text{CO}_2^{\text{captured}}$$

$$\sum_t \text{CO}_2^{\text{emitted}}[t] \leq \varepsilon_k$$

LP 求解器在给定 $\varepsilon_k$ 下自动权衡：在电价高时降低捕集率（节省电力成本），在热需求高峰降低捕集率（释放更多热量给建筑），在碳排放约束紧时提高捕集率。此多维权衡（电价 x 热需求 x 碳排放约束）正是 epsilon-约束 Pareto 分析所捕捉的核心互动。

---

## 3 边际减排成本（MAC）曲线

### 3.1 从 epsilon-约束构造 MAC 曲线

epsilon-约束法（推导 02）求解 $K$ 个排放上限 $\varepsilon_k$ 下的成本最小化问题，得 Pareto 前沿点 $P_k = (C_k, E_k)$。将点按排放升序排列后，边际减排成本定义为（推导 [29](../derivations/algorithm/29-carbon-capture-economics.md) §2.2）：

$$\text{MAC}_k = \frac{C_k - C_{k-1}}{E_{k-1} - E_k} \quad [\text{CNY/tCO}_2]$$

分子为成本增量（CNY/年），分母为减排量（tCO2/年）。$\text{MAC}_k$ 的物理含义：在排放已降至 $E_{k-1}$ 的基础上，再减排 $(E_{k-1} - E_k)$ 吨所需的单位成本。

### 3.2 MAC 与影子价格的关系

epsilon-约束 LP 的排放约束对偶变量 $\pi_k$ 即为排放的影子价格：

$$\pi_k = \frac{\partial C_k}{\partial \varepsilon_k}$$

在 LP 最优解处，$\text{MAC}_k \approx \pi_k$——边际减排成本等于排放约束的影子价格。当 $K$ 足够大（epsilon 步长足够细），差分趋近导数。

这一等价性赋予 MAC 曲线直接的碳市场含义：若碳价为 $P_{\text{carbon}}$，则影子价格 $\pi_k \leq P_{\text{carbon}}$ 时进一步减排的成本低于买碳配额——系统应优先自主减排。

### 3.3 MAC 曲线的三段结构

对北京规模的集中供热系统（|I| = 8--14, |Z| = 4--6），MAC 曲线呈现典型的"冰球杆"形状：

| 减排区间 | 累计减排比例 | MAC 范围 (CNY/tCO2) | 主导技术 |
|----------|:------------:|:-------------------:|----------|
| 第一段 | 0--10% | < 50 | 燃料切换：煤 -> 气，锅炉效率提升 |
| 第二段 | 10--30% | 100--300 | 热泵部署 + CHP 效率优化 + 储热调度 |
| 第三段 | > 30% | > 500 | 碳捕集 + 深度电气化 + 绿氢掺混 |

MAC 的非线性增长反映减排的物理层级：低成本方案（燃料切换、热泵）耗尽后，碳捕集成为唯一可进一步削减排放的技术，边际成本跳升。第一、二段已在当前中国碳价（~80 CNY/tCO2）下经济可行；第三段——碳捕集——需要碳价进一步上升。

### 3.4 MAC 曲线的政策用途

1. **碳价对标**：在 MAC 曲线上水平划线 $y = P_{\text{carbon}}$，交点左侧的减排量"经济上应由碳市场驱动"，交点右侧的减排量"应由政策强制驱动"。
2. **碳捕集触发点识别**：MAC 曲线第三段的起点（~30% 减排）标记了碳捕集成为经济最优选项的阈值。
3. **碳价路径规划**：若碳价从当前 ~80 CNY 上升至 ~250 CNY，MAC 曲线第三段将落入经济自主减排区。

---

## 4 盈亏平衡碳价

### 4.1 平准化成本模型

碳捕集的平准化减排成本（levelized cost of CO2 captured, LCOC）由三个分量组成（推导 [29](../derivations/algorithm/29-carbon-capture-economics.md) §3）：

$$C_{\text{CC}} = C_{\text{capex}}^{\text{annual}} + C_{\text{heat}} + C_{\text{O\&M}}$$

**年化投资成本**：

$$C_{\text{capex}}^{\text{annual}} = \frac{\text{CRF} \cdot \text{CAPEX}}{\eta_{\text{capture}} \cdot \text{CF} \cdot 8760}$$

其中 CAPEX ~650 CNY/(tCO2/yr)（MEA 装置单位投资），CRF = 0.0802（$r=5\%$, $L=20$ 年），CF = 0.5（供热季运行容量因子），$\eta_{\text{capture}} = 0.9$。代入得 $C_{\text{capex}}^{\text{annual}} \approx 100$ CNY/tCO2。

**再生热成本**：从 CHP 抽取的净寄生热 $Q_{\text{parasitic}} = 1.33$ GJ/tCO2 按热价计：

$$C_{\text{heat}} = Q_{\text{parasitic}} \cdot p_{\text{heat}} = 1.33 \times 30 \approx 40\ \text{CNY/tCO}_2$$

其中 $p_{\text{heat}} = 30$ CNY/GJ（CHP 供热季边际热价）。若无热回收（$\eta_{\text{recovery}} = 0$），热成本将升至 114 CNY/tCO2——热回收是碳捕集经济性的决定性因素。

**运维成本**：$C_{\text{O\&M}} \approx 40$ CNY/tCO2（溶剂补充 + 电力 + 人工维护）。

**汇总**：

| 成本分量 | 中值 (CNY/tCO2) |
|----------|:----------------:|
| $C_{\text{capex}}^{\text{annual}}$ | 100 |
| $C_{\text{heat}}$（含热回收） | 40 |
| $C_{\text{O\&M}}$ | 40 |
| **合计** $C_{\text{CC}}$ | **180** |

### 4.2 盈亏平衡碳价

令碳捕集装置的 NPV = 0，解得盈亏平衡碳价（推导 29 §5.2）：

$$P_{\text{carbon}}^{\text{BE}} = C_{\text{capex}}^{\text{annual}} + C_{\text{heat}} + C_{\text{O\&M}} + C_{\text{TS}}$$

其中 $C_{\text{TS}}$ 为 CO2 运输/封存费（就地利用时为 0）。

| 场景 | $P_{\text{carbon}}^{\text{BE}}$ (CNY/tCO2) |
|------|:------------------------------------------:|
| 基准（CHP 废热 + 热回收） | **180** |
| 基准 + 运输封存 | 230--280 |
| 无热回收（余热排空） | 254 |
| 先进溶剂 + 学习效应 | 147 |

### 4.3 与中国碳市场的对比

当前中国全国碳市场均价 ~70--80 CNY/tCO2，碳捕集盈亏平衡 ~180 CNY/tCO2——差距约 2.4x。碳捕集在当前碳价下不具备经济性。但三个趋势正在缩小差距：

1. **碳价上涨**：中国碳价年均增速 ~8%/yr，2035 年预计 ~160 CNY，2040 年 ~235 CNY。
2. **成本下降**：碳捕集技术学习率约 10%（累计装机每翻一倍 CAPEX 降 10%），全球装机从 50 MtCO2/yr 增至 500 MtCO2/yr 可降 CAPEX ~30%。
3. **利用收益显现**：CO2 利用（温室施肥、微藻、合成甲醇）可提供 50--100 CNY/tCO2 的等效收益。

**交叉点预估**：综合碳价 8%/yr 增长和 CC 成本 3%/yr 下降，$P_{\text{carbon}}$ 与 $P_{\text{carbon}}^{\text{BE}}$ 的交叉点预计出现在 2035--2040 年（推导 29 §5.3）。

### 4.4 热回收三分量贡献的经济核算

G1 将再生热分解为三个物理分量，各分量的回收属性不同（推导 29 §4.1）：

| 分量 | 数值 (GJ/tCO2) | 回收方式 | 回收率 | 经济归属 |
|------|:--------------:|----------|:------:|----------|
| $Q_{\text{sens}}$ 显热 | 0.84 | 贫富液换热器（内部回收） | ~94% | 已隐含在 $Q_{\text{regen}} = 3.8$ 中 |
| $Q_{\text{vap}}$ 汽化热 | 1.5 | 蒸汽冷凝液注入 DH 供水 | 80--90% | 贡献 DH 回收热量的 ~60% |
| $Q_{\text{des}}$ 脱附反应焓 | 1.82 | 不可回收（化学键能） | 0% | 碳捕集热成本的物理下限 |

DH 回收热量 $Q_{\text{recovered}} \approx 2.5$ GJ/tCO2 产生的热收益为 $2.5 \times 30 = 75$ CNY/tCO2——将毛热成本从 114 CNY 削减至 ~40 CNY。**热回收是碳捕集经济可行的必要条件**（推导 29 §4.2）。

---

## 5 碳捕集与㶲分析的关联

### 5.1 再生热的品位代价

碳捕集再生热要求 $T \geq 120$ deg C——这是高品位热，本可用于 CHP 发电。从㶲分析（P6）视角看，在环境温度 $T_0 = 273$ K 时，120 deg C（393 K）热量的卡诺因子为：

$$\eta_{\text{Carnot}} = 1 - \frac{273}{393} = 0.305$$

即每 MWh 再生热中有 ~305 kWh 本可转化为电力——这部分电力被"牺牲"以驱动 CO2 解吸。碳捕集的㶲成本 = 捕获每吨 CO2 损失的发电能力。

由此可定义碳捕集的**㶲效率**：

$$\eta_{\text{exergy}}^{\text{CC}} = \frac{\text{captured CO}_2\text{ 的减排价值}}{\text{再生热的㶲损失} + \text{电力消耗}}$$

这一指标不进入 LP 目标函数，但在解释 LP 解的调度模式时有用：电价高时 LP 自动降低捕集率——因为此时牺牲的电力机会成本高。

### 5.2 与 TCES 的品位竞争

热化学储热（TCES, P5 §2.4）的充热过程要求热源温度 >= 150 deg C——与碳捕集再生热竞争同一品位的热源。当碳捕集和 TCES 同时启用时，LP 必须分配稀缺的高品位 CHP 抽汽在两者之间：

- 分配给碳捕集 -> 减少排放，但减少可储热量
- 分配给 TCES -> 提高储热灵活性，但排放增加

这一竞争关系的数学表达见约束 C9 和 C12 的联合激活——两类约束共享同一热源集合的出力上限。LP 求解器在成本最小化目标下自动分配高品位热，分配的均衡点取决于：电价（影响发电 vs. 捕集的机会成本）、碳排放约束的松紧（$\varepsilon_k$ 值）、储热的季节性价值（跨日/跨周 SOC 调度）。

简言之：**碳捕集消耗高品位热以减少排放；TCES 消耗高品位热以增加灵活性。两者构成热-电-碳耦合的核心权衡。**

---

## 6 热-电-碳耦合分解

### 6.1 三块耦合结构

当碳捕集 + TCES + CHP 全部启用时，LP 有三个耦合子系统（推导 [21](../derivations/algorithm/21-cc-tces-coupling-decomposition.md) §1）：

$$\min_{x_T, x_E, x_C} \quad c_T^\top x_T + c_E^\top x_E + c_C^\top x_C$$

$$\text{s.t.} \quad A_T x_T \leq b_T \qquad \text{(热力约束)}$$

$$A_E x_E \leq b_E \qquad \text{(电力约束)}$$

$$A_C x_C \leq b_C \qquad \text{(碳约束)}$$

$$A_{TE} x_T + A_{ET} x_E = 0 \qquad \text{(热-电耦合)}$$

$$A_{TC} x_T + A_{CT} x_C = 0 \qquad \text{(热-碳耦合)}$$

**关键结构特性**：耦合仅存在于热--电和热--碳之间——不存在直接的电力--碳耦合。热力块是三个块的枢纽：CHP 热输出决定发电量（热-电），燃料燃烧同时产生热和碳排放（热-碳），电力与碳之间通过热力间接关联。

### 6.2 耦合强度估计

推导 31（耦合强度系数）从物理量级估计了各耦合强度 $\lambda_{XY} = \|A_{XY}\| / \|A_X\|$：

- $\lambda_{TE} \approx 0.6$：CHP 背压约束将热输出映射为发电量
- $\lambda_{ET} \approx 0.4$：电平衡中泵功率与 CHP 发电依赖热力调度
- $\lambda_{TC} \approx 0.3$：碳排放约束中燃料消耗正比于热输出
- $\lambda_{CT} \approx 0.1$：碳捕集热回收反向影响热平衡（量级较小）

**热-电耦合是强耦合（逐时）**：每个时刻的 CHP 热输出直接影响该时刻的发电量——耦合贯穿全部 3624 小时。**碳耦合是弱耦合（年度）**：排放约束是全年总量约束——不逐时耦合，只在全局层面约束全年排放总量。

这一时间尺度的差异决定了分解策略：热+电联合求解，碳作为外环迭代。

### 6.3 Gauss-Seidel 分解算法

在第 $k$ 次迭代中，按以下顺序依次求解三个子问题（推导 21 §2）：

**Step 1 —— 热力子问题**：固定 $x_E^{(k)}, x_C^{(k)}$，求解 $x_T^{(k+1)}$

**Step 2 —— 电力子问题**：固定 $x_T^{(k+1)}, x_C^{(k)}$，求解 $x_E^{(k+1)}$

**Step 3 —— 碳子问题**：固定 $x_T^{(k+1)}, x_E^{(k+1)}$，求解 $x_C^{(k+1)}$

**Step 4 —— 收敛检验**：$\|x^{(k+1)} - x^{(k)}\|_\infty < \varepsilon$

碳子问题极小（碳排放变量仅包括各热源排放量和碳捕集率，对应单一全局碳约束），求解时间 < 0.1 s。

### 6.4 收敛性

推导 21 定理 1 证明：当耦合矩阵的谱半径 $\rho < 1$ 时，Gauss-Seidel 迭代线性收敛。代入耦合强度估计值：

$$\rho \leq \max(\lambda_{TE} \cdot \lambda_{ET},\; \lambda_{TC} \cdot \lambda_{CT})^{1/2} = \max(0.24, 0.03)^{1/2} \approx 0.49 < 1$$

谱半径严格小于 1，收敛性有保证。理论上界约 20 次迭代（$\varepsilon = 10^{-6}$）。实践中因 LP 最优基在耦合参数小扰动下保持稳定，经验收敛仅需 **3--5 次迭代**。

### 6.5 分解与整体求解的盈亏平衡

在竞赛规模（|I| <= 14, |Z| <= 6）下，整体 LP 明确更优：

| 迭代次数 | 分解总时间 | 整体求解 | 分解/整体 |
|:--------:|:----------:|:--------:|:---------:|
| 3 | 105 s | 60 s | 1.75x |
| 5 | 175 s | 60 s | 2.92x |

分解的优势区间在于超大城市场景（|Z| > 20, |I| > 30）或内存受限——此时整体问题可能超出单机内存，子问题可分别加载至不同节点。

**竞赛阶段的实际建议**（推导 21 §5）：使用整体 LP。Gauss-Seidel 分解作为扩展路径记录在案，触发条件为全问题变量数 > 500K 或单次 LP 求解内存 > 16 GB。

---

## 7 在项目代码中的位置

| 模块 | 文件 | 状态 | 说明 |
|------|------|:----:|------|
| 碳捕集物理 | `thermanexus/physics/capture_unit.py` | 已完成 | `CarbonCaptureUnit` 类——再生热、电耗、热回收系数 |
| 碳捕集约束 | `thermanexus/optimization/constraints/_capture.py` | 桩代码 | C9：再生热 + 电耗约束 |
| 碳捕集经济 | `thermanexus/optimization/constraints/_carbon_capture.py` | 桩代码 | 碳捕集经济扩展（捕集成本进入目标函数） |
| 耦合分解框架 | `thermanexus/optimization/coupling.py` | 规划中（Sprint 5-6） | 块坐标下降框架（~80 行） |
| 碳捕集子 LP | `thermanexus/optimization/capture_subproblem.py` | 规划中（Sprint 5-6） | CC 子 LP（~60 行） |
| TCES 子 LP | `thermanexus/optimization/tces_subproblem.py` | 规划中（Sprint 5-6） | TCES 子 LP（~60 行） |
| MAC 曲线分析 | `thermanexus/analysis/capture.py` | 桩代码 | MAC 曲线 + 盈亏平衡碳价计算 |

推导文档：
- `docs/derivations/physics/G1-carbon-capture.md` —— MEA 再生热三分量分解与热回收
- `docs/derivations/algorithm/29-carbon-capture-economics.md` —— MAC 曲线与盈亏平衡碳价
- `docs/derivations/algorithm/21-cc-tces-coupling-decomposition.md` —— 热-电-碳 Gauss-Seidel 分解
- 关联：P2（epsilon-约束 Pareto）、P6（㶲分析）、P5（CHP 与 TCES）、架构文档 §3.3.3（碳捕集单元）

---

## 8 习题

**(a)** 某 CHP 机组燃煤烟气排放 500 tCO2/h。以 90% 捕集率运行，再生热 3.0 GJ/tCO2，热回收率 65%。计算：(i) 每小时捕获的 CO2 量 [tCO2/h]；(ii) 净寄生热 [GJ/h]；(iii) 净寄生热占 CHP 热输出百分比（CHP 热输出 = 400 MW = 1440 GJ/h）。

**(b)** 当前中国碳市场碳价 ~80 CNY/tCO2。碳捕集盈亏平衡碳价 ~350 CNY/tCO2（保守场景）。LP 是否应启用碳捕集？碳价升至何值时碳捕集变得经济可行？碳价从 80 升至 500 CNY/tCO2 的过程中，Pareto 前沿的形态如何变化？（提示：MAC 曲线的三段结构给出了什么信息？）

**(c)** 解释为什么热-电耦合是"强耦合"（每小时都耦合）而碳耦合是"弱耦合"（仅年度总量约束耦合）。这一差异如何影响 Gauss-Seidel 分解策略？
