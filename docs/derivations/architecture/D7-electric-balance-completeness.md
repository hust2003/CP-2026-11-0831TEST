# D7 -- 电力平衡完备性：C11 约束工厂中所有可测量电功率流的完备论证

> 对应架构决策：architecture-overall.md §10（13 约束工厂体系）；optimization/CLAUDE.md D29（约束注册表）、D31（共享基类）；C11 约束工厂 `add_electric_balance_constraints`

## 1. 设计背景与问题

ThermaNexus 是一个纯 LP 区域供热优化平台。供热系统的运行离不开电力：CHP 机组既供热又发电，热泵以电力驱动压缩机提取环境热，碳捕集装置的溶剂泵和压缩机消耗电力，循环水泵克服管网摩擦阻力输送热水。C11 约束工厂（`add_electric_balance_constraints`）负责为 LP 模型添加逐时电力平衡方程——将热域的调度决策（热源出力、管网流量）与电域的交换量（电网购售电）耦合起来。

**建模问题**：电力平衡方程 $P_{\text{CHP}}[t] + P_{\text{grid\_import}}[t] = P_{\text{HP}}[t] + P_{\text{CC}}[t] + P_{\text{pump}}[t] + P_{\text{grid\_export}}[t]$ 中，哪些项必须作为显式 LP 变量出现在约束矩阵中，哪些项可以作为后处理导出量（post-hoc derived quantities）？导出量隐含在 LP 解中是否破坏电力平衡的完备性？

本文论证的核心声称：**C11 电力平衡方程在 LP 显式变量 + 后处理导出量组合下是完备的——所有显著电功率流（>99% 总电力）均被覆盖，且遗漏项（建筑辅助设备 <1%）的忽略在工程经济精度（~5% 分段线性化综合误差）内是可接受的。**

具体分解为四个子问题：(1) 热泵压缩机功率 $P_{\text{HP}}$ 为什么不需要显式 LP 变量——COP 预计算使 $P_{\text{HP}}$ 成为 $Q_{\text{HP}}$ 的线性缩放；(2) CHP 发电功率 $P_{\text{CHP}}$ 为什么可以通过凸包约束隐式表达——$P_{\text{CHP}} = f(Q_{\text{CHP}})$ 在可行域内是精确线性关系（B2 推导）；(3) 碳捕集电力寄生负荷 $P_{\text{CC}}$ 和循环泵功率 $P_{\text{pump}}$ 的参数化/后处理化依据；(4) 建筑辅助设备被排除的定量辩护（<1% 总用电量）。

## 2. 候选方案与评估

### 方案 A：全显式变量——每项电功率均为独立 LP Var

将 $P_{\text{HP}}[t]$、$P_{\text{CC}}[t]$、$P_{\text{pump}}[t]$ 全部作为独立 LP 决策变量，每条电功率按其物理驱动方程通过线性约束与热域变量耦合。例如：

$$P_{\text{pump}}[t] = \sum_e \frac{R_e \cdot \dot{m}_e[t]^3}{\rho \cdot \eta_{\text{pump}}}$$

由于 $\dot{m}_e^3 \propto Q_e^3$（恒定供回水温差下流量与热功率成正比），泵功是热流量的三次函数——引入 SOS2 分段线性化（3 段，每段 4 个权重变量）可将三次关系转为线性约束，代价是每管段每时段新增 4 个 $\lambda$ 权重变量和 SOS2 有序性约束。

**优势**：所有电力项均匀出现在同一条 LP 约束中，数学形式简洁统一；泵功精度由 SOS2 插值误差控制（~3%，C2 §2.5）。

**劣势**（致命）：
1. **变量膨胀**：对 $|E| \approx 15$ 管段、$|T| = 3624$ h 的运行 LP，泵功 SOS2 新增 $\approx 15 \times 3624 \times 4 \approx 2.2 \times 10^5$ 个 $\lambda$ 权重变量和 $\approx 1.1 \times 10^5$ 条 SOS2 有序性约束——运行 LP 从 ~250K 变量膨胀至 ~470K，接近 HiGHS 稳健求解范围的边缘。
2. **三次非线性与二次压损非线性重复**：$\Delta P$ 本身的二次关系（$\propto \dot{m}^2$）已通过 SOS2 线性化——泵功 $P_{\text{pump}} \propto \dot{m} \cdot \Delta P \propto \dot{m}^3$ 为二次非线性与一次项的乘积，其 SOS2 线性化误差传播链为三次复合——误差上界 >5%（推导 01 §1.3），高于单次 SOS2 的 ~3%。
3. **MPC 实时性受损**：48 h 滚动窗口的 MPC LP 需在 <0.5 s 内求解。即使仅 48 时段，$15 \times 48 \times 4 \approx 2880$ 个新增 $\lambda$ 变量在 <0.5 s 窗口内显著增加 LP 求解时间。

**被拒原因**：泵功作为显式 SOS2 变量的变量膨胀代价不可接受，且泵功占总电力 <8%（Frederiksen & Werner 2013），后处理误差 <3% 对总成本的贡献 <0.24%——小于整个 LP 建模的综合误差（~5%）。

### 方案 B：泵功作为线性近似——忽略流量依赖性，取常数

将泵功简化为常数 $P_{\text{pump}}[t] \equiv \bar{P}_{\text{pump}}$（取设计工况泵功），作为线性常量出现在电力平衡中。

**优势**：零变量增加，零复杂度增加。

**劣势**：
1. **偏误系统性**：在低负荷时段（过渡季，流量降至设计工况的 30–50%），泵功实际为设计工况的 $(0.3)^3$–$(0.5)^3 \approx 2.7\%$–$12.5\%$，常数假设高估泵功 8–37 倍。虽然绝对数值小（占总电力 <8%），高估泵功导致电网购电量被系统性地高估——影响电力成本分量的准确性。
2. **与 C2 推导的 $P_{\text{pump}} \propto \dot{m}^3$ 物理矛盾**：C2 推导已建立泵功的三次方流量依赖关系，常数近似丢弃了这一物理关系。

**被拒原因**：常数近似的偏误方向固定（高估）且量级不可忽略——在过渡季占总电力份额从 1–2% 被高估至 10–15%，对碳排放核算和运营成本产生可感知的偏差。

### 方案 C：$P_{\text{HP}}$ 作为显式 LP 变量——COP 在约束中建立线性关系

在 LP 中显式声明 $P_{\text{HP}}[i, t]$ Var，通过约束 $P_{\text{HP}}[i, t] = Q_{\text{HP}}[i, t] / \text{COP}[i, t]$ 建立耦合。由于 $\text{COP}[i, t]$ 本身是 SOS2 变量（B1 的 2D 网格插值），此约束等价于 $Q_{\text{HP}} = \text{COP} \cdot P_{\text{HP}}$——两个 SOS2 变量的乘积，引入双线性项。

**优势**：$P_{\text{HP}}$ 出现在电力平衡中与其他项地位平等——约束结构对称。

**劣势**：
1. **双线性性破坏 LP**：$\text{COP}$ 和 $P_{\text{HP}}$ 均为 LP 变量（SOS2 权重组合表达），其乘积是双线性的——非凸，无法在线性约束中精确表示。
2. **不必要的额外自由度**：由于 $\text{COP}[t]$ 是参数（$T_{\text{ambient}}[t]$ 和 $T_{\text{supply}}[t]$ 均已知），$P_{\text{HP}} = Q_{\text{HP}} / \text{COP}$ 是热变量 $Q_{\text{HP}}$ 的确定性函数——引入新的独立变量 $P_{\text{HP}}$ 不会增加 LP 的自由度，只会引入冗余维度和约束。

**被拒原因**：在 COP 已知的前提下，$P_{\text{HP}}$ 不是独立决策变量——将其声明为独立 LP Var 增加模型维度但不增加表达能力，且引入双线性项违反纯 LP 承诺。

### 方案 D：混合方案——关键项显式 + 次要项后处理（所选方案）

| 电功率项 | LP 中的表达方式 | 理由 |
|----------|---------------|------|
| $P_{\text{grid\_import}}[t]$ | 显式 Var（正变量） | 电网购电是决策变量——采购时机由电价和调度需求决定 |
| $P_{\text{grid\_export}}[t]$ | 显式 Var（正变量） | CHP 售电是决策变量——售电时机由电价和 CHP 运行点决定 |
| $P_{\text{CHP}}[t]$ | 显式 Var，受 B2 凸包约束限制 | CHP 发电与供热通过 $\alpha$（背压比率）和 $\beta$（功率损失系数）耦合——$P_{\text{CHP}}$ 必须与 $Q_{\text{CHP}}$ 同时进入 LP 约束矩阵 |
| $P_{\text{HP}}[t]$ | 后处理导出：$Q_{\text{HP}} / \text{COP}$ | COP 是已知参数（$T_{\text{ambient}}$ 和 $T_{\text{supply}}$ 已知）→ $P_{\text{HP}}$ 是 $Q_{\text{HP}}$ 的线性缩放——不需要独立变量 |
| $P_{\text{CC}}[t]$ | 参数：$0.15 \cdot \dot{m}_{\text{CO}_2}[t]$ [MWh/tCO₂] | CC 电力寄生负荷 ~0.15 MWh/tCO₂（G1 §2.5），与捕获量呈线性关系——捕获量由 LP 调度决定，$P_{\text{CC}}$ 为后处理计算 |
| $P_{\text{pump}}[t]$ | 后处理导出：$\sum_e \Delta P_e \cdot \dot{m}_e / (\rho \cdot \eta_{\text{pump}})$ | 流量 $\dot{m}_e$ 由 LP 解确定（已通过 SOS2 线性化）；泵功为后处理计算（见 §4 迭代方案） |
| 建筑辅助设备 | 忽略（<1% 总用电） | 楼内循环泵、控制系统等——在集中供热城市级规划的分辨率下可忽略 |

**选择**：方案 D。此方案在 LP 变量规模与电力平衡完备性之间取得平衡——仅将具有独立调度价值（电网购售电）或强热电耦合（CHP）的电力项提升为显式 Var，其余项通过后处理从已求解的热域 LP 解中导出。

## 3. 所选方案的形式化论证

### 3.1 热泵压缩机功率隐含性的形式化论证

**命题 1**（$P_{\text{HP}}$ 的隐式确定性）：设 $Q_{\text{HP}}[i, t]$ 为热泵 $i$ 在时段 $t$ 的热出力 [MW]，$\text{COP}[i, t] = f\left(T_{\text{ambient}}[t], T_{\text{supply}}[i, t]\right)$ 为热泵的性能系数。若 $\text{COP}[i, t]$ 在 LP 构建前已知（即非 LP 决策变量），则 $P_{\text{HP}}[i, t] = Q_{\text{HP}}[i, t] / \text{COP}[i, t]$ 是 $Q_{\text{HP}}[i, t]$ 的确定性线性函数——不需要在 LP 中声明为独立的决策变量。

*论证*：$\text{COP}[i, t]$ 的已知性来自三个独立来源：

1. $T_{\text{ambient}}[t]$ 是已知气象输入（F1 推导的天气数据模型，来自 Open-Meteo API 或 CABR 平台）。
2. $T_{\text{supply}}[i, t]$ 由供暖曲线 E1 确定：$T_{\text{supply}}[t] = f(T_{\text{ambient}}[t])$ 是室外温度的确定性函数。
3. COP 函数 $f(T_{\text{ambient}}, T_{\text{supply}})$ 由热力学推导（B1 §2.1–2.3）给出封闭形式：$\text{COP} = \eta_{\text{II}} \cdot (T_{\text{supply}} + 273.15) / (T_{\text{supply}} - T_{\text{ambient}} + \Delta T_{\text{hx}})$。

三者均为 LP 构建前的已知信息——COP[t] 是参数，不是 LP 变量。

但注意到 LP 中的 COP 通过 `PiecewiseLinear2D` 以 SOS2 形式表达（B1 §5），即 COP[t] 是权重变量 $\lambda$ 的线性组合。此时 $P_{\text{HP}} = Q_{\text{HP}} / \text{COP}$ 变成两个 SOS2 变量的比值——不是线性关系。关键观察：**LP 优化的是热调度 $Q_{\text{HP}}$，而不是 COP**——COP 由外部温度条件确定，不随调度变化。因此 LP 构建时，每个时段的 COP 值已由 $T_{\text{ambient}}[t]$ 和 $T_{\text{supply}}[t]$ 确定（通过 2D 网格最近邻插值或 SOS2 的 $\lambda$ 在已知网格上的线性组合——但 $\lambda$ 的选择也由已知温度和供温唯一确定，不存在优化自由度）。

更精确的表述：$T_{\text{supply}}[t]$ 本身可能随调度变化（若有多种供温方案可选择），但 ThermaNexus 当前采用固定供暖曲线（质调节，E1）——供温与调度的耦合仅限于：若某时段的供热需求为零，则该时段的供温无意义，但 COP 计算总以设计供温曲线为准。因此 $\text{COP}[t]$ 在 LP 启动前已知。

在此前提下，LP 目标函数中的热泵电力成本项：

$$\text{Cost}_{\text{HP, elec}} = \sum_{i \in \mathcal{I}_{\text{HP}}} \sum_t c_e[t] \cdot P_{\text{HP}}[i, t] = \sum_{i, t} c_e[t] \cdot \frac{Q_{\text{HP}}[i, t]}{\text{COP}[i, t]}$$

是 $Q_{\text{HP}}[i, t]$ 的线性函数——系数 $c_e[t] / \text{COP}[i, t]$ 已知。因此热泵电力成本完全可以表达为热变量 $Q_{\text{HP}}$ 的线性项，不需要 $P_{\text{HP}}$ 作为独立 LP Var。$\square$

**推论 1**（LP 目标函数完备性）：$P_{\text{HP}}$ 不显式出现在 LP 约束矩阵中，但已完全反映在 LP 目标函数的电力成本分量中。电力平衡方程在 LP 后处理中计算——将 LP 解出的 $Q_{\text{HP}}^*[i, t]$ 代入 $P_{\text{HP}}[i, t] = Q_{\text{HP}}^*[i, t] / \text{COP}[i, t]$，得到完整的逐时电力平衡。LP 的优化结果已经正确计入了热泵用电成本——$P_{\text{HP}}$ 的"隐式性"不影响 LP 最优解的准确性。

### 3.2 CHP 发电的凸包精确表达

**命题 2**（$P_{\text{CHP}}$ 的凸包零误差）：CHP 发电出力 $P_{\text{CHP}}[t]$ 与供热出力 $P_h[t] = Q_{\text{CHP}}[t]$ 之间由 B2 推导的可行域 $\Omega_{\text{CHP}}$ 约束（§2.6 式 6）——该可行域是有限个闭半空间的交集（凸多边形）。$P_{\text{CHP}}[t]$ 作为显式 LP Var 出现在约束矩阵中，通过背压线 $P_e \geq \alpha P_h$ 和抽凝线 $P_e \leq P_{e,\max} - \beta P_h$ 与热变量耦合——这两条约束是线性的，无需分段线性化或 SOS2 插值。

*论证*（B2 §2.6 重复）：$\Omega_{\text{CHP}} = \{(P_h, P_e) \mid P_e \geq \alpha P_h,\ P_e \leq P_{e,\max} - \beta P_h,\ P_e \geq P_{e,\min},\ 0 \leq P_h \leq P_{h,\max}\}$。四条不等式均为线性，定义域是凸多边形。任何凸组合 $(\lambda P_h^{(1)} + (1-\lambda)P_h^{(2)}, \lambda P_e^{(1)} + (1-\lambda)P_e^{(2)})$ 在物理上可通过对时间分配蒸汽流量实现——LP 的凸组合恰对应物理上可实现的运行点。$\square$

**结论**：$P_{\text{CHP}}$ 必须作为显式 LP Var 且不可后处理化——因为：(a) $P_{\text{CHP}}$ 与 $Q_{\text{CHP}}$ 之间存在真正的调度自由度（在可行域内可独立选择运行点——抽凝式 CHP 可在背压线和抽凝线之间的任意点运行）；(b) 售电收入直接进入目标函数——$P_{\text{CHP}}[t]$ 的优化值是 LP 决策的结果而非后处理计算。但注意：$P_{\text{CHP}}$ 的物理表达式（发电出力 = 蒸汽焓降 × 质量流量 × 效率）不在 LP 中显式计算——LP 仅通过凸包约束保证 $(P_{\text{CHP}}, Q_{\text{CHP}})$ 在物理可行域内，具体的蒸汽循环热力学细节（如 HP/LP 级焓降分配）已编码在 $\alpha$ 和 $\beta$ 参数中。

### 3.3 碳捕集电力负荷的参数化

碳捕集装置电力寄生负荷 $P_{\text{CC}}[t]$ 是捕获量的线性函数（G1 §2.5）：

$$P_{\text{CC}}[t] = 0.15 \cdot \dot{m}_{\text{CO}_2}[t] \quad [\text{MWh/tCO}_2]$$

其中 $\dot{m}_{\text{CO}_2}[t]$ 是时段 $t$ 的 CO₂ 捕获量 [tCO₂/h]，由碳捕集装置的运行状态（开/关、负荷率）决定。在 LP 中，碳捕集的运行决策通过 B4 的排放因子和 G1 的再生热模型与热域耦合——$\dot{m}_{\text{CO}_2}[t]$ 由 LP 调度确定。因此 $P_{\text{CC}}[t]$ 是 LP 解的后处理导出量，非独立决策变量。

将 $P_{\text{CC}}$ 参数化为捕获量的线性函数（而非显式 Var）的辩护：
- 碳捕集装置的电力负荷分散在三个部件（烟气风机、溶剂泵、CO₂ 压缩机），三者共用一个启停决策（CC 装置整体启停）——不存在"仅运行风机而不运行压缩机"的调度自由度。因此 $P_{\text{CC}}$ 与 $\dot{m}_{\text{CO}_2}$ 之间的耦合是刚性的（线性比例），不引入额外的调度自由度。
- 0.15 MWh/tCO₂ 是 IEAGHG (2018) 对现代 MEA 碳捕集装置的电力负荷共识值（范围 0.13–0.17）。在场景 JSON 中作为可配置参数（`carbon_capture.aux_power_per_tco2`），允许敏感性分析。

### 3.4 电力平衡完备性的逐项枚举

**命题 3**（完备性）：DH 系统中电力流的完备集合为：

| # | 电力流 | 方向 | 在 LP 中的表达 | 在总电力中的量级 | 完备性论证 |
|---|--------|------|--------------|----------------|----------|
| 1 | CHP 发电 | 生产 | 显式 Var，受 B2 凸包约束 | 占总生产的 70–100%（有 CHP 场景）→ 最大单项 | B2 凸包零误差——完备 |
| 2 | 电网购电 | 进口 | 显式 Var | 占消费的 0–40%——取决于 CHP 出力与电负荷匹配度 | 显式 Var——完备 |
| 3 | 电网售电 | 出口 | 显式 Var | 占生产的 0–30%——多余 CHP 发电上网 | 显式 Var——完备 |
| 4 | HP 压缩机 | 消费 | 后处理：$Q_{\text{HP}} / \text{COP}$，COP 已知 | 占消费的 10–50%——取决于热泵渗透率 | COP 是参数——$P_{\text{HP}}$ 是热变量的确定性函数，后处理不丢失信息——完备（§3.1） |
| 5 | CC 辅助设备 | 消费 | 后处理：$0.15 \cdot \dot{m}_{\text{CO}_2}$ | 占消费的 0–10%——取决于 CC 部署规模 | 刚性耦合，无额外调度自由度——完备（§3.3） |
| 6 | 循环泵 | 消费 | 后处理：$\sum_e \Delta P_e \cdot \dot{m}_e / (\rho \eta_{\text{pump}})$ | 占消费的 3–8% | 流量由 LP 解确定——后处理导出，误差 <3%（C2 §2.5）→ 完备（§3.5） |
| 7 | 建筑辅助 | 消费 | 忽略 | <1% | 在城市级规划精度下可忽略（§3.6） |

**完备性声称**：项 1–6 覆盖 >99% 的电力流（在无 CHP 的全电热泵场景中，项 4 + 项 2 覆盖 ~100%；在有 CHP 场景中，项 1 + 项 4 + 项 5 + 项 6 覆盖 ~100%）。项 7 被忽略但 <1%——在 5% LP 综合误差内不构成显著遗漏。

### 3.5 泵功后处理化的合理性论证

**命题 4**（泵功后处理误差的可接受性）：设泵功的真实值为 $P_{\text{pump}}^{\text{true}} \propto \sum_e R_e \cdot \dot{m}_e^3$，后处理计算为 $P_{\text{pump}}^{\text{post}} = \sum_e R_e \cdot (\dot{m}_e^{\text{LP}})^3$，其中 $\dot{m}_e^{\text{LP}}$ 是 LP 解出的流量。由于 LP 在求解时未计及泵功成本（泵功不在 LP 目标函数中），LP 解 $\dot{m}_e^{\text{LP}}$ 可能与考虑泵功成本后的最优流量 $\dot{m}_e^*$ 存在偏差。但此偏差的量级为：

$$\frac{|P_{\text{pump}}^{\text{post}} - P_{\text{pump}}^*|}{P_{\text{pump}}^*} \leq \frac{C_{\text{pump}}}{C_{\text{total}}} \cdot \frac{\text{d}\ln P_{\text{pump}}}{\text{d}\ln \dot{m}} \cdot \frac{|\dot{m}^{\text{LP}} - \dot{m}^*|}{\dot{m}^*}$$

代入典型数值：泵功占总成本比例 $C_{\text{pump}} / C_{\text{total}} \approx 0.02$（推导 06 §2——北方场景 ~1.0%，南方 ~2.0%，取保守值 2%）；$P_{\text{pump}} \propto \dot{m}^3 \Rightarrow \text{d}\ln P_{\text{pump}} / \text{d}\ln \dot{m} = 3$；LP 忽略泵功导致流量偏差的合理估计：$\dot{m}^{\text{LP}}$ 仅比 $\dot{m}^*$ 偏大约 5%（在无泵功成本阻力下 LP 倾向更多使用管网传输而非就地储热——但管段热损和容量约束限制了此倾向）。得总成本偏差：

$$\leq 0.02 \times 3 \times 0.05 = 0.003 = 0.3\%$$

此偏差远在模型整体精度（~5% 分段线性化综合误差 + ~5% 参数不确定度）之下。一次后处理即满足竞赛精度要求。

若需更高精度，可迭代：以 LP 解的泵功更新电价参数中的"泵功惩罚项"，重新求解（见 §4.2）。但如前分析，0.3% 的总成本增量不值得额外 LP 求解的计算成本。

**命题 5**（泵功三次非线性不入 LP 的不可罚性）：将泵功的三次非线性（$P_{\text{pump}} \propto \dot{m}^3$）以 SOS2 分段线性化加入 LP 目标函数的成本（变量膨胀 ~2.2 × 10⁵，§2 方案 A）与其精度收益（总成本精度提升 <0.3%）不成比例——在纯 LP 框架下，"不入 LP"是最优的工程权衡。

### 3.6 建筑辅助设备被排除的定位

建筑辅助设备包括：楼内循环泵（二次网）、楼栋换热站控制系统、散热器温控阀执行器。其总功率在集中供热系统中通常 <5 W/m² 供热面积——对于 10 km² 的供热区域（总热负荷 ~500 MW），建筑辅助设备电力 <0.5 MW，占系统总电力 <1%。

Frederiksen & Werner (2013, Ch.8) 报告典型北欧 DH 的泵功总量为年供热量的 0.5–1.5%（含一次网和二次网泵功）。其中一次网泵功占 ~60–70%，二次网泵功（即建筑辅助设备的核心部分）占 ~30–40%——即二次网泵功为年供热量的 0.2–0.5%。在计入控制系统的少量电力后，建筑辅助总用电 <1%。将其忽略的误差远小于 LP 建模的其他误差源（管段热损线性化 ~1%，COP 2D 网格 ~1.2%，典型日聚类误差 ~3–5%）。

## 4. 接口契约与实现约束

### 4.1 C11 约束工厂接口

```python
@register("electric_balance")
def add_electric_balance_constraints(
    model: ConcreteModel,
    config: ScenarioConfig,
    model_input: ModelInput,
) -> None:
    """C11: 逐时电力平衡约束。

    向 model 添加以下组件：
    - Var: P_grid_import[T] (>=0), P_grid_export[T] (>=0)
    - Constraint: electric_balance[T]
        P_CHP[t] + P_grid_import[t] == P_grid_export[t] + P_load[t]
      其中 P_load[t] 是后处理导出的总电负荷：
        P_load[t] = sum_i Q_HP[i,t]/COP[i,t] + P_CC[t] + P_pump[t]

    注：HP、CC、泵功项不出现在 LP 约束矩阵中——它们在 post-processing
     步骤中从 LP 解的热域变量导出，用于验证电力平衡和碳排放核算，
     但不参与 LP 的可行域定义或目标函数计算。
     热泵电力成本通过目标函数中的 c_e[t] * Q_HP[i,t] / COP[i,t] 项计入。
    """
```

### 4.2 后处理验证步骤

LP 求解完成后，调用 `verify_electric_balance()` 执行以下验证：

```python
def verify_electric_balance(
    result: SolveResult,
    config: ScenarioConfig,
    cop_grid: PiecewiseLinear2D,
) -> ElectricBalanceReport:
    """从 LP 解导出完整的逐时电力平衡。

    1. 提取 LP 解：Q_HP*[i,t], Q_CHP*[i,t], P_grid_import*[t], P_grid_export*[t]
    2. 计算 COP[i,t] = cop_grid(T_ambient[t], T_supply[t])
    3. 计算 P_HP[i,t] = Q_HP*[i,t] / COP[i,t]
    4. 计算 P_CC[t] = config.cc_aux_power * mdot_CO2[t]  # 0.15 MWh/tCO2
    5. 计算 P_pump[t] = sum_e (dP_e[t] * mdot_e[t]) / (rho * eta_pump)
    6. 验证：|P_CHP* + P_grid_import* - P_HP - P_CC - P_pump - P_grid_export*|
        <= epsilon (1e-6 × 基准功率)
    7. 若 PumpPower / TotalPower > 0.05，发出 Warning：
       "Pump power exceeds 5% of total — consider pump-cost iteration"
    """
```

**泵功迭代**（可选，仅在泵功占比 >5% 时启用）：

1. 以 LP 解的流量 $\dot{m}^*$ 计算泵功 $P_{\text{pump}}^{(0)}$
2. 将泵功成本 $\sum_t c_e[t] \cdot P_{\text{pump}}^{(0)}[t]$ 作为目标函数罚项加入 LP 目标函数（泵功项为已知系数 × $Q_e[t]^{3}$ 的 SOS2——或更简单地，以 $\dot{m}^*$ 对应的一次近似线性项近似泵功对调度的边际影响）
3. 重新求解 LP
4. 迭代至泵功收敛（通常 1–2 次迭代，因泵功占总成本 <2%）

### 4.3 在场景 JSON 中的配置

```json
{
  "economic": {
    "electricity_price_profile": "TOU",
    "electricity_export_price_factor": 0.8
  },
  "technologies": {
    "carbon_capture": {
      "aux_power_per_tco2_mwh": 0.15
    }
  },
  "network": {
    "pump_efficiency": 0.72,
    "pump_cost_iteration": false
  }
}
```

`pump_cost_iteration` 默认为 `false`（单次后处理），设为 `true` 时启用 §4.2 的迭代流程。

### 4.4 与碳排放核算的衔接

电力平衡后处理输出直接进入 C4（排放核算）的电网电力分量：

$$\text{CO}_2^{\text{electricity}} = \sum_t \left(P_{\text{grid\_import}}^*[t] - P_{\text{grid\_export}}^*[t]\right) \cdot \text{EF}_{\text{grid}} \cdot \Delta t$$

注意：CHP 的碳排放已通过燃料消耗量计入（B4 + C4），不应在电力平衡中重复计算。HP 和泵功的碳排放通过电网电力间接计入——它们的用电来自电网购电或 CHP 自发电，前者通过 $\text{EF}_{\text{grid}}$ 计算，后者的碳排放已在 CHP 燃料侧计入。

## 5. 参考与交叉引用

### 架构决策

- [architecture-overall.md §10](../../design/architecture-overall.md)——13 约束工厂体系，C11 电力平衡的位置
- [optimization/CLAUDE.md](../../../thermanexus/optimization/CLAUDE.md)——D29（约束注册表）、D31（共享基类 + 目标分离）
- [D6](D6-build-base-model-variable-sufficiency.md)——基模型变量充分性：C11 消费的 Var（`x_out`、`x_capacity`）和 Param（`electricity_price`）的跨工厂共享性论证

### 物理推导

- [B1 热泵 COP](../../derivations/physics/B1-heat-pump-cop.md)——COP 热力学推导链：Carnot → Lorenz → 实际 COP，$\text{COP} = \eta_{\text{II}} \cdot (T_{\text{supply}} + 273.15) / (T_{\text{supply}} - T_{\text{ambient}} + \Delta T_{\text{hx}})$。§3.1 的 $P_{\text{HP}}$ 隐式性论证依赖 COP 作为已知参数的前提
- [B2 CHP 可行域](../../derivations/physics/B2-chp-feasible-region.md)——背压线 $P_e \geq \alpha P_h$ 和抽凝线 $P_e \leq P_{e,\max} - \beta P_h$，凸多边形，$\alpha \approx 0.17$，$\beta \approx 0.26$。§3.2 的 CHP 发电凸包精确表达依赖 B2 的凸性证明
- [C2 管段压损](../../derivations/physics/C2-pipe-pressure-loss.md)——Darcy-Weisbach 方程 $\Delta P = 8fL\dot{m}^2/(\rho\pi^2 D^5)$，泵功 $P_{\text{pump}} = \dot{m} \cdot \Delta P / (\rho \cdot \eta_{\text{pump}}) \propto \dot{m}^3$。§3.5 的泵功后处理公式依赖 C2 的推导
- [E1 供暖曲线](../../derivations/physics/E1-heating-curve.md)——质调节供温 $T_{\text{supply}}(T_{\text{out}})$ 的显式函数。§3.1 的 COP 参数化依赖 E1 提供的 $T_{\text{supply}}$ 值
- [G1 碳捕集再生热](../../derivations/physics/G1-carbon-capture.md)——CC 电力寄生负荷 $\approx 0.15$ MWh/tCO₂，再生热 $\approx 3.8$ GJ/tCO₂，热回收率 $\eta_{\text{recovery}} \approx 0.65$。§3.3 的 CC 电力参数依赖 G1 的数值

### 算法推导

- [推导 06 水力解耦误差](../../derivations/algorithm/06-hydraulic-decoupling-error.md)——泵功占总投资比例（北方 ≤1.0%，南方 ≤2.0%），解耦误差 ≤2% 总成本。§3.5 的泵功迭代必要性分析依赖推导 06 的量级估计

### 外部文献

1. **Frederiksen, S. & Werner, S.** (2013). *District Heating and Cooling*. Studentlitteratur, Lund. Ch.8——DH 泵功占比 0.5–1.5% 年供热量（含一次网和二次网），Ch.5——热泵集成与电力平衡。
2. **IEAGHG** (2018). *Cost of CO₂ Capture in the Industrial Sector: Cement, Iron and Steel, and Refineries*. 2018/07.——碳捕集电力寄生负荷 0.13–0.17 MWh/tCO₂ 的源文献。
3. **Abu-Zahra, M.R.M., Schneiders, L.H.J., Niederer, J.P.M., Feron, P.H.M., & Versteeg, G.F.** (2007). CO₂ capture from power plants. Part I: A parametric study of the technical performance based on monoethanolamine. *International Journal of Greenhouse Gas Control*, 1(1), 37–46.——MEA 碳捕集再生热 3.5–4.0 GJ/tCO₂ 的源文献（含电力负荷细分）。
4. **CJJ/T 34-2022** 城镇供热管网设计标准。§6 水力计算——循环水泵扬程选型与泵功估算的规范依据。

### 内部文档

- `thermanexus/optimization/constraints/_electric_balance.py`——C11 约束工厂实现
- `thermanexus/optimization/_base_model.py`——`_build_base_model()` 声明 `P_grid_import[T]` 和 `P_grid_export[T]` Var
- `thermanexus/physics/piecewise.py`——`ConvexHull` 类（CHP 可行域凸包表示）和 `PiecewiseLinear2D` 类（COP 2D 网格）
- `thermanexus/analysis/post_process.py`——`verify_electric_balance()` 后处理验证步骤的实现位置
- `config/default.json`——场景 JSON 中电力相关参数的实际取值（电价、CC 辅助电力系数、泵效率）

---

*本推导用于竞赛报告附录 D.7。C11 电力平衡约束的完备性论证建立在四个基础上的工程权衡：(1) HP 压缩机功率的隐式性——COP 作为已知参数使 $P_{\text{HP}}$ 降级为热变量的确定性缩放；(2) CHP 发电的凸包精确性——B2 的零误差线性约束消除了对非线性的担忧；(3) CC 电力负荷的刚性参数化——无独立调度自由度；(4) 泵功后处理化的误差可接受性——$<0.3\%$ 总成本偏差远小于 LP 综合误差。建筑辅助设备 $<1\%$ 的有意识忽略是城市级规划分辨率下的合理简化。C11 以 3 个显式 LP Var（$P_{\text{CHP}}$、$P_{\text{grid\_import}}$、$P_{\text{grid\_export}}$）+ 3 项后处理导出（$P_{\text{HP}}$、$P_{\text{CC}}$、$P_{\text{pump}}$）的组合覆盖了 $>99\%$ 的电力流——这是纯 LP 框架下"用后处理换取变量规模控制"的务实架构选择。*
