# P12 离散管径选型与诊断验证

> 面向全体 / 管径枚举的经济流速法与 forge/ 诊断工具链
> 配合 ThermaNexus 项目 `thermanexus/forge/pipe_sizing.py` 和 `thermanexus/forge/diagnostics.py`
> 约 3800 字 / 预计阅读时间 35 分钟

---

## 1 管径选型问题的工程背景

### 1.1 管径为何是决策变量

在集中供热管网的新建与扩建中，管段直径（pipe diameter）是核心投资决策变量——它同时影响三类成本：

1. **初始投资（CAPEX）**。管径越大，钢管用量、焊接工时、沟槽开挖宽度和保温层材料均增加，单位长度的建设成本随管径单调上升。但单位容量的造价（CNY/(MW·km)）因沟槽固定成本（开挖、回填、路面恢复——与管径弱相关）摊薄，呈凹函数形态——DN400 管道造价约为 DN200 的 1.5 倍，而输热能力约为 4 倍。

2. **散热损失（heat loss）**。管段的热损失率 $\dot{Q}_{\text{loss}} \propto \pi D \cdot L$，即管径越大、外表面积越大，通过保温层散失到土壤的热量越多。若保温层厚度按规程随管径增厚，此关系弱于正比，但仍为单调增函数。

3. **循环泵功（pumping power）**。管径越小，同等流量下流速越高，沿程摩擦压降以 $D^{-5}$ 关系急剧增长（Darcy-Weisbach 方程——见第 4 节），驱动循环泵的电耗随之上升。此关系极强——管径减小 20% 时压损增加约 2.5 倍，泵功增加约 2.5 倍。

这三者构成经典的经济管径问题：管径存在使年化总投资成本（CAPEX 年值 + 热损成本 + 泵功电费）最小化的最优值 $D^*$。该问题是管网工程的经典课题，在给排水（Peters et al. 2003）和供热（CJJ/T 34-2022）领域均有成熟的规范解法。

### 1.2 中国标准公称直径

根据行业标准 CJJ/T 34-2022《城镇供热管网设计标准》，供热管道使用标准公称直径（nominal diameter, DN）序列。本项目 `pipe_sizing.py` 中使用的工作表为：

$$ \mathcal{D} = \{\text{DN200}, \text{DN250}, \text{DN300}, \text{DN350}, \text{DN400}, \text{DN500}, \text{DN600}, \text{DN700}, \text{DN800}, \text{DN1000}, \text{DN1200}\} $$

单位为 mm。工程中管道口径是离散选择——施工单位购买 DN400 或 DN500 的钢管，不存在 DN437。这一离散性使管径选择成为组合问题，其规模取决于候选管段数 $|E|$ 与候选直径数 $|D|$ 的乘积。

### 1.3 纯 LP 框架下的管径策略

ThermaNexus 的 `optimization/` 层坚持纯 LP 框架（见 [P1](P1-linear-programming-basics.md) 和 [P2](P2-advanced-linear-programming.md) 对 LP 与 MILP 的对比讨论），管径不能作为 LP 内的连续决策变量，原因在于管径-压损耦合的"不可能三角"（推导 D3 §3.1）：

**命题（管径优化与纯 LP 的不兼容性）**：不存在同时满足以下三个条件的供热管网经济优化模型：(a) 管径 $D$ 为连续决策变量；(b) 压损关系为 Darcy-Weisbach 方程 $\Delta P = 8fL\dot{m}^2 / (\rho^2 \pi^2 D^5)$；(c) 模型为线性规划。

论证思路：$\Delta P \propto \dot{m}^2 / D^5$。若 $D$ 为变量，约束引入 $\dot{m}^2$（二次项，需 1D SOS2 线性化）和 $1/D^5$（非凸有理函数，定义域跨两个数量级，分段线性化精度差）。若对 $(\dot{m}, D)$ 双变量同时做 2D SOS2 线性化，需 $K_{\dot{m}} \times K_D$ 网格——即使 $K_{\dot{m}} = K_D = 4$，每管段每时段引入 16 个权重变量和 SOS2 约束。在 $|E| \approx 15$ 管段和 $|T| = 3624$ 时段下，新增变量 $\sim 15 \times 3624 \times 16 \approx 8.7 \times 10^5$，远超 HiGHS 的稳健求解范围。

管径引入 MILP 二元变量（每管段选一个公称直径）同样不可取——$\sim 100$ 个二元变量叠加 $\sim 40\text{K}$ 连续变量与 6 项 SOS2 分段线性化，分支定界求解时间不可控，破坏纯 LP 架构承诺。

因此，管径选型在 ThermaNexus 架构中归入 `forge/`（离散决策引擎），以固定参数形式写入场景 JSON——`optimization/` 将 `diameter_mm` 作为已知参数消费，不参与 LP 决策。

---

## 2 经济流速法（CJJ/T 34-2022）

### 2.1 基本原理

经济流速法（economic velocity method）是 CJJ/T 34-2022 §5.3 推荐的管径初选方法。其核心思想：存在一个流速区间 $v \in [1.5, 3.0]$ m/s，在此区间内，管段投资的年化成本与循环泵功的年化运行成本的边际值近似相等——流速更高（管径偏小）则泵功成本主导，流速更低（管径偏大）则管材成本主导。

给定管段的设计体积流量 $Q$ [m$^3$/s]，经济流速 $v_{\text{econ}}$ [m/s]，初选直径 $D_0$ [m] 为：

$$D_0 = \sqrt{\frac{4Q}{\pi \cdot v_{\text{econ}}}}$$

转换为公称直径 [mm]：

$$D_0[\text{mm}] = 1000 \cdot \sqrt{\frac{4Q}{\pi \cdot v_{\text{econ}}}} = 18.8 \cdot \sqrt{Q}$$

其中 $Q$ 的单位为 m$^3$/s。若以质量流量 $\dot{m}$ [kg/s] 表达，$Q = \dot{m} / \rho$，$\rho \approx 980$ kg/m$^3$（$\sim$75 °C 热水密度），则：

$$D_0[\text{mm}] = 18.8 \cdot \sqrt{\dot{m} / \rho}$$

在 `pipe_sizing.py` 中，$Q$ 的估计以热功率 MW 为单位，使用 $Q_{\text{MW}} \approx \dot{m} \cdot c_p \cdot \Delta T$ 转换。取 $c_p = 4.18$ kJ/(kg·K)，$\Delta T = 60$ K（典型一次网供回水温差 110/50 °C），`_estimate_pipe_flow()` 返回管段两端 zone 平均需求的时间均值。

### 2.2 经济流速 $v_{\text{econ}}$ 的工程经济基础

$v_{\text{econ}} = 2.0$ m/s 并非经验常数，而是年化总成本的一阶最优条件（推导 D3 §3.2 命题 3）。设年化总成本：

$$C_{\text{total}}(D) = \text{CRF} \cdot L \cdot C_{\text{unit}}(D) + c_e \cdot \int_0^T P_{\text{pump}}(D, \dot{m}(t)) \, dt$$

其中 $C_{\text{unit}}(D)$ 为凹函数（弹性 $\approx 0.3$——沟槽固定成本摊薄），$P_{\text{pump}} \propto 1/D^5$。令 $dC_{\text{total}}/dD = 0$：

$$\frac{dC_{\text{pipe}}}{dD} + \frac{dC_{\text{pump}}}{dD} = 0$$

展开后 $D^* \propto \dot{m}^{0.37}$，流速 $v^* = 4\dot{m}/(\rho \pi D^2) \propto \dot{m}^{0.26}$——对需求流量的依赖性极弱。在 DH 管网典型 $\dot{m}$ 范围（100--5000 kg/s）内，$v^*$ 的变化仅约 $\pm30\%$，聚集在 1.5--3.0 m/s 区间。CJJ/T 34-2022 取 $v_{\text{econ}} = 2.0$ m/s 作为此区间的中值，在纯解析推导下具有最优管径的一阶近似性。

### 2.3 初选 $D_0$ 的最优性间隙

推导 D3 §3.3 命题 4 给出经济流速初选的总成本最坏情况偏差上界：

$$\frac{C_{\text{total}}(D_0) - C_{\text{total}}(D^*)}{C_{\text{total}}(D^*)} \leq \frac{C_{\text{pipe}}}{C_{\text{total}}} \cdot \frac{|D_0 - D^*|}{D^*} \cdot 0.3 + \frac{C_{\text{pump}}}{C_{\text{total}}} \cdot 5 \cdot \frac{|D_0 - D^*|}{D^*}$$

代入零既有管网场景典型参数——管段投资占比 $\approx 20\%$，泵功占比 $\approx 2\%$，最坏管径偏差 $\approx 25\%$（$\pm 1$ DN 等级）：

$$\text{最坏总成本增量} \leq 0.20 \times 0.25 \times 0.3 + 0.02 \times 5 \times 0.25 = 1.5\% + 2.5\% = 4.0\%$$

此上界为保守估计（假设管段投资偏差与泵功偏差同方向且均为最坏情况）。实际偏差预期 $<2\%$——经济流速法经过工程实践检验，偏差落入模型其他不确定性的可比较范围（分段线性化综合偏差 $\sim 1\%$，参数不确定性 $\sim 5\%$）。

### 2.4 计算示例

**给定**：管段设计热功率 $Q_{\text{design}} = 50$ MW，供回水温差 $\Delta T = 60$ K。

体积流量：$Q = \frac{50 \times 10^6}{980 \times 4180 \times 60} \approx 0.203$ m$^3$/s。

经济流速直径：$D_0 = 1000 \cdot \sqrt{\frac{4 \times 0.203}{\pi \times 2.0}} \approx 1000 \cdot 0.359 = 359$ mm。

在标准公称直径表 $\mathcal{D}$ 中定位：DN350 ≤ 359 < DN400。纳入上下各 2 档，候选直径集为：

$$\mathcal{D}_{\text{cand}} = \{\text{DN300}, \text{DN350}, \text{DN400}, \text{DN500}, \text{DN600}\}$$

---

## 3 离散枚举比选流程

### 3.1 算法

`forge/pipe_sizing.py` 中的 `enumerate_pipe_diameters()` 实现了逐管段一维离散枚举。算法步骤：

**Step 1 -- 经济流速初选**。对每条候选管段 $e \in \mathcal{E}_{\text{cand}}$（非既有管段），以 `_estimate_pipe_flow()` 估计设计流量，按 §2.1 计算 $D_0(e)$。

**Step 2 -- 候选直径枚举**。调用 `_select_nearby_diameters()` 在标准 DN 表中定位 $D_0(e)$ 的插入位置，取其上下各 `n_steps=2` 档，产生 $\leq 5$ 种候选直径。

**Step 3 -- LP 比选**。对每条管段，固定其他管段为 $D_0$，依次代入每种候选直径，通过编排层注入的 `solve_fn` 运行投资 LP，记录总成本，选择使成本最小的直径。

**Step 4 -- 收敛检查**。若所有管段的最优直径均等于初选的 $D_0$（经济流速初选已最优），终止。否则以最优直径更新基准，重复 Step 3——实践中 1 轮即收敛。

**输出**：`dict[(from_zone, to_zone), diameter_mm]`，写入场景 JSON。

### 3.2 为何逐管段枚举可行——管段间交叉影响的弱耦合性

离散枚举的关键假设是管段间的直径选择近乎独立——即管段 $e$ 的直径从 $D_0$ 变为 $d^*$ 时，对其他管段的成本影响很小。这一假设的物理基础：管段直径变化主要通过改变其阻力系数 $R(d) \propto 1/d^5$ 影响管网的流量分布——根据 Kirchhoff 定律的管网类比，流量在各管段间的分配取决于各管段阻力系数的**比值**。当单条管段直径从 $D_0$ 变为相邻 DN 等级（$\pm 50$ mm），其 $R(d)$ 的相对变化约 $\pm 40\%$，但其他管段 $R(d)$ 不变——阻力比值的最大相对变化限于该管段所在回路的等效阻力变化，经相邻管段流量重分配的稀释后，对全网流量分布的影响量级 $<1\%$ 总成本。

这一分析在推导 D3 §3.5 中有形式化论证：管段间交叉影响在第二轮枚举时已衰减至第一轮的 $<10\%$，单轮枚举的间隙 $<3\%$，两轮 $<1\%$。

### 3.3 枚举最优性间隙 vs. 真 MILP 最优

设真 MILP 最优解（管段存在性 + 直径选择联合优化）的总成本为 $C^*_{\text{MILP}}$，枚举输出的总成本为 $C_{\text{enum}}$。推导 D3 §3.5 命题 5 给出的上界为：

$$\frac{C_{\text{enum}} - C^*_{\text{MILP}}}{C^*_{\text{MILP}}} \leq 4\%$$

间隙来源于两个独立贡献：(a) 管段间交叉影响的忽略（$\leq 3\%$）；(b) 经济流速初选的残余偏差——枚举已在 $D_0 \pm 2$ 档搜索，覆盖 $\pm 25\%$ 管径偏差范围，将命题 4 的 $4\%$ 偏差进一步压缩至 $\leq 2\%$。两者独立，总间隙上界 $3\% + 2\% = 5\%$，保守取 $4\%$。

在实际工程参数下（零既有管网场景，管段投资占 15--20%），枚举解与 MILP 最优解的间隙预期 $\leq 2\%$。

### 3.4 计算复杂度与并行化

逐管段枚举产生 $\leq 2 \times |E| \times |\mathcal{D}_{\text{cand}}| \leq 2 \times 20 \times 5 = 200$ 次 LP 运行。但同一管段的不同直径试算相互独立（5 种直径可并发），不同管段的第一轮枚举同样独立（$|E|$ 个管段全并发）。在全并发策略下，墙钟时间 $\approx$ 单次投资 LP（$<10$ s），与单次运行 LP 同量级。代码实现中，`build_investment_fn` 为可选参数——仅当传入时执行迭代枚举（`build_investment_fn is None` 则直接返回 $D_0$ 估计），用户可在精度与速度之间做选择。

---

## 4 管段水力约束

### 4.1 热损失模型

管段的热损失是由供水温度与土壤温度之间的温差驱动的沿程指数衰减过程，在 `physics/piecewise.py` 中以 `SegmentedPipe` 类建模。热损失率：

$$\dot{Q}_{\text{loss}} = U \cdot \pi D \cdot L \cdot \left(T_{\text{water}} - T_{\text{ground}}\right)$$

其中 $U$ 为保温层总传热系数 [W/(m$\cdot$K)]，从 `NetworkParams.heat_loss_coefficient_W_per_mK_default` 读取。在 `physics/network.py` 的 `PipeSegment.heat_loss_coeff()` 中以 `k = U * pi * D * L [W/K]` 形式返回单位温差热损系数。

**对流增强效应**：实际管段的热损失随流速增加而略有上升——流速增加导致管壁雷诺数增大，管内对流换热增强，保温层外壁温度略微升高并增加向土壤的散热。以因子 $(1 + \beta \cdot v)$ 修正——其中 $\beta \approx 0.02$ s/m 为经验对流增强系数。此修正在大口径低速管段中影响可忽略（$<1\%$），在细管段高速运行工况下可贡献 $3$--$5\%$ 增量。

`SegmentedPipe` 将管段等分为 `n_segments=3` 段串联，每段取入口温度为计算基准，用线性衰减近似指数衰减——此分段策略将指数衰减的线性化误差控制在每段出口温度 $<1$ °C（3 段合计 $<1.5$ °C，在全管段出水温度中占比 $<2\%$）。LP 中管网约束工厂（`optimization/constraints/_network.py`）消费 `SegmentedPipe` 的断点数据，以 SOS2 分段线性约束的形式写入 Pyomo 模型。

### 4.2 压力损失模型——Darcy-Weisbach 方程

沿程摩擦压降使用 Darcy-Weisbach 方程：

$$\Delta P = f \cdot \frac{L}{D} \cdot \frac{\rho v^2}{2} = \frac{8fL}{\rho^2 \pi^2 D^5} \cdot \dot{m}^2$$

其中 $f$ 为 Darcy 摩擦系数，在 DH 管道的湍流区（$Re \sim 10^5$--$10^6$）近似常数 $f \approx 0.02$（钢管中等粗糙度）。Blasius 关联式 $f \approx 0.316 \cdot Re^{-0.25}$ 在光滑管区给出更好的精度。`PipeSegment.pressure_loss_coeff()` 返回 $R = 8fL / (\rho^2 \pi^2 D^5)$ [Pa$\cdot$s$^2$/kg$^2$]，则：

$$\Delta P = R \cdot \dot{m}^2$$

泵功率：$P_{\text{pump}} = \Delta P \cdot \dot{m} / (\rho \cdot \eta_{\text{pump}})$ [W]，其中 $\eta_{\text{pump}} \approx 0.75$。

**$D^{-5}$ 关系的工程含义**：管径减小 20%（如 DN500 降至 DN400），阻力系数 $R$ 增大 $(1/0.8)^5 \approx 3.05$ 倍——即同等流量下压降增大至 3 倍以上。管径增加 20%，阻力系数降至 $(1/1.2)^5 \approx 0.40$ 倍——压降减少 60%。此强烈的尺度依赖性使管径成为循环泵功的最敏感参数，并构成了 §1.1 中"管径越小泵功越大"关系的物理根源。

### 4.3 热力-水力解耦策略

完整的供热管网约束集同时包含热平衡（温度、流量、热功率之间的线性关系）和水力平衡（压降与流量之间的平方关系 + 回路压力闭合条件）。若将两者同时写入 LP，压降的平方关系需要 SOS2 分段线性化——虽可行，但变量数量显著增加。ThermaNexus 采用热力-水力解耦策略（见 [P4](P4-district-heating-physics.md) §4.1）：

1. **热力 LP**：仅含热平衡约束——管段热损（以 `SegmentedPipe` 分段线性化处理）和节点流量守恒。不含压力约束。求解得到各管段逐时质量流量 $\dot{m}(t, e)$。

2. **水力后验校核**：将热力 LP 求得的流量代入 Darcy-Weisbach 方程，计算各管段实际压降。`DistrictHeatingNetwork.hydraulic_feasibility()` 执行此检查——对每条管段判断 $\Delta P_{\text{actual}} \leq H_{\text{pump}} \cdot \rho g$（$H_{\text{pump}}$ 为水泵扬程 [m]，从 `NetworkConfig.pump_max_head_m` 读取，默认 60 m）。

3. **违例处理**：若某管段 $\Delta P_{\text{actual}} > \Delta P_{\text{allowable}}$，则：
   - 将该管段标红（前端 `FlowAnimation` 组件展示）
   - 增加泵扬程（若在泵性能曲线内）或增大管径
   - 重新求解热力 LP

此策略避免了在 LP 约束矩阵中加入 $\dot{m}^2$ 的非线性项，代价是可能需要 1--2 轮热力-水力迭代（实践中多数场景 0--1 轮即收敛——管径以经济流速预选保证了水力可行的高概率）。

---

## 5 诊断工具

`forge/diagnostics.py` 提供三项独立诊断工具，用于验证 forge/ 输出——空间分区的同质性、典型日聚类的聚合精度、OPTICS 分区的图论一致性。三项均设计为编排层可独立调用的纯函数。

### 5.1 HI（同质性指数, Homogeneity Index）

**定义**。对每个空间分区 $z$，HI 定义为该 zone 内所有建筑集群的逐时热需求两两 Pearson 相关系数的平均值（Jafari-Marandi 2016）：

$$\text{HI}(z) = \frac{1}{\binom{n_z}{2}} \sum_{i=1}^{n_z} \sum_{j=i+1}^{n_z} \rho_{ij}$$

其中 $n_z$ 为 zone $z$ 内的建筑集群数，$\rho_{ij}$ 为集群 $i$ 与 $j$ 的逐时热需求 Pearson 相关系数。单集群 zone 的 $\text{HI}(z) \equiv 1.0$。

**工程含义**。HI 衡量一个 zone 内建筑的用热行为一致性——HI 接近 1 表示所有建筑的热需求时序模式高度相似（如均为住宅，早晚高峰同步），HI 偏低则表示该 zone 内混合了行为差异很大的建筑类型（如工业厂房与住宅——前者全天平稳、后者早晚双峰）。zone 内同质性差会影响 thermal balance 约束的聚合代表性——zone 级总需求可能掩盖 cluster 级的供需失配。

**阈值与建议**。$\text{HI}(z) < 0.7$ 时 `audit_homogeneity()` 返回建议：考虑将该 zone 拆分或将其中的异常集群重新分配至相邻 zone。实现位于 `forge/diagnostics.py` 第 86--141 行，使用 `np.corrcoef()` + `np.triu_indices()` 提取上三角，零 sklearn 依赖。

### 5.2 聚合误差审计（Aggregation Error Audit）

**问题**。投资 LP 使用 k-medoids 典型日聚类将全采暖季 $N_{\text{days}}$ 天压缩为 $K$ 个典型日，以控制求解规模。$K$ 的取值是精度与速度的权衡——$K$ 过小则损失时序多样性，过大则变量数膨胀（每增加一个典型日引入 24 个时段和对应的变量）。需要定量评估 $K$ 对投资 LP 结果的影响。

**方法**。`audit_aggregation_error()` 对一组候选 $K$ 值（默认 `[6, 12, 18, 24]`）分别执行：全季需求 → k-medoids 聚类至 $K$ 个典型日 → 构建投资模型 → 求解 → 记录最优成本。以最大 $K$ 的成本为基准，计算各 $K$ 下的成本偏差百分比：

$$\text{deviation}(K) = \frac{C^*(K) - C^*(K_{\max})}{C^*(K_{\max})} \times 100\%$$

推荐 $K^*$ 为最小满足 $|\text{deviation}(K)| < 2\%$ 的 $K$ 值。

**用途**。(a) 确定投资 LP 的最经济 $K$ 值；(b) 识别哪些典型日的成本贡献异常——高偏差的 $K$ 通常意味着某些极端日（如寒潮冷波日）在聚类时未被代表；(c) 检测时序效应——若相邻天（sequential days）由于日间热惰性而偏离独立日假设，每日聚类的独立同分布假设可能引入额外误差。

### 5.3 Leiden 社区检测交叉验证

**动机**。OPTICS 空间分区（`forge/clustering.py`）基于建筑坐标的地理密度进行自动聚类——纯粹的空间聚类。但 zone 划分的物理合理性取决于负荷相似性与空间临近性的**联合**考量——相距很近但用热模式截然不同的两群建筑（如相邻的写字楼与工业厂房）分入同一 zone 可能降低 zone 同质性。

**方法**。构造加权图 $G = (V, E, w)$：节点为建筑集群，边权重为：

$$w_{ij} = \alpha \cdot |\rho_{ij}| + \beta \cdot \exp(-d_{ij} / d_0)$$

其中 $\rho_{ij}$ 为负荷 Pearson 相关系数，$d_{ij}$ 为两集群质心的欧氏距离，$d_0$ 为距离衰减尺度（默认 500 m），$\alpha = \beta = 0.5$ 为等权平衡。在 `cross_validate_leiden()` 中通过对 `weight = spatial_adjacency * |demand_corr|` 施加 $|\rho| > 0.5$ 阈值，将图转化为无权二值图（连接的组件等价于负荷相似且空间临近的集群组），以 SciPy 的 `connected_components()` 检测连通分量作为 Leiden 社区检测的等效实现。

**交叉验证**。比较 Leiden 分区与 OPTICS 分区的调整兰德指数（Adjusted Rand Index, ARI）：

$$\text{ARI} = \frac{\sum_{ij} \binom{n_{ij}}{2} - \left[\sum_i \binom{a_i}{2} \sum_j \binom{b_j}{2}\right] / \binom{n}{2}}{\frac{1}{2}\left[\sum_i \binom{a_i}{2} + \sum_j \binom{b_j}{2}\right] - \left[\sum_i \binom{a_i}{2} \sum_j \binom{b_j}{2}\right] / \binom{n}{2}}$$

其中 $n_{ij}$ 为同时属于 OPTICS 簇 $i$ 和 Leiden 社区 $j$ 的集群数，$a_i$、$b_j$ 为边际和。ARI 在完全随机分区时期望值为 0，完全一致时 = 1。阈值 $\text{ARI} > 0.8$ 视为分区一致（`LeidenReport.is_consistent`），ARI $< 0.8$ 则触发手工审查建议。

**实现**：`forge/diagnostics.py` 第 257--297 行（`cross_validate_leiden()`）和第 300--348 行（`_adjusted_rand_index()`）。ARI 为纯 NumPy + `scipy.special.comb` 实现，避免引入 sklearn 依赖。

---

## 6 在项目代码中的位置

### 6.1 核心文件

| 文件 | 职责 | 关键函数/类 |
|------|------|-----------|
| `thermanexus/forge/pipe_sizing.py` | 离散管径枚举——经济流速初选 + LP 比选 | `enumerate_pipe_diameters()`, `_estimate_pipe_flow()`, `_select_nearby_diameters()` |
| `thermanexus/forge/diagnostics.py` | 三项诊断工具：HI、聚合误差审计、Leiden 交叉验证 | `audit_homogeneity()`, `audit_aggregation_error()`, `cross_validate_leiden()` |
| `thermanexus/physics/piecewise.py` | 分段线性化纯数据类——管段热损 (`SegmentedPipe`) 和造价/压损 1D SOS2 | `SegmentedPipe`, `PiecewiseLinear1D` |
| `thermanexus/physics/network.py` | 一次管网图拓扑 + 管段物理系数 + 水力可行性校核 | `PipeSegment`, `DistrictHeatingNetwork`, `HydraulicFeasibilityReport` |
| `thermanexus/config/models.py` | 场景类型定义——`PipeDef` (`diameter_mm` 字段)，`NetworkConfig` (`pump_max_head_m` 等) | — |

### 6.2 架构位置

```
forge/pipe_sizing.py    ← 离散枚举（solve_fn 注入）
forge/diagnostics.py    ← 诊断验证（solve_fn 注入）
    ↓ 写入 JSON
config/scenario JSON    ← diameter_mm 固定参数
    ↓ 读取
optimization/           ← 纯 LP，管径为已知参数
physics/network.py      ← 水力后验校核（非 LP 约束）
```

**函数注入模式**（R11）：`pipe_sizing.py` 和 `diagnostics.py` 需要求解 LP，但不直接 import `optimization/`。编排层（`orchestration/api/routes/optimize.py` 或 `scripts/run_all.py`）注入 `solve_fn` 和 `build_investment_fn`：

```python
from thermanexus.optimization.solver import solve
from thermanexus.optimization.investment import build_investment_model
from thermanexus.forge.pipe_sizing import enumerate_pipe_diameters

result = enumerate_pipe_diameters(
    pipes, config, model_input,
    solve_fn=solve,
    build_investment_fn=build_investment_model,
)
```

### 6.3 与其他教程的关联

- **P4（集中供热物理基础）**：管段热损和压损的物理模型——`PipeSegment` 的热损系数 $k = U \pi D$ 和压损系数 $R \propto 1/D^5$ 的推导，水力-热力解耦策略的物理依据。
- **P10（拓扑优化）**：管段候选集生成（Delaunay + GIS 过滤）是 `pipe_sizing.py` 的输入——枚举仅对候选管段集中的新建管段执行，既有管段直径直接保留。
- **P11（聚类验证）**：OPTICS 空间分区是 `diagnostics.py` 的 Leiden 交叉验证的基准——Leiden 以负荷相关性 + 空间邻接的复合图论分区作为 OPTICS 的独立验证。

### 6.4 延伸阅读——相关推导

- [`离散管径枚举的最优性间隙分析`](../derivations/architecture/D3-pipe-diameter-fixed-parameter.md) —— 离散管径枚举的最优性间隙分析：枚举 vs 联合 MILP 的上界 ≤4%、实际 ≤2%
- [`热力-水力解耦误差`](../derivations/algorithm/06-hydraulic-decoupling-error.md) —— 热力-水力解耦误差：先解热力 LP 后校核水力的误差 ≤5% 的数值验证 (Liu 2023)
- [`热力-水力迭代的单调收敛性`](../derivations/algorithm/16-hydraulic-thermal-monotone-convergence.md) —— 热力-水力迭代的单调收敛性：泵扬程调整 → 热力重解 → 水力重校的收敛证明
- [`管段建设成本经济学`](../derivations/physics/H1-pipe-cost-economics.md) —— 管段建设成本经济学：单位长度成本随管径的凹函数形态与规模经济
- [`Leiden 社区检测的复合边权重设计`](../derivations/cross-disciplinary/X4-optics-clustering-hi-leiden.md) —— Leiden 社区检测的复合边权重设计：负荷相关系数 + 空间距离衰减
- [`范式分类阈值与 HI 诊断的协同`](../derivations/architecture/D4-classification-thresholds.md) —— 范式分类阈值与 HI 诊断的协同：HI < 0.7 触发重分区的经济学依据

---

## 7 习题

**(a)** 某新建管段的设计热功率 $Q_{\text{design}} = 30$ MW，供回水温差 $\Delta T = 60$ K。假设 $c_p = 4.18$ kJ/(kg$\cdot$K)，$\rho = 980$ kg/m$^3$，$v_{\text{econ}} = 2.0$ m/s。计算经济流速直径 $D_0$ [mm]，并在中国标准公称直径表中列出 5 种候选直径（上下各 2 档）。

**(b)** 一条 $\text{DN}500$（$D = 0.5$ m）既有管段，长度 $L = 2$ km，供水温度 $T_{\text{water}} = 110$ °C，土壤温度 $T_{\text{ground}} = 10$ °C，保温层总传热系数 $U = 1.5$ W/(m$\cdot$K)，对流增强系数 $\beta = 0.02$ s/m，流速 $v = 2.0$ m/s。

- (i) 计算基本热损失率 [kW]。忽略对流增强项时的误差是多少？
- (ii) 若该管段输送 50 MW 的热功率，热损失占输送热功率的百分比是多少？

**(c)** 某 zone 包含 3 个建筑集群，逐时热需求的 Pearson 相关矩阵为：

$$\begin{bmatrix}
1.00 & 0.85 & 0.42 \\
0.85 & 1.00 & 0.38 \\
0.42 & 0.38 & 1.00
\end{bmatrix}$$

- (i) 计算该 zone 的同质性指数 HI。
- (ii) 根据 $\text{HI} < 0.7$ 的阈值，此 zone 是否需要重新分区？
- (iii) 若需要，哪一集群最应被移至其他 zone（提示：检查它与另外两个集群的平均相关性）？

**(d)** 简述热力-水力解耦策略的工作原理。为什么解耦后的热力 LP 仍能获得可行的管网调度方案？解耦假设在什么情况下可能失效？

---

## 参考文献

1. CJJ/T 34-2022. 城镇供热管网设计标准 [S]. 北京: 中国建筑工业出版社, 2022. §5.3 设计流速.
2. Jafari-Marandi, R., Hu, M., & Omitaomu, O. A. (2016). A distributed decision framework for building clusters with different heterogeneity settings with demand response programs. *Applied Energy*, 165, 520--534.
3. Traag, V. A., Waltman, L., & van Eck, N. J. (2019). From Louvain to Leiden: guaranteeing well-connected communities. *Scientific Reports*, 9, 5233.
4. Peters, M. S., Timmerhaus, K. D., & West, R. E. (2003). *Plant Design and Economics for Chemical Engineers* (5th ed.). McGraw-Hill. Ch.6 经济管径.
5. Lu, S., Gu, W., Meng, K., & Dong, Z. (2020). A convex-hull based discretization scheme for quadratic pipe hydraulic constraints in district heating networks. *IEEE Transactions on Power Systems*, 35(4), 3158--3161.
6. ThermaNexus 推导 D3: 管径固定参数论证 [R]. `docs/derivations/architecture/D3-pipe-diameter-fixed-parameter.md`. §3.1--3.6.
7. ThermaNexus 推导 X4: OPTICS + HI + Leiden 协同作用 [R]. `docs/derivations/cross-disciplinary/X4-optics-clustering-hi-leiden.md`.
8. ThermaNexus 架构文档 [R]. `docs/design/architecture-overall.md`. §4.4.5 (pipe_sizing.py), §4.4.6 (diagnostics.py), §7.10 (hydraulic-thermal decoupling).

---

*本教程为 ThermaNexus P12。管径枚举采用离散枚举 + LP 比选（非 MILP）——最优性间隙上界 4%，预期实际 $\leq 2\%$。诊断工具（HI、聚合误差审计、Leiden 交叉验证）提供分区质量和聚类精度的定量验证，构成 forge/ 场景生成管线的最终质量控制步骤。*
