# P2 线性规划进阶：对偶理论、影子价格与 Pareto 前沿

> **目标受众**：能源与动力工程学院学生
> **前置要求**：P1 线性规划基础（了解单纯形法求解流程、LP 标准形的构成）
> **预估阅读时间**：50 分钟
> **关联项目模块**：[`thermanexus/optimization/pareto.py`](../../thermanexus/optimization/pareto.py)、[`thermanexus/analysis/explain.py`](../../thermanexus/analysis/explain.py)、[`thermanexus/analysis/decision.py`](../../thermanexus/analysis/decision.py)、[`thermanexus/optimization/solver.py`](../../thermanexus/optimization/solver.py)

---

## 1. 对偶理论入门：每个约束都有一个"边际价格"

### 1.1 从 P1 的三热源例子出发

回顾 P1 的三热源调度问题：某 zone 某小时需供热 100 MW，三种热源可选——CHP（320 元/MWh, 最大 80 MW, 220 kg/MWh CO$_2$）、热泵（150 元/MWh, 最大 60 MW, 80 kg/MWh）、电锅炉（500 元/MWh, 最大 100 MW, 600 kg/MWh）。LP 模型为：

$$\begin{aligned}
\min \quad & 320x_1 + 150x_2 + 500x_3 \\
\text{s.t.} \quad & x_1 + x_2 + x_3 = 100 \quad &\text{(热平衡)} \\
& 0 \leq x_1 \leq 80,\; 0 \leq x_2 \leq 60,\; 0 \leq x_3 \leq 100
\end{aligned}$$

最优解是热泵满出 $x_2 = 60$ MW，CHP 补充 $x_1 = 40$ MW，电锅炉为零。总成本 = 21,800 元/h。

现在考虑一个问题：**如果热需求增加 1 MW（从 100 变成 101），最小总成本会增加多少？** 由于热泵已满，额外的 1 MW 只能由 CHP 承担——成本增量为 320 元。这 320 元就是热平衡约束的**影子价格（shadow price）**，也即热平衡约束的对偶变量值。

再考虑：**如果把热泵容量从 60 MW 放松到 61 MW，每小时能省多少？** 多 1 MW 热泵容量意味着可以多用 1 MW 热泵（150 元/MWh）、少用 1 MW CHP（320 元/MWh），净节省 = 320 - 150 = 170 元/h。这 170 元就是热泵容量上限约束的影子价格。

这些数字并非事后验算——它们是 LP 求解器在输出最优解时同步产出的**副产品**，不需额外计算，不需重新求解。

### 1.2 对偶的经济直觉

每一个线性规划（原始问题, primal）都对应一个**对偶问题（dual problem）**。原始问题关心"如何调度成本最低"，对偶问题关心"每个约束资源的边际价值是多少"。两者在最优解处目标函数值相等（强对偶定理）。以下是关键对应关系：

| 原始（Primal） | 对偶（Dual） |
|---|---|
| 最小化成本 | 最大化资源估值 |
| 约束（热平衡、容量上限、碳排放上限） | 变量（影子价格） |
| 变量（调度出力 $x_i$） | 约束（边际收益不超过边际成本） |
| 不等式 $\leq$ 方向 | 对偶变量 $\geq 0$ |
| 等式 $=$ 方向 | 对偶变量无符号限制 |

以三热源问题为例，其对偶问题可写为：

$$\begin{aligned}
\max \quad & 100\lambda - 80\mu_1 - 60\mu_2 - 100\mu_3 \\
\text{s.t.} \quad & \lambda - \mu_1 \leq 320 \quad &\text{(CHP)} \\
& \lambda - \mu_2 \leq 150 \quad &\text{(热泵)} \\
& \lambda - \mu_3 \leq 500 \quad &\text{(电锅炉)} \\
& \mu_i \geq 0
\end{aligned}$$

其中 $\lambda$ 为热平衡约束的对偶变量（即 320 元/MWh），$\mu_i$ 为各热源容量上界约束的对偶变量。热泵容量约束的影子价格 $\mu_2 = 170$ 元/MWh 即来源于此。

**经济解释**：$\lambda$ 是"增加 1 MWh 热需求的边际成本"——即还未满发的最便宜热源的单位成本（320 元/MWh）。$\mu_2$ 是"增加 1 MW 热泵容量的边际节省"——热泵比 CHP 便宜 170 元，所以多 1 MW 热泵容量就意味着 1 MW 负荷从 CHP 转移到热泵，每小时省 170 元。

### 1.3 互补松弛条件

互补松弛条件（complementary slackness）连接原始解与对偶解：如果原始约束松驰（非绑定，non-binding），对应对偶变量为零；如果对偶约束松驰，对应原始变量为零。在三热源例子中：

- 电锅炉容量约束（$x_3 \leq 100$）未绑定（$x_3 = 0 < 100$），故 $\mu_3 = 0$——增加电锅炉容量没有边际价值，因为电锅炉太贵，即使给了更多容量也不会用。
- 热泵在最优解中 $x_2 = 60$（等于上界），故其容量约束绑定，$\mu_2 = 170 > 0$。
- 热泵的互补松弛意味着：热泵的 LP 收益（$\lambda = 320$）减去其成本（150）大于 0，说明热泵已经"用完"了全部容量——这正是其约束绑定、影子价格非零的原因。

互补松弛是整个对偶理论的操作核心：**绑定约束产生非零影子价格，非绑定约束的影子价格为零**。这个性质在工程诊断中极为有用——通过查看哪些影子价格非零，就能立刻识别系统的瓶颈所在。

---

## 2. 影子价格详解

### 2.1 项目中的约束类型与影子价格

以下是从 ThermaNexus 运行 LP 的实际典型结果中抽取的影子价格表（与 P2 Beamer 对应）：

| 约束 | 约束名称（Pyomo） | 典型影子价格 | 工程含义 |
|---|---|---|---|
| 热平衡 | `thermal_balance[t,z]` | 320 元/MWh | 增加 1 MWh 热需求的边际成本——即最便宜未满热源的燃料成本 |
| 热泵容量上限 | `capacity_limit[t,z]` (HP) | 170 元/MWh | 增加 1 MW 热泵容量每小时节省 170 元（替代 CHP） |
| 碳排放上限 | `emission_rhs` | 42 元/tCO$_2$ | 减排 1 tCO$_2$ 的边际成本。若当前碳市场价格低于 42 元，买碳配额比改造技术更经济 |
| 工业余热接入上限 | `capacity_limit[t,z]` (waste heat) | 85 元/MWh | 扩大余热接入 1 MW 每小时节省 85 元 |
| 储热 SOC 上限 | `storage_dynamics[s,t]` | 0 元/MWh | 当前储热容量不构成瓶颈——储热罐设计偏大或储热需求已充分满足 |
| 管段热损约束 | `network[p,t]` | 15–120 元/MWh | 管段容量瓶颈——影子价格越高，管段扩容的经济价值越大 |

**解读规则**：非零影子价格 = 瓶颈约束（binding constraint），提示投资或改造方向。零影子价格 = 约束无约束力（non-binding），该资源目前不紧缺。影子价格的绝对值越大，放松该约束的边际收益越高。

### 2.2 影子价格为零的情形

影子价格为零并不意味该约束无关紧要——它只说明在当前解处，该约束没有"卡脖子"。以下列出几种典型情形：

**情形 1：储热 SOC 上限未绑定。** 若储热罐容量设计偏大（如按峰值负荷 8 h 配置，而 LP 只用到 4 h），SOC 上限约束不绑定，影子价格 = 0。这不意味着储热无用——储热已在调度中发挥了削峰填谷作用——而是意味着**额外增加储热容量不会有进一步的边际收益**。

**情形 2：电锅炉容量上限未绑定。** 电锅炉是峰荷备用热源（peaker）。在非极寒条件下，其出力为零，容量约束松驰，影子价格 = 0。只有在极寒日（如室外温度低于 $-25^\circ\text{C}$ 的少数时段），电锅炉投入运行并可能触及容量上限，此时影子价格才转为正值。这提示：电锅炉的边际价值不是恒定的，而是场景依赖的——它在极寒日高，在温和日为零。

**情形 3：选址约束（siting constraints）未绑定。** 若某 zone 的太阳能资源上限设定为 40 MW，而 LP 只选择了 25 MW 的光热装机，影子价格 = 0。这说明在当前经济性下，光热本身不划算，而不是选址容量不够。

### 2.3 负影子价格与反常激励

标准 LP 中，不等式约束 $\leq$ 的影子价格为非负——放松约束（增大右端项）只会改善（不会恶化）目标函数。但某些特殊情形可能出现**负影子价格**：

**反常激励（perverse incentives）**：假设存在一种补贴机制——"燃煤 CHP 每发 1 MWh 电，政府补贴 50 元"。若此补贴按 CHP 出力而非按发电量计算，则 CHP 容量上限的影子价格可能为**负**——因为放松 CHP 容量上限会让系统多用 CHP，从而多领补贴，降低净成本。这是补贴设计不当导致的反向市场信号。在 ThermaNexus 中，此类情形可通过 `analysis/explain.py` 的 `explain_binding_constraints()` 自动标注——若检测到负对偶值，输出中将附加警告标记。

**技术上的负对偶**：等式约束的对偶变量无符号约束——可以为负。例如热平衡约束（等式）的对偶变量工程上为 320 元/MWh（正），但若系统供过于求（即 LP 不可行时才有此情形），理论上也可为负。正常可行解中，影子价格的经济含义确保其为正。

### 2.4 影子价格与 `analysis/explain.py` 的衔接

项目中 [`thermanexus/analysis/explain.py`](../../thermanexus/analysis/explain.py) 模块提供了自动化的约束解释功能。其核心函数 `explain_binding_constraints(result, config)` 接受求解结果中的 `dual_values` 字段（`dict[str, float]`），过滤出 $|\text{dual}| > 10^{-9}$ 的绑定约束，按对偶绝对值降序排列，并映射到工程语言模板。当前已定义六类模板：

- `capacity_limit` $\to$ "Capacity {index} binding -- marginal value of expanding this technology: {dual:.1f} CNY"
- `thermal_balance` $\to$ "Thermal balance {index} binding -- marginal cost of tight supply-demand: {dual:.1f} CNY"
- `storage_dynamics` $\to$ "Storage dynamics {index} binding -- marginal value of storage capacity: {dual:.1f} CNY"
- `network` $\to$ "Network {index} binding -- marginal value of pipe expansion: {dual:.1f} CNY"
- `ramp` $\to$ "Ramp {index} binding -- marginal value of flexibility: {dual:.1f} CNY"
- `comfort` $\to$ "Comfort {index} binding -- marginal value of relaxing temperature bound: {dual:.1f} CNY"
- `emission` $\to$ "Emission {index} binding -- marginal abatement cost: {dual:.1f} CNY/tCO$_2$"

约束名称解析遵循 Pyomo 命名约定（格式 `constraint_name[index1,index2]`），解释器以 `[` 为界分割，提取约束族和索引。该模块是零 Pyomo 依赖的纯函数，消费方为 LLM 协驾（§6）和 API 层。

---

## 3. 对偶价格在供热规划中的应用

### 3.1 "哪个管段是瓶颈？" —— 管网拥堵诊断

一次管网某管段的容量约束绑定，意味着该管段在至少某些时段已达流量上限。该约束的影子价格即该管段的**拥堵价格（congestion price）**——"若能把此管段容量增加 1 MW，系统每小时省多少元？"

在实际规划流程中，将运行 LP 求解后各管段 `network[p,t]` 约束的影子价格按时间加权平均，可生成**管段拥堵热度图**。影子价格最高的 1-2 段即优先改造管段。这种基于 LP 对偶的拥堵诊断方法，直接回答了传统经验设计中难以量化的"哪个管段最该扩容"的问题。

### 3.2 "工业余热值多少钱？" —— 容量约束的对偶估值

工业余热通常零燃料成本（废热回收），但其接入容量受限于地理距离和换热站投资。在 LP 模型中，余热接入容量上限约束的影子价格即余热的边际价值——"多 1 MW 余热接入容量，每小时节省 85 元"。这个数值来自：余热（0 元/MWh 燃料成本）替代了边际热源 CHP（320 元/MWh），扣除余热本身的输运和换热成本，净节省约为 85 元/MWh。

通过改变余热接入上限并观察影子价格的变化（即 `analysis/sensitivity.py` 的参数扫描），可以构造余热接入的**边际收益曲线**——它帮助决策者判断：在影子价格下降到零之前，余热接入规模的最优经济上限是多少。

### 3.3 "投资储热还是投资热泵？" —— 比较对偶值

在投资决策中，比较两个不同约束的影子价格即可获得直接的经济指引：

- 若 **热泵容量约束** 影子价格 = 170 元/MWh，而 **储热容量约束** 影子价格 = 0，意味着储热容量不是瓶颈，热泵容量才是。优先投资热泵。
- 若两者的影子价格转为可比较的数量级（如热泵 120，储热 90），则需要考虑两者的投资成本差异——年化投资成本（CAPEX $\times$ CRF）与年化运营节省（影子价格 $\times$ 年运行小时数）的比较。

这个"比较对偶值"的决策逻辑正是 LLM 协驾中 `suggestImprovement` 工具的核心推理链：读取 `dual_values` $\to$ 筛选绑定约束 $\to$ 按影子价格排序 $\to$ 生成投资优先级建议。

### 3.4 LMP 三分量分解（Schweppe 1988 框架）

在电力市场中，节点边际电价（Locational Marginal Price, LMP）被分解为三个分量：**边际能量价格（marginal energy price）** + **边际拥堵价格（marginal congestion price）** + **边际损耗价格（marginal loss price）**。这一经典框架来自 Schweppe et al. (1988) 的 *Spot Pricing of Electricity*。

在 ThermaNexus 的供热系统中，类似的三分量分解可应用于热价分析。`analysis/economics.py` 中计划的 `decompose_marginal_price()` 函数（~50 行, Sprint 5）将实现此分解：

1. **边际能量分量**：热平衡约束的对偶值——系统基准供热的边际成本（~320 元/MWh）。
2. **边际拥堵分量**：管网容量约束的对偶值——因某管段满载导致廉价热源无法送达某 zone，被迫启用更贵的本地热源，增加的成本即拥堵分量。
3. **边际损耗分量**：管段热损约束的对偶值——因输送距离增加导致的热量损耗，需额外出力补偿。

工程解读：若 A zone 的热价 LMP 为 380 元/MWh（其中能量分量 320 + 拥堵 45 + 损耗 15），B zone 为 325 元/MWh（能量 320 + 拥堵 0 + 损耗 5），则 A 与 B 的热价差（55 元/MWh）完全由拥堵（45）和损耗差（10）解释——说明连接 A 与 B 的管段是瓶颈，扩容该管段即可降低 A 区的热价。

---

## 4. ε-约束法与 Pareto 前沿

### 4.1 为什么不用加权和？

供热系统规划面临两个互相冲突的目标：**成本最小化**与**碳排放最小化**。低成本方案多为高碳（多用 CHP/煤电），低碳方案成本更高（多用热泵/电锅炉）。

一种直观的处理方式是将两个目标加权求和：$\min \; w_1 \cdot \text{cost} + w_2 \cdot \text{emission}$，调整权重 $w_1, w_2$ 得到不同的成本-排放组合。这在理论上对凸可行域是完备的——每一个 Pareto 最优解都可由某个权重组合产生。然而存在两个工程上的问题：

1. **权重选择缺乏直觉**：决策者无法回答"$w_1 = 0.7, w_2 = 0.3$ 对应的碳排放上限是多少？"——权重是抽象的，碳预算是具体的。
2. **非凸 Pareto 前沿上的盲区**：在离散决策或多模态解空间中，Pareto 前沿可能是非凸的。DECISIONS.md D22 记录了一个构造性反例——两个 zone 的容量只能二选一，导致解 S$_2$(40,100) 对任何权重组合都不可达（加权和直线无法"戳到"凹入区域的点），而 ε-约束法通过固定碳排放上界直接到达。

尽管 ThermaNexus 的 optimization/ 引擎为纯 LP（不含整数变量，forge/ 的 MILP 离散决策在场景生成阶段完成、不影响优化求解），其可行域是凸的，加权和理论上等价于 ε-约束，但 ε-约束有明确的工程语义：**"碳排上限设为 80,000 tCO$_2$ 时，最便宜的方案是什么？"** 决策者理解碳预算，不需要理解权重。

### 4.2 ε-约束法的操作流程

ε-约束法将多目标优化转化为一系列单目标 LP：

$$\begin{aligned}
\text{对每个 } k = 1, 2, \dots, K: \qquad & \min \quad \text{cost} \\
& \text{s.t.} \quad \text{emission} \leq \varepsilon_k \\
& \text{所有原始约束（热平衡、容量、管段、爬坡...）}
\end{aligned}$$

具体步骤（对应于 [`thermanexus/optimization/pareto.py`](../../thermanexus/optimization/pareto.py) 的 `run_epsilon_constraint()`）：

1. **Phase 1 — 求碳排放下界**：以排放为目标最小化求解 LP，得到 `emission_min`（极限低碳方案的排放量）。
2. **Phase 2 — 求碳排放上界**：以成本为目标最小化求解 LP，得到该方案对应的排放量 `emission_max`（成本最优、排放最高的情形）。
3. **Phase 3 — ε 扫描**：在 $[\text{emission\_min}, \text{emission\_max}]$ 区间上均匀取 $K = 8 \sim 12$ 个等距点 $\varepsilon_k$，对每个 $\varepsilon_k$ 以成本最小化求解 LP（附加碳排放约束 `emission_rhs = ε_k`）。共进行 $K$ 次 LP 求解，每次 ~30-60 s（全季运行 LP），总计 ~5-12 分钟。
4. **Phase 4 — Pareto 过滤**：调用 `filter_pareto_set()` 移除非支配解（dominated solutions）。A 支配 B 的条件为：cost$_A$ $\leq$ cost$_B$ 且 emission$_A$ $\leq$ emission$_B$，且至少一个严格不等式成立。

返回的结果为 `list[SolveResult]`，按碳排放升序排列即构成 Pareto 前沿——左端为低成本高碳方案，右端为高成本低碳方案。

### 4.3 Pareto 前沿的工程解读

Pareto 前沿是一条向右下方倾斜的曲线（或折线段）——横轴为碳排放，纵轴为成本：

```
成本
^
|  · (左端点: cost=0.8亿, CO₂=120kt — 全CHP, 最便宜也最脏)
|   ·
|    ·  (中间点: cost=1.1亿, CO₂=80kt — CHP+热泵混合)
|      ·
|       ·  (膝点: MAC从约50跃升至约200元/tCO₂)
|        ·
|         ·  (右端点: cost=1.6亿, CO₂=40kt — 全热泵+余热, 最干净也最贵)
+-------------------> 碳排放 (tCO₂)
```

**左端点（cost min, emission max）**：无碳约束下的成本最优解——LP 尽可能使用最便宜的热源（通常是既有燃煤 CHP 和燃气锅炉），碳排放自然最高。该点的碳排放量标志着当前能源结构下的"默认排放"。

**右端点（cost max, emission min）**：极限减排解——所有化石燃料热源被替换为热泵、工业余热、生物质锅炉等零碳或低碳热源。成本最高，但碳排放下降至技术上可能的最低水平。

**膝点（knee point）**：Pareto 前沿上边际替代率变化最剧烈的点——在膝点左侧，降低 1 tCO$_2$ 的边际减排成本（Marginal Abatement Cost, MAC）约为 50 元；膝点之后，进一步减排的 MAC 飙升至 200 元。膝点标志着"收益递减"点——越过它后，再减排的代价不成比例地增大。项目中的 [`thermanexus/analysis/decision.py`](../../thermanexus/analysis/decision.py) 的 `knee_point()` 使用角度法（angle method）自动检测膝点：将两端点归一化到 $[0,1]$ 区间，计算相邻边向量的夹角，夹角最大的点即为膝点。

**决策者与 Pareto 前沿的交互**：前端 `ParetoChart` 组件展示 Pareto 散点图——用户点击前沿上任一点，dashboard 随即更新为该点对应的完整容量配置（哪些热源装机多少）和逐时调度方案（48 h 最冷周的调度曲线）。这是"滑动碳预算—即时查看方案—选定碳-成本平衡点"的交互式决策流程。

### 4.4 代码速览

`run_epsilon_constraint()` 的核心框架（简化示意）：

```python
# Phase 1: emission minimization
r_emin = solve(model, objective="emission")  # → emission_min

# Phase 2: cost minimization → get emission at cost-optimal
r_cmin = solve(model, objective="cost")      # → emission_max

# Phase 3: epsilon sweep
for eps in np.linspace(emission_min, emission_max, n_points):
    model.emission_rhs = pyo.Param(initialize=eps)
    r = solve(model, objective="cost")
    results.append(r)

# Phase 4: filter non-dominated
return filter_pareto_set(results)
```

`filter_pareto_set()` 的支配判断逻辑：对每一对解 $(r_i, r_j)$，若 $j$ 的成本不高于 $i$ 且排放不高于 $i$，且至少有一个严格更低，则 $i$ 被 $j$ 支配，从 Pareto 集中移除。过滤后的结果按碳排放升序排列。

---

## 5. 对偶在项目代码中的实现

### 5.1 Pyomo/HiGHS 的对偶值提取

在 Pyomo 中，对偶值的获取只需两个步骤：

```python
# Step 1: 声明对偶后缀（告诉求解器导出对偶值）
model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)

# Step 2: 求解后遍历约束，读取对偶值
for c in model.component_objects(pyo.Constraint, active=True):
    for idx in c:
        dual_val = model.dual.get(c[idx])
        if dual_val is not None:
            duals[f"{c.name}[{idx}]"] = dual_val
```

此逻辑封装在 [`thermanexus/optimization/solver.py`](../../thermanexus/optimization/solver.py) 的 `solve()` 函数中。求解成功后（termination condition 为 optimal/globallyOptimal/locallyOptimal），自动收集全部绑定约束的对偶值，填入 `SolveResult.dual_values` 字典（键为约束全名如 `"thermal_balance[0,zone_a]"`，值为 float）。若 HiGHS 未能提供对偶值（非 LP 问题或求解器错误），`dual_values` 字段留 `None`。

### 5.2 API 层的对偶暴露

`SolveResult` dataclass 是零 Pyomo 依赖的纯数据结构——API 层、benchmarks、LLM 协驾均消费此结构。API 返回的 JSON 响应中，`dual_values` 字段以 `dict[str, float]` 形式包含所有非零对偶值。前端 `ParetoChart` 可以通过 `/pareto` endpoint 获取每个 Pareto 点的 `dual_values`，实现约束级别的瓶颈诊断可视化。

### 5.3 LLM 协驾如何读取对偶值

LLM 协驾系统（§6.4 架构文档）通过 `read_dual_values` 工具（`frontend/lib/scenario-tools.ts`，~200 行 TypeScript, Sprint 4–5）读取约束对偶价格。工作流为：

1. **读取**：`read_dual_values` 调 `/optimize` endpoint 的缓存结果，返回 `dual_values` 字典。
2. **解释**：后端 `analysis/explain.py` 的 `explain_binding_constraints()` 将对偶值翻译为工程语言字符串列表。
3. **建议**：LLM 分析绑定约束清单和影子价格大小，通过 `suggestImprovement` 工具提出投资优先级建议（如"热泵容量影子价格 170 元/MWh 最高，建议优先扩容"）。
4. **闭环**：LLM 调用 `modifyCapacity` 修改场景参数 → `runOptimize` 重解 → `compareResults` 比较对偶值变化 → 验证改进效果。

这个闭环是 ThermaNexus "优化协驾"的核心——不是替代工程师做决策，而是把求解器的数学输出翻译为工程师能直接理解的瓶颈诊断和投资建议。

### 5.4 延伸阅读——相关推导

- [`ε-约束法完备性证明`](../derivations/algorithm/02-epsilon-constraint-pareto.md) —— ε-约束法的完备性证明：为什么 ε-约束到达加权和无法到达的非凸前沿点
- [`LP vs MILP 紧性实证`](../derivations/cross-disciplinary/X3-lp-milp-tightness-empirical.md) —— LP vs MILP 紧性实证：缩比算例目标函数差异 <0.5% 的实验设计与结果
- [`㶲效率三维分解`](../derivations/algorithm/28-exergy-efficiency-decomposition.md) —— 㶲效率按品位/技术/时段的三维分解方法
- [`耦合强度系数`](../derivations/algorithm/31-coupling-strength-coefficient.md) —— 耦合强度系数：量化热-电-碳三系统耦合紧密程度

---

## 6. 习题

### 习题 1：解释对偶值表

下表为某小区供热 LP（4 个热源、1 个 zone、典型日 24 h）求解后的对偶值。请回答：

| 约束 | 对偶值 |
|---|---|
| `thermal_balance[14,zone_a]` | 380 元/MWh |
| `capacity_limit[14,gas_boiler,zone_a]` | 120 元/MWh |
| `capacity_limit[14,air_source_hp,zone_a]` | 60 元/MWh |
| `capacity_limit[14,solar_thermal,zone_a]` | 0 元/MWh |
| `storage_dynamics[tank_1,14]` | 45 元/MWh |
| `ramp[14,coal_chp,zone_a]` | 30 元/MWh |
| `emission_rhs` | 55 元/tCO$_2$ |

1. 哪个约束是系统最大的瓶颈？为什么？
2. 为什么光热（solar_thermal）容量约束的对偶值为零？是否意味着光热无效？
3. 若当前碳市场配额价格为 65 元/tCO$_2$，购买配额减排还是技术改造减排更便宜？为什么？
4. 假设 14:00 的热需求增加了 5 MWh（其他条件不变），估算成本增加量。

### 习题 2：计算新约束的影子价格

在 P1 的三热源例子（CHP 320 元/MWh 上限 80 MW, 热泵 150 元/MWh 上限 60 MW, 电锅炉 500 元/MWh 上限 100 MW, 热需求 100 MW）的基础上，新增一个约束：**CHP 最小出力不低于 20 MW**（$x_1 \geq 20$）以维持热备。求解新最优解，并计算以下约束的影子价格：

1. 热平衡约束（等式）
2. CHP 容量上限（$x_1 \leq 80$）
3. CHP 最小出力（$x_1 \geq 20$）
4. （*思考题*）电锅炉容量上限（$x_3 \leq 100$）

提示：最小出力约束 $x_1 \geq 20$ 等价于 $-x_1 \leq -20$，为 $\leq$ 型不等式，其对偶变量 $\geq 0$。但影子价格的经济意义是"放松约束能省多少钱"——对于 $\geq$ 型约束，"放松"意味着减小右端项（从 20 降到 19），经济学意义不同于容量上限。

### 习题 3：绘制 Pareto 前沿并识别膝点

下表为一供热系统的 6 个 Pareto 最优解（已按碳排放升序排列）。

| 点 | 年化成本（万元） | 年碳排放（ktCO$_2$） |
|---|---|---|
| A | 6,200 | 45 |
| B | 6,800 | 42 |
| C | 7,600 | 38 |
| D | 9,000 | 35 |
| E | 12,000 | 33 |
| F | 17,000 | 32 |

1. 在坐标纸上绘制这 6 个点（横轴碳排放，纵轴成本），手绘连接它们的 Pareto 前沿。
2. 计算每相邻两点间的边际减排成本（MAC, 万元/ktCO$_2$），找出 MAC 变化最大的区间——膝点所在的区间。
3. 若碳排放配额约束设为 $\varepsilon = 40$ ktCO$_2$（即排放不得超过 40,000 tCO$_2$），根据 Pareto 前沿，最优成本约为多少？该解与 A 点相比，减少 5 kt 碳排放每年多花多少？
4. （*思考题*）如果出现点 G（成本 8,500 万元, 碳排放 40 ktCO$_2$），它是否被 Pareto 前沿上的某个点支配？被哪个点支配？

---

## 延伸阅读

- **Schweppe, F. C., Caramanis, M. C., Tabors, R. D., & Bohn, R. E. (1988).** *Spot Pricing of Electricity*. Kluwer Academic Publishers. —— LMP 三分量分解的原始文献。本书建立的边际能量/拥堵/损耗三层定价框架，是节点电价理论的基础，同样适用于供热系统的热价分析。
- **Mavrotas, G. (2009).** Effective implementation of the ε-constraint method in multi-objective mathematical programming problems. *Applied Mathematics and Computation*, 213(2), 455–465. —— ε-约束法在 LP/MILP 框架下的标准实现参考。指出了加权和的凹前沿盲区及 ε-约束的完备性条件。
- **Wirtz, M., et al. (2023).** A two-stage stochastic programming approach for the design of district heating networks under demand uncertainty. —— 将 LMP 分解框架应用于供热网络的近期文献，在附录 D 中讨论 Nordhaus (1977) 热价与 LMP 的数学同构。
- **项目代码**：`thermanexus/optimization/pareto.py`（163 行, ε-约束实现）、`thermanexus/analysis/explain.py`（101 行, 对偶值解释器）、`thermanexus/analysis/decision.py`（91 行, Pareto 膝点检测）、`thermanexus/optimization/solver.py`（115 行, 对偶提取逻辑）——所有文件均为已实现的动手阅读材料。
- **项目推导**：`docs/derivations/algorithm/02-epsilon-constraint-pareto.md`（ε-约束法完备性证明与构造性反例）、`docs/derivations/algorithm/16-explain.md`（对偶值解释算法, 计划中）。
- **项目决策**：`DECISIONS.md` D22——ε-约束反例修正（不共线四点替换，展示加权和的非凸盲区）。

---

> **已用约定**：行内公式以 `$...$` 包裹，行间公式以 `$$...$$` 包裹。英文术语首次出现时标注中文。代码引用使用项目相对路径。参考文献采用作者-年份制。

> *P2 LP 进阶 · ThermaNexus 先修教程 · 2026-06-30*
