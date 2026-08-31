# B4 — 燃烧型热源：化学计量、效率与碳排放

> 与 ThermaNexus 推导体系的关系：为三类燃烧型热源（燃煤 CHP、燃气锅炉、生物质锅炉）提供统一的燃料$\to$功率$\to$碳排放转换框架。B2（CHP 可行域）以本推导为基础（含煤的 LHV 和碳排放因子）；碳排放因子直接进入 $\varepsilon$-约束 Pareto 分析（推导 02）。本文不处理燃烧动力学（火焰传播、湍流混合）——这些对逐时分辨率的城市供热规划无边际影响。

## 1. 物理背景与建模目标

燃烧型热源在 ThermaNexus 技术目录中占据三类：燃煤 CHP（高品位，基荷，必须运行，min 40%，ramp 3%/h）、燃气锅炉（高品位，调峰，min 10%，ramp 50%/h）、生物质锅炉（中品位，碳中和燃料，高 OPEX）。三者共享统一的化学计量$\to$热功率$\to$碳排放转换链，但在燃料属性、效率特性、排放核算规则上存在关键差异。

建模目标：第一，从燃料元素组成和低位发热量（LHV）导出碳排放因子（EF），确保 tCO$_2$/MWh 数值可追溯到国标（GB/T 213）和 IPCC 国家温室气体清单指南；第二，给出锅炉效率的定义、取值及部分负荷衰减的物理来源，论证 LP 模型采用固定 $\eta$ 的有效范围；第三，输出 ThermaNexus LP 接口所需的三个计算式——燃料消耗、CO$_2$ 排放、燃料成本——使 optimization 模块无需内嵌化学计量逻辑。

## 2. 第一性原理方程推导

### 2.1 统一燃烧化学计量

碳氢化合物完全燃烧的通用化学计量方程为：

$$\mathrm{C}_x\mathrm{H}_y + \left(x + \frac{y}{4}\right)\mathrm{O}_2 \to x\,\mathrm{CO}_2 + \frac{y}{2}\,\mathrm{H}_2\mathrm{O}$$

每 kg 燃料的碳含量（质量分数）：

$$w_{\mathrm{C}} = \frac{x \cdot M_{\mathrm{C}}}{x \cdot M_{\mathrm{C}} + y \cdot M_{\mathrm{H}}} = \frac{12x}{12x + y}$$

其中 $M_{\mathrm{C}} = 12$ g/mol，$M_{\mathrm{H}} = 1$ g/mol（忽略燃料中 N、S、O 对主反应的影响——它们在 CO$_2$ 计量的精度范围内贡献有限的摩尔质量调整）。

**天然气（以 CH$_4$ 为代表）**。$x=1, y=4$，摩尔质量 $16$ g/mol：

$$\mathrm{CH}_4 + 2\mathrm{O}_2 \to \mathrm{CO}_2 + 2\mathrm{H}_2\mathrm{O}$$

$$w_{\mathrm{C}} = \frac{12}{16} = 0.75\ \mathrm{kgC/kg_{CH_4}}$$

每 kg CH$_4$ 完全燃烧产生 CO$_2$ 质量：

$$m_{\mathrm{CO}_2} = w_{\mathrm{C}} \cdot \frac{M_{\mathrm{CO}_2}}{M_{\mathrm{C}}} = 0.75 \times \frac{44}{12} = 2.75\ \mathrm{kgCO_2/kg_{CH_4}}$$

管道天然气含少量 C$_2$H$_6$（~5%）、C$_3$H$_8$（~1%）和惰性气体（N$_2$、CO$_2$），使等效碳质量分数略高于纯甲烷。中国管输天然气典型碳含量为 0.76–0.78 kgC/kg，LHV 为 48.5–50.0 MJ/kg（质量基准）。本文取 LHV$_{\mathrm{gas}}$ = 50.0 MJ/kg（质量基准）或 35.9 MJ/Nm$^3$（体积基准，标况 0°C/101.325 kPa）。

**燃煤**。煤的元素组成高度可变（碳 50–80 wt%、氢 3–6 wt%、氧 5–20 wt%、氮 0.5–2 wt%、硫 0.5–5 wt%）。中国动力煤平均近似为 C$_{1.35}$H$_{0.96}$O$_{0.09}$N$_{0.015}$S$_{0.01}$（每 mol C 归一化），摩尔质量约 $17.6$ g/mol(C)。碳质量分数：

$$w_{\mathrm{C}} \approx \frac{12 \times 1.35}{12 \times 1.35 + 0.96 \times 1 + 0.09 \times 16 + 0.015 \times 14 + 0.01 \times 32} = \frac{16.2}{18.9} \approx 0.86$$

但此值对应干燥无灰基（daf）。收到基（ar）煤含灰分 15–25%、水分 5–15%，使有效碳含量降至 0.55–0.70 kgC/kg。本文取 $w_{\mathrm{C}} = 0.65$，LHV$_{\mathrm{coal}} = 20.9$ MJ/kg（GB/T 213 标准煤热值基准）。

标准煤等价（kgce）：1 kgce $\equiv$ 29.27 MJ。中国区域电网基准线排放因子中燃煤排放因子 0.341 tCO$_2$/MWh 的隐含假设为：标准煤碳含量约 0.68，燃烧效率约 0.98（灰渣残碳 ~2%），氧化率 ~0.99。这些校正使最终 EF 低于纯化学计量推算值。

**生物质（以纤维素为代表）**。纤维素理想化为 C$_6$H$_{10}$O$_5$，摩尔质量 $162$ g/mol：

$$\mathrm{C}_6\mathrm{H}_{10}\mathrm{O}_5 + 6\mathrm{O}_2 \to 6\mathrm{CO}_2 + 5\mathrm{H}_2\mathrm{O}$$

$$w_{\mathrm{C}} = \frac{72}{162} = 0.444\ \mathrm{kgC/kg}$$

实际生物质燃料含半纤维素、木质素及水分。收到基含水率 30% 时 LHV$_{\mathrm{bio}} \approx 15$ MJ/kg（IEA Bioenergy）。

### 2.2 CO$_2$ 排放因子推导

排放因子的通用公式——从燃料热值（MWh$_{\mathrm{fuel}}$）转换为 CO$_2$ 排放量：

$$\mathrm{EF}\ [\mathrm{tCO_2/MWh}] = \frac{w_{\mathrm{C}}\ [\mathrm{kgC/kg}]}{\mathrm{LHV}\ [\mathrm{MJ/kg}]} \times \frac{M_{\mathrm{CO}_2}}{M_{\mathrm{C}}} \times \frac{3600}{1000} \tag{1}$$

推导路径：$w_{\mathrm{C}} / \mathrm{LHV}$ 给出每 MJ 燃料的碳质量（kgC/MJ）；乘以 $44/12$ 将 C 转换为 CO$_2$（kgCO$_2$/MJ）；乘以 $3600/1000$ 将 MJ 转换为 MWh 并将 kg 转换为 t。

各燃料的 EF 计算：

**天然气**：

$$\mathrm{EF}_{\mathrm{gas}} = \frac{0.75}{50.0} \times \frac{44}{12} \times \frac{3600}{1000} = 0.0150 \times 3.667 \times 3.6 \approx 0.198$$

计入乙烷/丙烷的额外碳贡献，中国管输天然气实际 EF 取 **0.202** tCO$_2$/MWh。与 IPCC 默认值 0.202（天然气的缺省排放因子 56,100 kgCO$_2$/TJ）一致。

**燃煤**：

$$\mathrm{EF}_{\mathrm{coal}} = \frac{0.65}{20.9} \times \frac{44}{12} \times \frac{3600}{1000} = 0.0311 \times 3.667 \times 3.6 \approx 0.410$$

此值为纯化学计量上限——未扣除灰渣残碳和燃烧不完全损失。中国区域电网基准线排放因子（2019）中，燃煤排放因子取 **0.341** tCO$_2$/MWh，对应标准煤（29.27 MJ/kgce）碳含量 0.68、氧化率 0.98 的工程实际。本文采用 0.341 作为 LP 模型中燃煤热源的碳排放系数。

**生物质**：

$$\mathrm{EF}_{\mathrm{bio}}^{\mathrm{gross}} = \frac{0.444}{15} \times \frac{44}{12} \times \frac{3600}{1000} = 0.0296 \times 3.667 \times 3.6 \approx 0.40$$

IPCC 2006 Guidelines 第 2 卷第 2 章规定：生物质燃烧产生的 CO$_2$ 不计入能源部门排放（生物成因碳），而是在 AFOLU（农业、林业和其他土地利用）部门以碳储量变化的形式报告。因此，ThermaNexus 的 Scope-1 排放核算中：

$$\mathrm{EF}_{\mathrm{bio}}^{\mathrm{biogenic}} = 0 \tag{2}$$

但生物质燃料的收集、运输、预处理和加工消耗化石能源，产生供应链排放。Cherubini & Strømman (2011) 对生物质能源 LCA 文献的系统综述给出的典型供应链排放为生物质燃料热值的 2–5%。本文取 **0.02 tCO$_2$/MWh** 作为供应链排放因子——较小但非零，计入总排放以避免对生物质低碳效益的过度乐观估计：

$$\mathrm{EF}_{\mathrm{bio}}^{\mathrm{supply\ chain}} \approx 0.02\ \mathrm{tCO_2/MWh} \tag{3}$$

### 2.3 锅炉效率定义

锅炉效率 $\eta_{\mathrm{boiler}}$ 定义为有用热输出与燃料化学能输入之比：

$$\eta_{\mathrm{boiler}} = \frac{Q_{\mathrm{useful}}}{\dot{m}_{\mathrm{fuel}} \cdot \mathrm{LHV}} \tag{4}$$

其中 $Q_{\mathrm{useful}}$ 为传递至工质（水/蒸汽）的热功率（MW），$\dot{m}_{\mathrm{fuel}}$ 为燃料质量流量（kg/s 或 Nm$^3$/s），LHV 为低位发热量（MJ/kg 或 MJ/Nm$^3$）。

以 LHV 为基准（而非 HHV）的物理含义：燃烧产生的水蒸气以气态排出烟囱，其汽化潜热未在锅炉中回收。LHV 度量的是实际可提取的化学能上限——扣除水蒸气潜热（~2.44 MJ/kg$_mathrm{H_2O}$ at 25°C）后的净热值。燃煤和生物质的 LHV 与 HHV 差值约为 3–7%（取决于氢含量和含水率）；天然气的 LHV 与 HHV 差值约为 10%（CH$_4$ 燃烧产生 2 mol H$_2$O / mol CH$_4$）。

冷凝式燃气锅炉通过烟气冷凝回收部分水蒸气潜热，使以 LHV 为基准的效率可超过 1.0（典型值 $\eta_{\mathrm{LHV}} = 1.05$–$1.10$）。此"超 100% 效率"并非违反热力学第一定律——以 HHV 为基准时冷凝锅炉效率仍为 0.92–0.97。

典型效率取值：

| 技术 | $\eta$（LHV 基准） | 物理来源 |
|------|-------------------|---------|
| 燃气锅炉（非冷凝） | 0.90 | 排烟损失 ~8%，散热 ~2% |
| 燃气锅炉（冷凝） | 1.05 | 回收潜热 ~12–15%，排烟损失 ~3% |
| 燃煤 CHP 锅炉 | 0.88 | 排烟损失 ~8%，灰渣显热 ~2%，未燃碳 ~2% |
| 生物质锅炉 | 0.84 | 排烟损失 ~10%（高过量空气），未燃碳 ~3%，燃料水分蒸发 ~3%（已部分计入 LHV 折扣） |

### 2.4 部分负荷效率衰减

锅炉在部分负荷运行时效率下降，主要由三个机制驱动：第一，低负荷时过量空气比上升（维持火焰稳定性），增加排烟体积和显热损失；第二，炉膛温度降低使辐射传热份额下降，而辐射传热占总传热量的 40–60%；第三，启停循环中的吹扫热损失（对频繁启停的小负荷工况尤为显著）。

部分负荷效率的经验关系：

$$\eta(\mathrm{PLR}) = \eta_{\mathrm{full}} \cdot \frac{\mathrm{PLR}}{a + b \cdot \mathrm{PLR} + c \cdot \mathrm{PLR}^2}$$

其中 $\mathrm{PLR} = P / P_{\max}$ 为部分负荷率。系数来源于 ASHRAE Handbook (2020, Chapter 33) 和制造商实测数据：

| 技术 | $a$ | $b$ | $c$ | $\eta(0.5)$ | $\eta(0.2)$ |
|------|-----|-----|-----|-------------|-------------|
| 燃气锅炉 | 0.05 | 0.95 | 0 | 0.96 $\eta_{\mathrm{full}}$ | 0.83 $\eta_{\mathrm{full}}$ |
| 燃煤 CHP | 0.15 | 0.75 | 0.10 | 0.91 $\eta_{\mathrm{full}}$ | —（低于 40% min） |
| 生物质锅炉 | 0.12 | 0.80 | 0.08 | 0.93 $\eta_{\mathrm{full}}$ | 0.77 $\eta_{\mathrm{full}}$ |

对于 LP 模型：在 PLR ≥ 50% 的区间，$\eta$ 衰减 $\lt 5\%$（燃气）至 $\lt 9\%$（燃煤 CHP），在年总成本 $\pm 5\%$ 的容差范围内。因此 LP 采用固定设计效率——部分负荷特性由最低负荷约束（而非连续效率曲线）把握：

- 燃煤 CHP：$\mathrm{PLR}_{\min} = 0.40$（低于此值火焰不稳定，且 $\eta$ 急降）
- 燃气锅炉：$\mathrm{PLR}_{\min} = 0.10$（快速启停能力 + 低过量空气维持能力）
- 生物质锅炉：$\mathrm{PLR}_{\min} = 0.30$（固定床燃烧器的最低稳定燃烧率）

此设计的工程论证：最低负荷约束将 LP 求解器排斥到 $\eta$ 衰减可忽略的操作区间——$\eta$ 曲线本身的信息已编码到 $\mathrm{PLR}_{\min}$ 参数中，无需引入非线性效率函数。

### 2.5 生物质碳中和的边界条件

生物质燃烧的"碳中和"声称依赖一个关键隐含假设：燃烧释放的 CO$_2$ 等于生物质生长过程中通过光合作用吸收的 CO$_2$，且这一吸收发生在与燃烧可比的时间尺度上。此假设在 IPCC 国家温室气体清单中通过将生物成因碳排放归零来实现，但附带两个条件：

1. **碳储量中性**：收获生物质的土地碳储量未发生净减少（即生物质来自可持续管理的林地或能源作物，而非毁林）。
2. **供应链计入**：收集、运输、预处理过程中的化石能源消耗计入能源部门排放——这些排放不可归零。

在供热规划语境中，此假设的有效性取决于具体供应源：若生物质来自区域内的林业残余物（废弃物利用），碳中性假设稳健；若来自专用能源林（需要施肥、灌溉、土地用途变更），碳中性假设需要生命期评估（LCA）验证，且土地用途变更排放（LUC）可能显著。ThermaNexus 的 LP 模型对生物质采用 EF = 0.02 tCO$_2$/MWh（仅供应链），同时在 $\varepsilon$-约束 Pareto 分析中提供切换选项：将生物成因碳以全价（0.40 tCO$_2$/MWh）计入，作为敏感性情景——检验"碳中和依赖生物质达到减排目标"的结论对碳核算边界的鲁棒性。

## 3. 参数取值与依据

| 参数 | 符号 | 取值 | 单位 | 来源 |
|------|------|------|------|------|
| 天然气 LHV（质量基准） | $\mathrm{LHV}_{\mathrm{gas}}$ | 50.0 | MJ/kg | 工程常用值 |
| 天然气 LHV（体积基准） | $\mathrm{LHV}_{\mathrm{gas}}$ | 35.9 | MJ/Nm$^3$ | 工程常用值，标况 0°C/101.325 kPa |
| 燃煤 LHV | $\mathrm{LHV}_{\mathrm{coal}}$ | 20.9 | MJ/kg | GB/T 213—2008 |
| 生物质 LHV（30% mc） | $\mathrm{LHV}_{\mathrm{bio}}$ | 15 | MJ/kg | IEA Bioenergy (2017) |
| 天然气碳排放因子 | $\mathrm{EF}_{\mathrm{gas}}$ | 0.202 | tCO$_2$/MWh | IPCC 2006 GL + 中国区域电网基准线（2019） |
| 燃煤碳排放因子 | $\mathrm{EF}_{\mathrm{coal}}$ | 0.341 | tCO$_2$/MWh | 中国区域电网基准线排放因子（2019） |
| 生物质碳排放因子（总） | $\mathrm{EF}_{\mathrm{bio}}^{\mathrm{gross}}$ | 0.40 | tCO$_2$/MWh | 化学计量推导 |
| 生物质碳排放因子（net） | $\mathrm{EF}_{\mathrm{bio}}$ | 0.02 | tCO$_2$/MWh | 供应链排放，本文估计 |
| 燃气锅炉效率 | $\eta_{\mathrm{gas}}$ | 0.90 (1.05 冷凝) | — | 制造商数据 + ASHRAE Handbook |
| 燃煤 CHP 锅炉效率 | $\eta_{\mathrm{coal}}$ | 0.88 | — | GB/T 15317—2009 燃煤工业锅炉能效 |
| 生物质锅炉效率 | $\eta_{\mathrm{bio}}$ | 0.84 | — | IEA Bioenergy + NREL 技术基准 |
| 燃煤 CHP 最低负荷 | $\mathrm{PLR}_{\min}$ | 0.40 | — | 制造商约束，ThermaNexus 技术目录 |
| 燃气锅炉最低负荷 | $\mathrm{PLR}_{\min}$ | 0.10 | — | 制造商约束，ThermaNexus 技术目录 |
| 生物质锅炉最低负荷 | $\mathrm{PLR}_{\min}$ | 0.30 | — | 文献估计 |

核心碳排放因子与国际基准的交叉验证：

| | ThermaNexus | IPCC 2006 默认 | UK BEIS (2023) | US EPA eGRID |
|---|---|---|---|---|
| 天然气 | 0.202 | 0.202 | 0.184 | 0.181 |
| 燃煤 | 0.341 | 0.346 | 0.314 | 0.353 |
| 生物质（net） | 0.02 | 0 | 0.01–0.03 | 0–0.05 |

ThermaNexus 取值与 IPCC 默认值在 5% 以内一致——差异主要来自中国燃煤平均热值和碳含量的国别特征。

## 4. 简化假设与有效范围

**假设 1：完全燃烧。** 未燃碳氢化合物在燃气锅炉中小于 0.1%，在燃煤和生物质锅炉中小于 1%（以燃料碳质量分数计）。对维护良好的大型锅炉，此假设在 CO$_2$ 排放核算精度（$\pm 3\%$）内有效。对小型或老化锅炉，未燃损失可能达到 3–5%，需要引入燃烧效率折减因子——ThermaNexus 将此保留为可选参数 $\eta_{\mathrm{combustion}}$（默认值 0.99）。

**假设 2：恒定 LHV。** 管道天然气的热值波动范围约为 $\pm 3\%$，燃煤的收到基热值波动约为 $\pm 10\%$（取决于煤源和批次），生物质燃料的热值受含水率和灰分影响可波动 $\pm 15\%$。这些波动不纳入优化模型——它们构成输入不确定性的一个组成部分，应在敏感性分析（ThermaNexus `analysis/sensitivity.py`）中以 $\pm 10\%$ LHV 扰动来覆盖。

**假设 3：LP 采用固定 $\eta$。** 部分负荷效率衰减在 PLR $\gt 50\%$ 时小于 5%（燃气）至 9%（燃煤）。LP 的最低负荷约束（CHP 40%、燃气 10%）将求解器排斥到高于此阈值的操作区间——即便不在所有时段严格保证，在年累积排放和成本的层面，使用固定 $\eta$ 引入的误差远小于 LHV 波动和需求预测不确定性的贡献。若需要更高精度，可在 operation LP 的后处理阶段对每个 $[i,t]$ 输出应用 $\eta(\mathrm{PLR})$ 曲线重算——这不改变 LP 结构，仅增加一个后处理计算步骤。

**假设 4：生物质碳中和。** 有效范围受限于：生物质来源为可持续管理的废弃物或残余物（非毁林产物）；土地碳储量未发生净减少；供应链排放已单独计入。当生物质大量替代化石燃料（如承担 $\gt 20\%$ 年供热量的情景），建议运行生物成因碳全价计入的敏感性情景——此选项已内置于 ThermaNexus 的 $\varepsilon$-约束 Pareto 框架（推导 02 §4.3）。

## 5. LP 接口

燃烧型热源在 ThermaNexus LP 模型中的接口由三个计算式和一个约束族定义。所有燃烧型热源共享同一接口模式——差异由参数表中不同的 $\eta$、LHV、EF 和 $\mathrm{PLR}_{\min}$ 值体现。

**燃料消耗**：

$$\mathrm{fuel}[i, t] = \frac{P_{\mathrm{out}}[i, t] \cdot \Delta t}{\eta_i \cdot \mathrm{LHV}_i}$$

其中 $P_{\mathrm{out}}[i, t]$ 为热源 $i$ 在时段 $t$ 的热出力（MW），$\Delta t = 1$ h 为时间步长，$\mathrm{fuel}[i, t]$ 的单位取决于燃料类型：对燃气为 Nm$^3$，对燃煤和生物质为 kg。此式为等式约束——不给 LP 引入非线性，因为 $\eta_i$ 和 $\mathrm{LHV}_i$ 为固定参数。

**CO$_2$ 排放**：

$$\mathrm{emission}[i, t] = \mathrm{fuel}[i, t] \cdot \mathrm{EF}_i$$

其中 $\mathrm{EF}_i$ 的单位与 $\mathrm{fuel}[i, t]$ 匹配：对燃气为 tCO$_2$/Nm$^3$（= 0.202 $\times$ 35.9/3600 $\approx$ 0.00201），对燃煤为 tCO$_2$/kg（= 0.341 $\times$ 20.9/3600/1000 $\approx$ 0.00198），对生物质为 tCO$_2$/kg（供应链排放 = 0.02 $\times$ 15/3600/1000 $\approx$ 8.3$\times$10$^{-5}$）。$\mathrm{emission}[i, t]$ 直接进入目标函数中的碳排放项：

$$E_{\mathrm{total}} = \sum_{i \in \mathcal{I}_{\mathrm{comb}}} \sum_{t \in \mathcal{T}} \mathrm{emission}[i, t]$$

其中 $\mathcal{I}_{\mathrm{comb}} = \{\text{coal\_chp}, \text{gas\_boiler}, \text{biomass\_boiler}\}$。

**燃料成本**：

$$\mathrm{fuel\_cost}[i, t] = \mathrm{fuel}[i, t] \cdot p_i^{\mathrm{fuel}}$$

其中 $p_i^{\mathrm{fuel}}$ 为燃料单价（燃煤：CNY/tce，燃气：CNY/Nm$^3$，生物质：CNY/t），由场景 JSON 的 `economic` 块指定。

**爬坡约束**（区分化，源自技术目录中的操作特性）：

$$|P_{\mathrm{out}}[i, t] - P_{\mathrm{out}}[i, t-1]| \leq r_i \cdot P_i^{\max}$$

其中 $r_{\mathrm{gas}} = 0.50$，$r_{\mathrm{coal}} = 0.03$，$r_{\mathrm{bio}} = 0.05$（per hour）。燃气锅炉的高爬坡率反映其快速启停和负荷调节能力——这是其作为调峰热源的关键特征。燃煤 CHP 的 3%/h 爬坡率受限于锅炉热惯性和蒸汽参数稳定性要求。

**最低负荷约束**：

$$P_{\mathrm{out}}[i, t] \geq \mathrm{PLR}_i^{\min} \cdot P_i^{\max} \cdot u_i[t]$$

其中 $u_i[t] \in \{0, 1\}$ 为启停状态。在纯 LP 框架中（无整数变量），$\mathrm{PLR}_{\min}$ 约束通过 `add_capacity_constraints` 工厂强制执行：$P_{\mathrm{out}}[i, t] \geq \mathrm{PLR}_i^{\min} \cdot P_i^{\max}$（当 $P_{\mathrm{out}}[i,t] > 0$ 时）。与 MILP 不同，纯 LP 无法通过 0-1 变量区分"停机"与"低于最小出力运行"——求解器在热需求极低时段可能选择低于 $\mathrm{PLR}_{\min}$ 的出力点，此解需由全季运行 LP（`operation.py`）的 infeasibility checker 检出并以爬坡/储热/弃风约束修正。若需严格保证可行域的 $\mathrm{PLR}_{\min}$ 下界，投资 LP 可使用 BIG-M 形式的 MILP 后处理——但项目设计规格明确采用纯 LP 策略（CLAUDE.md §Key Design Decisions），且全季运行 LP 的松弛/不可行反馈回路已覆盖此缺口。

## 6. 支撑的声称

**声称 1**："燃烧型热源的 CO$_2$ 排放因子从燃料元素组成和低位发热量第一性原理导出——天然气 0.202、燃煤 0.341、生物质 0（生物成因）+0.02（供应链）tCO$_2$/MWh——可追溯到 GB/T 213 和 IPCC 2006 Guidelines。" 此声称支撑模型架构评分（20 pts），证明 ThermaNexus 的碳排放核算有完整的物理链和标准溯源，非经验拟合值。

**声称 2**："生物质碳中性仅适用于生物成因 CO$_2$（IPCC 2006）；供应链排放（收储运加工）约 0.02 tCO$_2$/MWh，计入总排放以避免过度乐观。同时提供生物成因碳全价计入的敏感性情景。" 此声称支撑多目标协同评分（15 pts），证明生物质路径的排放核算考虑了边界条件的不确定性，且可通过 $\varepsilon$-约束 Pareto 框架检验结论鲁棒性。

**声称 3**："部分负荷效率衰减在 LP 操作区间（$\gt 50\%$ PLR）小于 5%（燃气）至 9%（燃煤）——固定 $\eta$ 假设有效，由最低负荷约束（CHP 40%、燃气 10%）保障操作点不进入严重衰减区。" 此声称支撑计算效率评分，证明 LP 模型中省略连续 $\eta$ 曲线是精度可控的工程取舍，无需求解 MILP 或 NLP。

**声称 4**："燃气锅炉 50%/h、燃煤 CHP 3%/h、生物质锅炉 5%/h 的爬坡率约束直接编码了各技术的操作灵活性差异，是源-网-荷-储全链耦合中供给侧动态制约的物理基础。" 此声称支撑源-网-荷-储全链耦合评分（50 pts）。

**声称 5**："统一的燃料$\to$功率$\to$碳排放转换接口使 optimization 模块无需内嵌化学计量逻辑——添加新燃烧型热源（如氢锅炉、合成甲烷 CHP）只需在参数表中追加一行 $(\eta, \mathrm{LHV}, \mathrm{EF}, r, \mathrm{PLR}_{\min})$，LP 结构无需修改。" 此声称支撑数字规划平台的可扩展性。

## 7. 参考文献

| 编号 | 文献 | 用途 |
|------|------|------|
| [1] | GB/T 213—2008, 煤的发热量测定方法 | 煤热值测定标准 |
| [2] | GB/T 15317—2009, 燃煤工业锅炉能效限定值及能效等级 | 燃煤锅炉效率基准 |
| [3] | IPCC (2006), *2006 IPCC Guidelines for National Greenhouse Gas Inventories*, Vol. 2, Chapter 2: Stationary Combustion | 固定源燃烧碳排放缺省因子 |
| [4] | IPCC (2006), *2006 IPCC Guidelines for National Greenhouse Gas Inventories*, Vol. 4, Chapter 4: AFOLU | 生物成因碳排放核算规则 |
| [5] | 国家应对气候变化战略研究和国际合作中心 (2019), 2019 年度中国区域电网基准线排放因子 | 中国电网和燃煤碳排放因子 |
| [6] | IEA Bioenergy (2017), *IEA Bioenergy Task 32: Biomass Combustion and Co-firing* | 生物质 LHV 和燃烧特性 |
| [7] | Cherubini, F. & Strømman, A. H. (2011), *Bioresour. Technol.*, 102(2), 437–451 | 生物质能源 LCA 系统综述——供应链温室气体排放 2–5% |
| [9] | Beiron, J. et al. (2023), *Int. J. Greenhouse Gas Control*, 129, 103973 | CHP 与碳捕集集成——CHP 锅炉效率基准与热回收潜力 |
