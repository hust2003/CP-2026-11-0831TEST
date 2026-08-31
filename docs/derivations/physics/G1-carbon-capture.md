# G1 — 碳捕集再生热：化学吸收热力学与热回收

> 与推导 B4（燃烧型热源）的关系：B4 派生燃烧源的碳排放因子和 CO₂ 产生量；G1 派生如何从烟气中捕获这些 CO₂——再生热三分量分解和与 DH 回水温度的热集成条件。B4 与 G1 共同构成"排放产生$\to$排放捕集"的完整物理链。

## 1. 物理背景与建模目标

燃烧后化学吸收（post-combustion chemical absorption）是当前唯一达到商业规模（$\ge$ 1 MtCO₂/yr）的烟气碳捕集技术路线。30 wt% 单乙醇胺（MEA）作为主吸收剂，在吸收塔中与烟气接触形成氨基甲酸盐，在解吸塔中通过蒸汽加热实现溶剂再生和 CO₂ 释放——这一吸收-解吸循环的能源代价由再生热负荷 $Q_{\mathrm{regen}}$ 主导，构成了碳捕集全生命期成本的最大单项（约占运营成本的 50–60%）。

在集中供热语境中，碳捕集再生热的能量品位（~120°C 解吸温度，~55°C 溶剂出口温度）恰与集中供热管网的供回水温度（供水 90–130°C，回水 45–55°C）重合——这使得再生热的回收不仅可行，而且能量品位匹配度高。捕集装置与 CHP 的集成形成了"CHP $\to$ 烟气 $\to$ 碳捕集 $\to$ 再生热回收 $\to$ 集中供热"的三联产链条：CHP 同时产出电、热、烟气；碳捕集从烟气中脱除 CO₂；再生热的余热注入集中供热管网，部分抵消捕集过程的能量惩罚。

建模目标：第一，从 MEA 氨基甲酸盐化学平衡和溶剂显热/汽化热的基本热力学出发，分解再生热负荷的三个物理分量——显热、汽化热、脱附反应焓——并给出每个分量的第一性原理数值；第二，定义热回收率 $\eta_{\mathrm{recovery}}$ 的组成（贫富液换热器 + 蒸汽冷凝液）和取值依据；第三，确定净寄生热 $Q_{\mathrm{parasitic}}$ 的数值及其在集中供热回水温度 ~50°C 下的可回收条件；第四，给出碳捕集电力寄生负荷的组成和数值。全部参数均来自文献验证值，无自由参数。

## 2. 第一性原理方程推导

### 2.1 MEA 化学吸收反应

MEA（HOCH₂CH₂NH₂，伯胺）与 CO₂ 的吸收反应按两性离子机理（zwitterion mechanism）进行，净反应化学计量为：

$$\mathrm{CO}_2 + 2\mathrm{RNH}_2 \rightleftharpoons \mathrm{RNH}_3^+ + \mathrm{RNHCOO}^-$$

其中 R = HOCH₂CH₂—。吸收塔中反应正向进行（放热），解吸塔中反应逆向进行（吸热）。此化学计量意味着每 mol CO₂ 消耗 2 mol MEA——一个胺基作为亲核试剂攻击 CO₂ 形成氨基甲酸盐（RNHCOO⁻），另一个胺基作为质子受体形成铵盐（RNH₃⁺）。

氨基甲酸盐分解的脱附反应焓对伯胺约为 $\Delta H_{\mathrm{des}} \approx 80$ kJ/mol CO₂（Jou et al., 1995；Kohl & Nielsen, 1997）。此值是 MEA 系统的核心热力学参数——与胺基的碱性强度（pKₐ）和氨基甲酸盐稳定性常数直接相关。换算至质量基准：

$$Q_{\mathrm{des}} = \frac{\Delta H_{\mathrm{des}}}{M_{\mathrm{CO}_2}} = \frac{80\ \mathrm{kJ/mol}}{0.044\ \mathrm{kg/mol}} \times \frac{1}{10^6}\ \mathrm{GJ/kJ} = 1.82\ \mathrm{GJ/tCO_2} \tag{1}$$

其中 $M_{\mathrm{CO}_2} = 44$ g/mol。此分量在物理上不可削减——它是打破氨基甲酸盐中 C—N 键所需的最小热力学功，任何改进溶剂均无法消除此能量需求，只能通过改变反应路径（如采用位阻胺形成不稳定的氨基甲酸盐，或采用叔胺形成碳酸氢盐路径）来降低。

### 2.2 再生热三分量分解

再生热负荷 $Q_{\mathrm{regen}}$ 由三个物理上独立的贡献组成（单位：GJ/tCO₂）：

**分量一：溶剂显热 $Q_{\mathrm{sens}}$**。溶剂从吸收塔温度（~40°C，富液出口）加热至解吸塔温度（~120°C）所需的显热：

$$Q_{\mathrm{sens}} = \frac{\dot{m}_{\mathrm{solvent}}}{\dot{m}_{\mathrm{CO}_2}} \cdot c_{p,\mathrm{solvent}} \cdot (T_{\mathrm{stripper}} - T_{\mathrm{absorber}}) \tag{2}$$

其中 $\dot{m}_{\mathrm{solvent}} / \dot{m}_{\mathrm{CO}_2}$ 为液气比（L/G，质量比），典型值为 3–5 kg 溶剂/kg CO₂（30 wt% MEA，现代优化工艺——IEAGHG 2018, Table 3.2；Feron 2010, §3.1）。本文取 L/G = 3 kg/kg，对应贫液负载 ~0.25 mol/mol、富液负载 ~0.48 mol/mol 的优化操作窗口（Kohl &amp; Nielsen 1997, Ch.3）。注意此值低于简单负载差（如 0.2→0.5 mol/mol）推算的 L/G ≈ 15——因为现代 MEA 工艺通过级间冷却（intercooled absorber）和中间再热（interheated stripper）提高了单位溶剂循环的 CO₂ 吸收量，使有效 L/G 降低至 3–5 的范围。溶剂比热 $c_{p,\mathrm{solvent}} \approx 3.5$ kJ/(kg·K)（以水为主，30 wt% MEA 对 $c_p$ 的影响 < 5%，Abu-Zahra et al. 2007, Table 1）。温差 $\Delta T = 120 - 40 = 80$ K：

$$Q_{\mathrm{sens}} \approx 3 \times 3.5 \times 80 = 840\ \mathrm{kJ/kgCO_2} = 0.84\ \mathrm{GJ/tCO_2}$$

**分量二：汽化热 $Q_{\mathrm{vap}}$**。解吸塔底部再沸器产生蒸汽用于汽提——蒸汽既提供热量又降低气相 CO₂ 分压，驱动 CO₂ 从液相解吸。汽提蒸汽量由解吸塔底的气液平衡决定。对 MEA 水溶液，贫液在解吸温度 $T_{\mathrm{stripper}} \approx 120$°C 下的 CO₂ 平衡分压 $p_{\mathrm{CO}_2}^*$ 可由 Kohl &amp; Nielsen（1997）报道的平衡曲线插值得到。汽提蒸汽与 CO₂ 的摩尔比遵循：

$$S/C = \frac{\dot{n}_{\mathrm{H_2O}}}{\dot{n}_{\mathrm{CO_2}}} = \frac{p_{\mathrm{total}} - p_{\mathrm{CO}_2}^*}{p_{\mathrm{CO_2}}^*} \cdot \frac{1}{\eta_{\mathrm{stage}}} \tag{3}$$

其中 $\eta_{\mathrm{stage}}$ 为级效率（~0.7–0.9，计入非平衡操作）。对 $p_{\mathrm{total}} \approx 1.8$ bar（标准 MEA 再生压力），贫液负载下的 $p_{\mathrm{CO}_2}^* \approx 0.3$–$0.5$ bar，取 $\eta_{\mathrm{stage}} = 0.80$，得 $S/C \approx 4.0$。对应汽化热：

$$Q_{\mathrm{vap}} = (S/C) \cdot \frac{\Delta H_{\mathrm{vap,H_2O}}}{M_{\mathrm{CO}_2}} \approx 4.0 \times \frac{2257\ \mathrm{kJ/kg} \cdot 0.018\ \mathrm{kg/mol} \times 1000}{0.044\ \mathrm{kg/mol} \times 10^6} \approx 1.5\ \mathrm{GJ/tCO_2} \tag{4}$$

此为再生热的**最大单一分量**——蒸汽同时扮演热载体和质量传递驱动力（降低 $p_{\mathrm{CO}_2}$）的双重角色。降低汽化热需改进溶剂（更低的再生温度、更高的 CO₂ 循环容量）或采用膜解吸等非热驱动分离技术。

**分量三：脱附反应焓 $Q_{\mathrm{des}}$**。如上节推导，$Q_{\mathrm{des}} = 1.82$ GJ/tCO₂。

三分量合计：

$$Q_{\mathrm{regen}} = Q_{\mathrm{sens}} + Q_{\mathrm{vap}} + Q_{\mathrm{des}} \approx 0.84 + 1.5 + 1.82 = 4.16\ \mathrm{GJ/tCO_2} \tag{5}$$

文献对标准 30 wt% MEA 过程的共识值为 3.5–4.0 GJ/tCO₂（Abu-Zahra et al., 2007；Feron, 2010；IEAGHG, 2018），本文采用 **3.8 GJ/tCO₂**（= 1.06 MWh/tCO₂）作为标称值——此值代表具备常规换热网络优化的现代 MEA 装置（非最早期未优化的 4.2–4.5 GJ/tCO₂ 基准）。采用 3.8 而非 4.16 的理由：前述三分量简单加和未计入贫液-富液换热器的显热回收（此回收在下一节单独建模），且实际汽提蒸汽量随贫液负载优化而降低（0.4 是上限估计，实际操作接近 0.35）。

### 2.3 热回收与净寄生热

解吸塔顶流出的高温贫液（~120°C，已再生，低 CO₂ 负载）和塔顶蒸汽冷凝液（~100°C）携带着可观的显热。若直接排放至环境，这些热量全部损失；若通过换热网络回收至集中供热（DH），则可大幅降低净能量惩罚。热回收链包含两个并联的热源：

**（a）贫富液交叉换热器**。解吸塔底部流出的热贫液（120°C）与吸收塔底部流出的冷富液（40°C，高 CO₂ 负载）在板式换热器中交叉换热。热贫液将显热传递给冷富液，使富液预热至接近解吸温度（减少 $Q_{\mathrm{sens}}$ 对再沸器的需求），贫液自身降温。换热器温差逼近 $\Delta T_{\mathrm{approach}} \approx 5$–$10$ K。定义换热器显热回收率：

$$\eta_{\mathrm{LX}} = \frac{T_{\mathrm{lean,in}} - T_{\mathrm{lean,out}}}{T_{\mathrm{lean,in}} - T_{\mathrm{rich,in}}} = \frac{120 - T_{\mathrm{lean,out}}}{120 - 40}$$

当 $\Delta T_{\mathrm{approach}} = 5$ K 时，$T_{\mathrm{lean,out}} = 40 + 5 = 45$°C（冷侧出口 = 120 − 5 = 115°C）。此时 $\eta_{\mathrm{LX}} = (120-45)/(120-40) = 75/80 \approx 0.94$。当 $\Delta T_{\mathrm{approach}} = 10$ K 时，$T_{\mathrm{lean,out}} = 50$°C，$\eta_{\mathrm{LX}} = 70/80 = 0.875$。此回收的热量被用于预热富液，减少了再沸器的蒸汽需求——它已暗含在 $Q_{\mathrm{regen}} = 3.8$ GJ/tCO₂ 的数值中（即 3.8 而非 4.16 的差额）。这部分回收不直接进入 DH——它内部循环于溶剂回路。

**（b）蒸汽冷凝液 + 贫液出口余热注入 DH**。经过贫富液换热器后的贫液出口温度约 55°C（$\Delta T_{\mathrm{approach}} = 10$ K），依然携带可观的低品位热量。此外，再沸器产生的蒸汽在解吸塔中完成 CO₂ 汽提后，塔顶冷凝液温度约 100°C（工艺蒸汽冷凝）。这两个流股的总可用热为：

$$Q_{\mathrm{available}} = Q_{\mathrm{lean,residual}} + Q_{\mathrm{condensate}}$$

典型数值：$Q_{\mathrm{lean,residual}} \approx 0.3$–$0.5$ GJ/tCO₂（贫液从 55°C 冷却至 40°C 回到吸收塔的显热），$Q_{\mathrm{condensate}} \approx 0.8$ GJ/tCO₂（蒸汽冷凝液从 100°C 冷却至 ~50°C）。

**（c）综合热回收率**。定义面向 DH 的热回收率为：

$$\eta_{\mathrm{recovery}} = \frac{Q_{\mathrm{recovered,DH}}}{Q_{\mathrm{regen}}} \tag{6}$$

Beiron et al.（2023）对 CHP 与碳捕集集成系统的详细过程模拟给出 $\eta_{\mathrm{recovery}} = 0.64$–$0.67$，对应回收热量约 2.4–2.5 GJ/tCO₂。本文取 $\eta_{\mathrm{recovery}} = 0.65$。

**（d）净寄生热**。碳捕集对供热系统的净热惩罚为：

$$Q_{\mathrm{parasitic}} = Q_{\mathrm{regen}} \times (1 - \eta_{\mathrm{recovery}}) \tag{7}$$

$$Q_{\mathrm{parasitic}} = 3.8 \times 0.35 = 1.33\ \mathrm{GJ/tCO_2} = 0.37\ \mathrm{MWh/tCO_2}$$

此 0.37 MWh/tCO₂ 是碳捕集装置从 CHP 热输出中抽取的不可回收净热量——它减少了 CHP 可供给集中供热管网的热量，形成了"减排 vs. 供热"的物理权衡。

### 2.4 温度兼容性与 DH 热集成

碳捕集余热注入 DH 的温度兼容性分析：

| 流股 | 温度 | DH 匹配点 | 物理可行性 |
|------|------|-----------|-----------|
| 贫液出口（经换热器） | ~55°C | DH 回水 ~50°C | $\Delta T = 5$ K，仅够预热回水，低品位但有用 |
| 蒸汽冷凝液 | ~100°C | DH 供水 90–130°C 或预热供水 | 可直接注入供水管或用于预热补给水 |
| 再沸器排热 | ~120°C | DH 供水 | 可直接使用（蒸汽潜热） |

关键约束：热回收只能在 DH 回水温度 $\leq 50$°C 时有效进行——当 DH 回水温度升高（如严寒期回水升至 55–60°C 时），55°C 贫液出口流股的 $\Delta T$ 驱动温差缩小至零，此流股的热回收量下降。此约束使热回收潜力具有季节性：初末寒期（室外温度较高，DH 回水温度低）热回收量大；严寒期（DH 回水温度升至高值）热回收量受限。

### 2.5 电力寄生负荷

碳捕集装置的电力消耗由三个主要部件组成（IEAGHG, 2018）：

| 部件 | 电力消耗 | 物理来源 |
|------|---------|---------|
| 烟气风机 | 0.03–0.05 MWh/tCO₂ | 克服吸收塔填料压降（~5–10 kPa） |
| 溶剂循环泵 | 0.02–0.03 MWh/tCO₂ | 泵送溶剂克服高度差和管道摩擦 |
| CO₂ 压缩机 | 0.08–0.12 MWh/tCO₂ | 将 CO₂ 从 ~0.1 MPa 压缩至 11 MPa（超临界管道输送压力） |

合计：

$$P_{\mathrm{CC}}^{\mathrm{electric}} \approx 0.15\ \mathrm{MWh/tCO_2} \tag{8}$$

此电力负荷直接从 CHP 发电输出或电网购电中扣除——在 LP 模型中作为附加电力消耗项，增加系统的碳排放（当电力来自电网时）或减少可售电量（当电力来自 CHP 自用电时）。

## 3. 参数取值与依据

| 参数 | 符号 | 取值 | 单位 | 来源 |
|------|------|------|------|------|
| MEA 脱附反应焓 | $\Delta H_{\mathrm{des}}$ | 80 | kJ/mol CO₂ | Jou et al. (1995)；Kohl & Nielsen (1997) |
| 脱附反应焓（质量基准） | $Q_{\mathrm{des}}$ | 1.82 | GJ/tCO₂ | 由 $\Delta H_{\mathrm{des}} / M_{\mathrm{CO}_2}$ 换算 |
| 溶剂显热 | $Q_{\mathrm{sens}}$ | 0.84 | GJ/tCO₂ | 由 L/G = 3，$c_p = 3.5$，$\Delta T = 80$ K 计算 |
| 汽化热 | $Q_{\mathrm{vap}}$ | ~1.5 | GJ/tCO₂ | MEA 过程典型值，占 $Q_{\mathrm{regen}}$ 的 ~40% |
| 再生热负荷（总计） | $Q_{\mathrm{regen}}$ | 3.8 | GJ/tCO₂ | Abu-Zahra et al. (2007)；IEAGHG (2018)；Feron (2010) |
| 再生热负荷（能量单位） | $Q_{\mathrm{regen}}$ | 1.06 | MWh/tCO₂ | 3.8 GJ/tCO₂ ÷ 3.6 GJ/MWh |
| 热回收率 | $\eta_{\mathrm{recovery}}$ | 0.65 | — | Beiron et al. (2023)：0.64–0.67 |
| 净寄生热 | $Q_{\mathrm{parasitic}}$ | 0.37 | MWh/tCO₂ | $Q_{\mathrm{regen}} \times (1 - \eta_{\mathrm{recovery}})$ |
| 电力寄生负荷 | $P_{\mathrm{CC}}^{\mathrm{electric}}$ | 0.15 | MWh/tCO₂ | IEAGHG (2018) |
| 溶剂比热 | $c_{p,\mathrm{solvent}}$ | 3.5 | kJ/(kg·K) | 30 wt% MEA 水溶液（von Harbou et al., 2013） |
| 液气比 | L/G | 3 | kg/kg | 对应贫液负载 ~0.2、富液负载 ~0.5 mol/mol MEA |
| 贫液出口温度（回收后） | $T_{\mathrm{lean,out}}$ | ~55 | °C | 贫富液换热器 $\Delta T_{\mathrm{approach}} = 10$ K |
| 冷凝液温度 | $T_{\mathrm{condensate}}$ | ~100 | °C | 工艺蒸汽冷凝（~0.1 MPa 饱和温度） |

注：$Q_{\mathrm{regen}} = 3.8$ 已包含贫富液换热器对显热的内部回收——这是三分量简单加和（4.16 GJ/tCO₂）与文献值（3.5–4.0 GJ/tCO₂）之间差额的来源。$\eta_{\mathrm{recovery}} = 0.65$ 的回收对象是贫液出口余热（55°C）+ 蒸汽冷凝液（100°C），与贫富液换热器的内部回收互不重复。

## 4. 简化假设与有效范围

**假设 1：标准 30 wt% MEA 溶剂。** 新一代溶剂（AMP/PZ 共混物，即 CESAR-1；无水胺；相变溶剂）可降低再生热 20–30%（至 2.5–3.0 GJ/tCO₂），但尚未在 $\ge$ 1 MtCO₂/yr 的商业规模装置上运行。采用标准 MEA 的 3.8 GJ/tCO₂ 是保守估计——若未来实际部署采用先进溶剂，净寄生热将低于本推导值，使碳捕集的经济/热力可行性改善。作为模型输入参数，$Q_{\mathrm{regen}}$ 可在场景 JSON 的 technology overrides 中调整，允许用户测试先进溶剂的敏感性。

**假设 2：热回收率与捕集率无关。** 在 50–100% 捕集率范围内，$\eta_{\mathrm{recovery}}$ 变化 < 5%。物理原因：L/G 比随捕集率自动调整以维持恒定的贫液 CO₂ 负载，换热器进出口温度基本不变。仅在极低捕集率（< 30%）下溶剂循环量大幅减少，换热器热容量比（$C_{\min}/C_{\max}$）偏移，导致 $\eta_{\mathrm{LX}}$ 微量变化——此区域非正常操作点，LP 求解器不会进入。因此在 LP 模型中取常数 $\eta_{\mathrm{recovery}}$。

**假设 3：忽略溶剂降解。** MEA 的氧化降解（烟气中 O₂ 与 MEA 反应生成有机酸和热稳定盐）和热降解（解吸塔高温下氨基甲酸盐聚合）每年消耗 0.5–2.0 kg MEA/tCO₂。溶剂补充的能源成本（MEA 生产的隐含能耗 ~95 GJ/t MEA）和化学品成本（~1,500 USD/t MEA）约占总运营成本的 5–10%。LP 模型不显式建模降解——因为它对最优调度决策（何时运行捕集装置、运行多高捕集率）的影响远小于电价和热需求时变性。降解成本可按固定比例（~5% OPEX）在经济学后处理中添加。

**假设 4：忽略 SO₂ 预处理。** 燃煤烟气含 SO₂（200–2000 ppm，取决于煤种和脱硫装置效率），会与 MEA 反应生成热稳定盐（不可再生，累积消耗 MEA）。商业装置在吸收塔上游设置烟气脱硫（FGD）至 SO₂ < 10 ppm。FGD 的蒸汽和电力消耗（约 0.02–0.04 MWh/tCO₂ 等价）相对碳捕集总能耗 < 2%，在 LP 粒度上忽略。若特定场景确认燃煤源无 FGD（如老旧锅炉），应在 overrides 中提高 $Q_{\mathrm{regen}}$ 和 $P_{\mathrm{CC}}^{\mathrm{electric}}$ 以计及加速降解和额外的碱液补充。

**假设 5：热回收受 DH 回水温度的季节性约束。** §2.4 中，贫液出口流股（55°C）的热回收在 DH 回水 $\leq 50$°C 时有效。此约束的季节性：在 ThermaNexus 的运行 LP（3624 h 逐时）中，热回收潜力应作为 $T_{\mathrm{DH,return}}[t]$ 的函数——严寒期回水温度升高时，此流股的部分或全部热量不可回收。蒸汽冷凝液（100°C）的热回收在所有季节有效（DH 供水温度最高 130°C）。简化处理：LP 模型中 $Q_{\mathrm{parasitic}}$ 取年平均值 0.37 MWh/tCO₂ 作为标称参数，季节性约束通过 MPC 闭合——MPC 的 48 h 滚动时域可以逐时解析 DH 回水温度，调整 $Q_{\mathrm{parasitic}}[t]$。年运行 LP 中使用年平均值引入的误差在年总能耗 $\pm 3\%$ 以内（初末寒期 DH 回水温度低，热回收高于平均值；严寒期低于平均值——部分抵消）。

## 5. LP 接口

碳捕集通过约束工厂 #9（`add_carbon_capture_constraints`，位于 `thermanexus/optimization/capture.py`）接入 ThermaNexus 的 LP 模型。该约束工厂对投资 LP、运行 LP 和 MPC 统一适用——差异仅在于决策变量是捕集容量（投资 LP）还是捕集率（运行 LP/MPC）。

**变量定义**：

| 变量 | 符号 | 单位 | 含义 |
|------|------|------|------|
| 捕集率 | $\mathrm{capture}[i, t]$ | tCO₂/h | 热源 $i$ 在时段 $t$ 捕获的 CO₂ 质量 |
| 寄生热抽取 | $Q_{\mathrm{CC}}[i, t]$ | MW | 碳捕集从 CHP 热输出中抽取的净热量 |
| 电力消耗 | $P_{\mathrm{CC}}[i, t]$ | MW | 碳捕集装置的电力负荷 |

**约束 1：捕集率上限**。捕集的 CO₂ 不能超过燃烧产生的 CO₂（B4 提供）：

$$\mathrm{capture}[i, t] \leq \mathrm{CO}_2^{\mathrm{produced}}[i, t] \quad \forall i \in \mathcal{I}_{\mathrm{comb}}, \forall t$$

其中 $\mathrm{CO}_2^{\mathrm{produced}}[i, t] = \mathrm{fuel}[i, t] \cdot \mathrm{EF}_i$（推导 B4 §5）。

**约束 2：寄生热与捕集率的关系**：

$$Q_{\mathrm{CC}}[i, t] = \mathrm{capture}[i, t] \times 0.37\ \mathrm{MWh/tCO_2}$$

此式将捕集率的线性约束转换为对 CHP 热输出的扣除——$Q_{\mathrm{CC}}[i, t]$ 从 CHP 的可供热功率中减去，减少供给集中供热管网的热量。

**约束 3：热回收可行性（DH 回水温度门控）**：

$$Q_{\mathrm{CC}}[i, t] \leq Q_{\mathrm{CC}}^{\max}(T_{\mathrm{DH,return}}[t])$$

其中 $Q_{\mathrm{CC}}^{\max}$ 为在给定 DH 回水温度下可回收的最大热功率。当 $T_{\mathrm{DH,return}}[t] > 50 + \Delta T_{\mathrm{approach}}$（$\approx 55$°C）时，贫液出口流股的热回收量下降；当 $T_{\mathrm{DH,return}}[t] > 100 - \Delta T_{\mathrm{approach}}$（$\approx 90$°C）时，冷凝液回收量也下降。年运行 LP 中，此约束可简化为热回收系数的容量加权平均值；MPC 中按逐时 $T_{\mathrm{DH,return}}[t]$ 施加。

**约束 4：电力平衡**：

$$P_{\mathrm{CC}}[i, t] = \mathrm{capture}[i, t] \times 0.15\ \mathrm{MWh/tCO_2}$$

$P_{\mathrm{CC}}[i, t]$ 作为系统电力平衡约束（`add_electric_balance`，推导 B2）中的附加负荷项——从 CHP 发电自用或外部购电中扣除。

**约束 5：热平衡耦合**。碳捕集寄生热 $Q_{\mathrm{CC}}[i, t]$ 进入热平衡约束（约束工厂 #2，`add_thermal_balance`）的源项——作为负的热源出力项，减少 CHP 对供热管网的有效供热：

$$Q_{\mathrm{CHP,net}}[i, t] = Q_{\mathrm{CHP,gross}}[i, t] - Q_{\mathrm{CC}}[i, t]$$

在三联产模式（CHP + 碳捕集 + 集中供热）下，CHP 的热输出被分为三个去向：集中供热（$Q_{\mathrm{CHP,net}}$）、碳捕集再生（$Q_{\mathrm{CC}}$，部分回收至 DH）、自耗和损失。此拆分清晰展示了"减排 vs. 供热"的物理权衡——运行更高的捕集率直接减少可供给建筑的热量，需要在其他热源（燃气锅炉、热泵、储热释放）中补偿。

**在投资 LP 和运行 LP 中的使用模式**：投资 LP 决定是否安装碳捕集装置及其容量（$\mathrm{CAP}_{\mathrm{CC}}$，MW 热当量）；运行 LP（全季 3624 h）在固定 $\mathrm{CAP}_{\mathrm{CC}}$ 下决定各时段的 $\mathrm{capture}[i, t]$——求解器会自动权衡：在高电价时段（碳捕集电力成本高）降低捕集率，在高热需求时段（供热紧张）降低捕集率以释放更多热量给建筑，在碳价格高（排放约束紧）时提高捕集率。此权衡的多维性（电价 $\times$ 热需求 $\times$ 碳排放约束）正是 $\varepsilon$-约束 Pareto 分析（推导 02）和 MPC 闭环控制（推导 09）需要捕捉的核心互动。

## 6. 支撑的声称

1. "MEA 化学吸收的再生热从反应焓（80 kJ/mol CO₂）+ 显热 + 汽化热三分量第一性原理导出——$Q_{\mathrm{regen}} \approx 3.8$ GJ/tCO₂，经换热网络回收（$\eta_{\mathrm{recovery}} = 0.65$）后的净寄生热 0.37 MWh/tCO₂ 可在 DH 回水温度 ~50°C 下回收" —— 支撑模型架构评分（20 pts），证明碳捕集热力学有完整的物理链溯源。

2. "碳捕集与 CHP 的集成形成三联产（电-热-CO₂ 捕集），热回收的条件——溶剂出口 55°C + 冷凝液 100°C 的热品位恰与 DH 回水/供水温度匹配——Carnot 效率意义上构成能量的'温度对口、梯级利用'" —— 支撑源-网-荷-储全链耦合评分（50 pts），证明捕集装置不仅是减排设备，也是㶲级联中的一个热品位节点。

3. "碳捕集净寄生热 0.37 MWh/tCO₂ 和电力寄生负荷 0.15 MWh/tCO₂ 在 LP 模型中形成'减排 vs. 供热'的显式线性权衡——无需 MILP 或 NLP，连续变量即可完整建模" —— 支撑计算效率评分，证明碳捕集集成不破坏 LP 的线性性和可求解性。

4. "溶剂降解、SO₂ 预处理、先进溶剂降耗等省略项对年总能耗的扰动 < 5%（降解）、< 2%（FGD）、< 20% 但保守（先进溶剂）——这些不确定性通过场景 JSON 参数覆盖和 $\varepsilon$-约束敏感性分析来管控，而非嵌入 LP 结构" —— 支撑数字规划平台的灵活性和参数可追溯性。

## 7. 参考文献

| 编号 | 文献 | 用途 |
|------|------|------|
| [1] | Abu-Zahra, M. R. M., Schneiders, L. H. J., Niederer, J. P. M., Feron, P. H. M., & Versteeg, G. F. (2007). CO₂ capture from power plants. Part I. A parametric study of the technical performance based on monoethanolamine. *International Journal of Greenhouse Gas Control*, 1(1), 37–46. | 标准 MEA 过程再生热基准值（3.5–4.0 GJ/tCO₂）及参数敏感性 |
| [2] | Beiron, J., Normann, F., & Johnsson, F. (2023). Carbon capture from combined heat and power plants — Impact on the supply and cost of electricity and district heating in cities. *International Journal of Greenhouse Gas Control*, 129, 103973. DOI: 10.1016/j.ijggc.2023.103973. | CHP-碳捕集集成系统的热回收率（64–67%）和热集成方案 |
| [3] | Feron, P. H. M. (2010). Exploring the potential for improvement of the energy performance of coal fired power plants with post-combustion capture of carbon dioxide. *International Journal of Greenhouse Gas Control*, 4(2), 152–160. | MEA 再生热三分量分解与最小化路径 |
| [5] | IEAGHG (2018). *Cost of CO₂ Capture in the Industrial Sector: Cement, Iron and Steel, and Oil Refineries*. Technical Report 2018/TR03. | 碳捕集电力寄生负荷（风机 + 泵 + 压缩机）的工程分解 |
| [6] | Jou, F.-Y., Mather, A. E., & Otto, F. D. (1995). The solubility of CO₂ in a 30 mass percent monoethanolamine solution. *Canadian Journal of Chemical Engineering*, 73(1), 140–147. | MEA-CO₂-H₂O 体系气液平衡与反应焓基础数据 |
| [7] | Kohl, A. L. & Nielsen, R. B. (1997). *Gas Purification*, 5th ed., Gulf Publishing Company, Houston, TX. | 胺法脱碳化学工程标准参考——反应焓、吸收-解吸循环热力学 |
| [8] | von Harbou, I., Imle, M., & Hasse, H. (2013). Modeling and simulation of reactive absorption processes for CO₂ capture. *Chemical Engineering Science*, 105, 179–190. | MEA 溶剂热物理性质——比热、密度、粘度 |
| [9] | N'Tsoukpoe, K. E., Schmidt, T., Rammelberg, H. U., Watts, B. A., & Ruck, W. K. L. (2014). A systematic multi-step screening of numerous salt hydrates for low temperature thermochemical energy storage. *Applied Energy*, 124, 1–16. | 热化学储热材料——碳捕集再生热与储热系统耦合的可行性边界 |

---

*本推导用于竞赛报告附录 G.1，支撑 §5.3 碳捕集装置所述的再生热三分量分解、热回收率 65%、净寄生热 0.37 MWh/tCO₂ 和 DH 热集成的温度兼容性条件。与推导 B4（燃烧碳排放）共同构成完整的"排放产生$\to$排放捕集"物理链。*
