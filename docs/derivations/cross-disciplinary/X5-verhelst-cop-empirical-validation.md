# X5 — Verhelst COP 简化代价：分段线性 COP 对优化成本影响的实证验证

> 原始出处：Verhelst et al. (2012) "Study of the optimal control problem formulation for modulating air-to-water heat pumps connected to a residential floor heating system," *Energy and Buildings*, 45, 43–53. DOI: [10.1016/j.enbuild.2011.10.015](https://doi.org/10.1016/j.enbuild.2011.10.015).
>
> 在 ThermaNexus 中的用途：为 algorithm/01 的 COP 分段线性化理论误差上界提供独立实证验证——量化 COP 误差 → 调度偏差 → 成本偏差传播链上的衰减因子。

---

## 1 方法论背景

### 1.1 核心问题

algorithm/01 已给出 COP 分段线性化的理论误差上界：3×3 SOS2 网格最坏点 COP 误差 ~7%，频率加权 ~1.2%。但此误差为 COP 函数值的插值误差——**未量化此 COP 误差经调度优化传播后对最终总成本的影响**。COP 误差与成本误差之间的关系非比例：优化器可能将 COP 误差"调度出去"（如将热泵出力转移到 COP 模型更精确的时段），且成本函数在最优值附近的平坦性可进一步衰减残余偏差。

### 1.2 Verhelst 的实验框架

Verhelst et al. (2012) 为变频空气-水热泵 MPC 定义了四级 COP 模型简化（OCP A → OCP D），在相同建筑模型和气象边界条件下比较各简化的控制性能代价：

| OCP | COP 模型 | 控制变量 | 非线性性 | 额外成本 vs OCP A |
|-----|---------|---------|---------|:--:|
| OCP A | COP = f(T_amb, T_supply, compressor_freq) — 二次拟合 | 压缩机频率 f | 强非线性（含双线性项） | —（基准） |
| OCP B | COP = f(T_amb, T_supply) — 二次拟合，满负荷 | 热功率 Q̇_hp | 非线性（Q̇/COP 含除法） | **~1%** |
| OCP C | COP = f(T_amb) — 忽略 T_supply 影响，常 T_supply 评估 | 热功率 Q̇_hp | 凸（COP 预计算） | 7–14%（→ <2% 加峰值惩罚） |
| OCP D | COP = const — 全年恒定值 | 热功率 Q̇_hp | 凸（线性目标） | 7–16%（→ <2% 加峰值惩罚） |

**关键观察**：OCP B（仅含温度依赖性，忽略 part-load 效应）与 OCP A（全非线性）的成本差异仅 ~1%。这意味着 COP = f(T_amb, T_supply) 捕获了主导非线性——part-load COP 变化的影响在规划/MPC 时间尺度上可忽略。

### 1.3 与 ThermaNexus 的对应

ThermaNexus 的 `PiecewiseLinear2D` 以 3×3 或 5×5 均匀网格建模 COP = f(T_amb, T_supply)，不建模 COP = f(part-load)。此设计对应 Verhelst 的 OCP B 级别——温度依赖性完全覆盖，部分负荷效应忽略。Verhelst 的 OCP B vs OCP A 仅 1% 差异直接验证了此建模范围的充分性。

---

## 2 公式翻译——从 Verhelst 实验到 ThermaNexus 变量

### 2.1 COP 模型的映射

**Verhelst OCP B**（εq. 8–9）：COP 为 T_amb 和 T_supply 的二次拟合，基于制造商满负荷目录数据。

$$\text{COP}(T_a, T_s) = c_0 + c_1 T_a + c_2 T_s + c_3 T_a^2 + c_4 T_s^2 + c_5 T_a T_s$$

系数来自 Daikin Altherma ERYQ007 目录数据（表 2），拟合与数据偏差最大 3%。

**ThermaNexus** 的 COP 曲面（基于 Staffell 2012 回归系数）：

$$\text{COP}(T_a, T_s) = \eta \cdot \frac{T_s + 273.15}{T_s - T_a} \quad \text{（理论卡诺 × η）}$$

在 3×3 SOS2 三角剖分网格上分段线性近似。两个 COP 函数的差异：

| 维度 | Verhelst OCP B | ThermaNexus |
|------|---------------|-------------|
| 函数形式 | 二次多项式（纯经验拟合） | 卡诺效率 × 经验系数（半经验） |
| 参数来源 | 特定型号目录数据（Daikin 7kW） | Staffell 2012 对数百台热泵的二次回归 |
| 温度范围 | T_a ∈ [−15, 10]°C, T_s ∈ [30, 55]°C（地板供暖） | T_a ∈ [−20, 15]°C, T_s ∈ [45, 75]°C（散热器供暖） |
| COP 范围 | 2.0–5.0 | 1.5–6.0 |

两者均为 C² 光滑函数（无不可微点），在各自定义域上二阶导数有界。Verhelst 的经验二次拟合与我们的半经验卡诺公式在函数形式上不同，但核心特征相同：∂COP/∂T_s < 0 且 ∂²COP/∂T_a² > 0（低温区 COP 对温度更敏感），∂²COP/∂T_s² > 0，∂²COP/∂T_a∂T_s < 0。SOS2 插值误差上界仅依赖二阶导数最大值——两种函数形式的误差界量级相同。

### 2.2 成本函数平坦性——误差衰减因子的定量估计

Verhelst 实验中最关键的发现：OCP A 和 OCP B 产生**明显不同的控制轨迹**（压缩机频率 f(t) 和供水温度 T_supply(t) 的时变曲线不同），但**最终能源成本差异仅 ~1%**。这说明成本函数在该最优值附近非常平坦。

对 ThermaNexus 的量化含义：algorithm/01 §2.2 使用 primal 灵敏度 ‖c − ĉ‖_∞ · ‖x*‖_1 上界目标函数误差——此界隐含假设 "目标函数沿最优解方向的梯度为 O(1)"。成本函数平坦性意味着实际梯度远小于 O(1)，因此实际成本偏差远小于理论灵敏度界。

保守估计衰减因子 `α_flat`：

定义 `R = (cost impact of COP error) / (magnitude of COP error)`。从 Verhelst 的数据：
- OCP D（恒 COP）：COP 误差 ≈ 恒定值 vs 实际 COP 的 RMS 偏差（~20–30%，取决于工况分布），成本增加 7–16% → R_D ≈ 0.3–0.5
- OCP B（忽略 part-load）：COP 误差 ≈ 部分负荷 vs 满负荷 COP 的差异（~5–10%），成本增加 ~1% → R_B ≈ 0.1–0.2
- 即 **成本影响约为 COP 误差的 10–50%**，具体取决于误差类型（系统性偏差如恒 COP 的 R 更高，随机性局部偏差如 part-load 的 R 更低）

ThermaNexus 的 COP 误差属局部插值误差（非系统性偏倚——SOS2 插值在断点处精确，段中点误差最大，正负交替），对应 R 的上限约为 0.2。叠加 algorithm/01 的频率加权 COP 误差 ~1.2%：

$$\text{COP 误差 → 成本误差} \approx 1.2\% \times 0.2 = 0.24\% \text{ 总成本}$$

此值约为 algorithm/01 §2.4 频率加权总偏差（~0.8% 平方和根）的 30%——即算法 01 的偏差估计中，约 1/3 来自 COP 误差经成本平坦性衰减后的残余，约 2/3 来自其他来源（管损、管造成本、储热等）。

### 2.3 功率峰值惩罚——LP 兼容的实现路径

Verhelst 的关键操作洞察：OCP C 和 OCP D 使用线性成本函数时产生集中式调度（热泵出力集中在 COP 预测最高的 2–3 小时，其余时间停机），导致供水温度从 30°C 飙升至 55°C（图 5c），实际 COP 崩溃——LP 的理论 COP 优势被实际运行中的温度波动吞噬。将成本函数改为平方形式 `min Σ J_e²` 后（εq. 16），优化器自然地将热泵出力分散至全天——供水温度保持平稳，实际 COP 与理论值一致。

**向 ThermaNexus 运行 LP 的翻译**：

我们的运行 LP 目标为线性 `min Σ (fuel_cost[I,T] + elec_cost[I,T])`，在分段线性化 COP 下同样可能激发集中式调度。Verhelst 的平方惩罚有两种 LP 兼容的实现路径：

**路径 A — 目标中增加调度变化惩罚**：在 `build_cost_objective()` 中增加可选项

$$\min \sum_{t} c_t + \lambda \sum_{i,t} |P_{i,t} - P_{i,t-1}|$$

其中 `P_{i,t}` 为源 i 在时段 t 的出力，λ 为惩罚系数。L1 范数需引入辅助变量和两个不等式约束 per source per timestep（标准 LP 线性化）。λ = 0 退化为当前行为。

**路径 B — 对电费项使用分段线性化二次近似**：将 J_e = c_el × P_hp / COP 替换为 J_e = c_el × P_hp / COP × (1 + β·P_hp)——增加热泵电费对出力的边际递增，抑制集中。β 从 COP 的部分负荷敏感性标定。

推荐路径 A——仅需在 `objectives.py` 加 ~20 行，不改变 COP 模型，惩罚系数从场景 JSON 读取（默认 0，保持向后兼容）。与 algorithm/01 无冲突——路径 A 不影响 §2 的误差上界（仅修改目标函数，不修改约束或 COP 近似精度）。

---

## 3 实现要点

### 3.1 `scripts/cop_comparison.py` 的验证设计

此脚本在单 zone × 3 源（热泵 + 燃气锅炉 + 储热）的简化系统上运行三方比较：

| 配置 | COP 模型 | 预期结果 |
|------|---------|---------|
| Baseline | 高分辨率 20 段 1D SOS2 COP（逼近连续 COP） | 基准成本 |
| ThermaNexus 默认 | 3 段 2D SOS2 COP = f(T_amb, T_supply) | 成本偏离 <2%（频率加权） |
| 恒 COP | 全年单一 COP 值（供暖季平均 COP） | 成本偏离 7–16%（复现 Verhelst OCP D） |

输出：(a) 三配置的全年总成本和逐月成本差异；(b) 调度轨迹对比——热泵逐时出力曲线，验证 ThermaNexus 默认不会产生 Verhelst OCP C 式的集中启停行为；(c) COP 误差的频率分布直方图。

### 3.2 功率峰值惩罚的数值标定

若基线配置中出现集中式调度（热泵出力标准差 > 均值的 50%，或相邻时段 ΔP > 额定容量的 30%），触发路径 A 惩罚项。λ 的标定：从 λ = 0 开始二分搜索，找到消除集中式调度（出力标准差 < 均值的 30%）的最小 λ。记录此 λ 值与总成本的对应关系——预期在 λ 的合理范围内总成本变化 <0.5%（成本函数平坦性的交叉验证）。

### 3.3 数值稳定性与边界

- 功率变化惩罚的辅助变量引入后，约束矩阵增加 ~2 × |I| × |T| 行——对运行 LP（250K 变量）可忽略
- λ 不宜过大——过惩罚会压制储热正常的充放循环。上限约束：λ_max < (max fuel_price − min fuel_price) / (2 × max ramp_rate)
- 频率加权 COP 误差的计算需依赖实际气象数据——每个场景的供暖季温度分布不同。脚本应接受 scenario JSON 作为输入，读取供暖季起止日期和气象坐标

---

## 4 验证策略

### 4.1 退化案例测试

**退化案例 1 — 恒 COP**：将 COP 设为常数（供暖季平均 COP），运行操作 LP。预期：
- 若目标为线性且无调度惩罚 → 热泵出力集中，实际电费高于恒 COP 预测值，差额 ~7–16%（复现 Verhelst OCP D vs OCP A）
- 若目标含调度惩罚 → 热泵出力分散，差额 <3%（复现 Verhelst OCP D* vs OCP A）

**退化案例 2 — 零温差场景**：T_amb = 恒定 5°C，T_supply = 恒定 65°C → COP 退化为常数。预期：3 段 SOS2 COP 退化为精确常数（三个断点的 COP 值相同），零插值误差，调度与基线完全一致。此案例验证 SOS2 实现在非平凡温度变化下才引入误差——非退化场景下的误差来自温度依赖性，非来自 SOS2 机制本身。

### 4.2 与 algorithm/01 的交叉验证

algorithm/01 §1.1 给出 COP 3×3 网格的理论插值误差上界（频率加权 ~1.2%）。X5 的验证脚本：
1. 在相同气象数据下计算实际频率加权 COP 误差——应与理论上界在量级上一致（都在 1–2% 范围）
2. 计算实际成本误差——应显著小于 COP 误差（验证 §2.2 的衰减因子 `α_flat ≈ 0.1–0.2`）

若成本误差 > 频率加权 COP 误差（即 `α_flat > 1`），说明成本函数平坦性假设在此场景不成立——需逐个源检查是否存在 COP 误差与边际成本高度相关的特殊工况。Verhelst 的敏感性分析（§4.4）显示此情况仅出现在"隔热不良且散热系统响应快速"的建筑——在集中供热场景中罕见。

### 4.3 三场景差异

| 场景 | COP 非线性强度 | 预期成本衰减 | 备注 |
|------|:--:|:--:|------|
| 北方改造（default） | 强——T_a ∈ [−20, 15], T_s ∈ [45, 75] | 衰减关键——COP 误差 ~1.2% → 成本 ~0.3% | algorithm/01 的最坏案例 |
| 小城市清洁化 | 中强——同北方气候，无 CHP 基荷 | 类似北方 | 热泵占比更高 → COP 误差权重更大 |
| 南方新建 | 弱——T_a ∈ [−5, 15], T_s 固定 75°C，COP 近线性 | 衰减冗余——COP 误差 <0.3% → 成本 <0.05% | 南方场景 COP 误差已低至不构成风险 |

---

## 5 参考

- **Verhelst, Logist, Van Impe & Helsen (2012)**: *Study of the optimal control problem formulation for modulating air-to-water heat pumps connected to a residential floor heating system*, Energy and Buildings, 45, 43–53. DOI: [10.1016/j.enbuild.2011.10.015](https://doi.org/10.1016/j.enbuild.2011.10.015)。归档 INSIGHTS §4.1 摘要。
- **algorithm/01**: COP 分段线性化的理论误差上界推导（`docs/derivations/algorithm/01-piecewise-error-propagation.md`）。X5 为 algorithm/01 提供独立实证验证。
- **Staffell et al. (2012)**: 热泵 COP 二次回归系数——ThermaNexus COP 函数的参数来源。DOI: 10.1039/c2ee22653g。
- **D'Ambrosio et al. (2010)**: 二维 PWL 三角剖分 vs 矩形剖分的形式化比较——`PiecewiseLinear2D` 选择三角剖分的方法论依据。*Operations Research Letters* 38:39–46。
- **Bischi, Taccari, Martelli, Amaldi, Manzolini, Silva, Campanari & Macchi (2014)**: *A detailed MILP optimization model for combined cooling, heat and power system operation planning*, Energy, 74, 12–26. DOI: [10.1016/j.energy.2014.02.042](https://doi.org/10.1016/j.energy.2014.02.042)。归档 INSIGHTS §4.2 摘要。
- **归档 INSIGHTS §4.1**: Verhelst 2012 关键发现的 ThermaNexus 含义摘要。

---

*本推导使用 Verhelst 2012 的实验框架为 algorithm/01 提供独立实证验证——非原创定理，是"已有实验方法论 → ThermaNexus 变量体系"的翻译与验证路径设计。文档建议在 `scripts/cop_comparison.py` 产出首批验证数据后，补充 §3–§4 中的具体数值。*
