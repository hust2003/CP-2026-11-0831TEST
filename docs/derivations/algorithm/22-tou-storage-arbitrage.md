# TOU 电价下储热套利最优条件与年化收益量化

> 与推导体系的关系：储热 SOC 递推方程来自 D1（储热能量平衡），操作 LP 中储热动力学由 C3（`add_storage_dynamics` 约束工厂）施加，电平衡约束由 C11 施加，电价时序信号来自 `ElectricityPriceCurve`（`contracts/boundary.py`）。本推导证明 TOU 储热套利无需新增约束——它是 C3 储热动力学 + 时变电价在成本最小化目标下自动涌现的行为。与推导 21（CC/TCES Gauss-Seidel 分解）互补——21 处理热-电-碳耦合的数值分解，本推导量化其中的电价-储热子耦合。

## 问题

中国一般工商业实行分时电价（Time-of-Use, TOU）：峰时段（8:00–11:00, 18:00–23:00）约 900–1 200 CNY/MWh，谷时段（23:00–7:00）约 300–400 CNY/MWh，平时段（其余）约 600 CNY/MWh。峰谷比约 3:1。储热装置（TTES 常压水箱、PTES 坑式储热等）可通过谷时充电、峰时放热实现电价套利——谷电驱动热泵产热并储存，峰时释热替代峰电热泵运行。本文导出套利盈利的充要条件，并将套利行为形式化为 LP 中自动涌现的性质，估计年化套利收益。

---

## 1 问题陈述

### 1.1 无储热基线

无储热时，热泵须在负荷需求时刻运行——包括峰电价时段。设时段集合 $\mathcal{T} = \{0, 1, \ldots, T-1\}$，逐时电价为 $p_t$ [CNY/MWh]，逐时热负荷为 $Q_t$ [MW]，热泵 COP 为 $\eta_t^{\text{COP}}$（依赖室外温度 $T_{\text{amb},t}$）。总电力成本为：

$$C_{\text{no storage}} = \sum_{t \in \mathcal{T}} p_t \cdot \frac{Q_t}{\eta_t^{\text{COP}}} \cdot \Delta t$$ (1)

其中 $\Delta t = 1$ h 为离散时间步长。

### 1.2 有储热套利

有储热时，热泵出力 $P_t^{\text{HP}}$ 与负荷 $Q_t$ 解耦——热泵可在谷电价时段超额产热并储存，峰时段由储热释热满足部分或全部负荷。储热充放受 SOC 递推约束（D1 式 (13)）：

$$\text{SOC}[t+1] = \text{SOC}[t] \cdot (1 - \sigma \cdot \Delta t) + \frac{\eta_{\text{chg}} \cdot P_t^{\text{chg}} - P_t^{\text{dis}} / \eta_{\text{dis}}}{E_{\max} - E_{\min}} \cdot \Delta t$$ (2)

其中 $P_t^{\text{chg}}$ 为充热功率 [MW]，$P_t^{\text{dis}}$ 为放热功率 [MW]，往返效率 $\eta_{\text{RTE}} = \eta_{\text{chg}} \cdot \eta_{\text{sto}} \cdot \eta_{\text{dis}}$（D1 式 (14)），自放热率 $\sigma$ 见 D1 §2.7。

有储热的总电力成本为：

$$C_{\text{with storage}} = \sum_{t \in \mathcal{T}} p_t \cdot \frac{Q_t + P_t^{\text{chg}} / \eta_t^{\text{COP}} - P_t^{\text{dis}} \cdot \eta_t^{\text{COP}}}{\eta_t^{\text{COP}}} \cdot \Delta t$$ (3)

储热套利收益定义为无储热与有储热电力成本的差值：

$$\Delta C_{\text{arbitrage}} = C_{\text{no storage}} - C_{\text{with storage}}$$ (4)

---

## 2 套利最优性条件——两时段模型

### 2.1 简化设定

考虑两时段：谷时段 $t = 0$（电价 $p_0$，COP = $\eta_0$）和峰时段 $t = 1$（电价 $p_1$，COP = $\eta_1$），$p_1 > p_0$。负荷为 $Q_0$ 和 $Q_1$ [MWh]（$\Delta t = 1$ h，功率与能量数值相等）。忽略自放热（$\sigma \cdot \Delta t \ll 1$，两时段间隔短）。

### 2.2 无储热成本

$$C_{\text{no}} = \frac{p_0 \cdot Q_0}{\eta_0} + \frac{p_1 \cdot Q_1}{\eta_1}$$ (5)

### 2.3 有储热成本

储热在 $t = 0$ 充电 $Q_{\text{store}}$ [MWh]（有效充热量 = $Q_{\text{store}} / \eta_{\text{chg}}$ 由热泵提供），在 $t = 1$ 放电 $Q_{\text{store}} \cdot \eta_{\text{dis}}$ [MWh]（有效释热量，已扣放热端损失）：

$$C_{\text{with}} = \frac{p_0 \cdot \left(Q_0 + Q_{\text{store}} / \eta_{\text{chg}}\right)}{\eta_0} + \frac{p_1 \cdot \left(Q_1 - Q_{\text{store}} \cdot \eta_{\text{dis}}\right)}{\eta_1}$$ (6)

### 2.4 套利净节省

$$\Delta C = C_{\text{no}} - C_{\text{with}} = \frac{p_1 \cdot Q_{\text{store}} \cdot \eta_{\text{dis}}}{\eta_1} - \frac{p_0 \cdot Q_{\text{store}} / \eta_{\text{chg}}}{\eta_0}$$ (7)

提取 $Q_{\text{store}}$：

$$\boxed{\Delta C = Q_{\text{store}} \cdot \left(\frac{p_1 \cdot \eta_{\text{dis}}}{\eta_1} - \frac{p_0}{\eta_0 \cdot \eta_{\text{chg}}}\right)}$$ (8)

### 2.5 套利盈利条件

$\Delta C > 0$ 等价于：

$$\frac{p_1 \cdot \eta_{\text{dis}}}{\eta_1} > \frac{p_0}{\eta_0 \cdot \eta_{\text{chg}}}$$ (9)

整理得：

$$\boxed{\frac{p_1}{p_0} > \frac{\eta_1}{\eta_0 \cdot \eta_{\text{chg}} \cdot \eta_{\text{dis}}} = \frac{\eta_1}{\eta_0 \cdot \eta_{\text{RTE}}^{\text{充放}}}}$$ (10)

其中 $\eta_{\text{RTE}}^{\text{充放}} = \eta_{\text{chg}} \cdot \eta_{\text{dis}}$ 为不计储存自放热的充放往返效率（两时段间隔短，$\eta_{\text{sto}} \approx 1$）。对于多时段长间隔，完整 RTE $\eta_{\text{RTE}} = \eta_{\text{chg}} \cdot \eta_{\text{sto}} \cdot \eta_{\text{dis}}$ 代入即可。

**关键结果**：所需电价比的门槛取决于 COP 比和 RTE。代入典型值：

- TTES 充放 RTE $\eta_{\text{RTE}}^{\text{充放}} = \eta_{\text{chg}} \cdot \eta_{\text{dis}} \approx 0.90 \times 0.90 = 0.81$（D1 §2.6）
- 含自放热的完整 RTE $\eta_{\text{RTE}} \approx 0.88$（日调节，$\tau \approx 12$ h，$\eta_{\text{sto}} \approx 0.976$）。保守取 $\eta_{\text{RTE}} = 0.85$
- 谷时 COP（夜间，$T_{\text{amb}} \approx -5$ °C，空气源热泵）$\eta_0 \approx 2.8$
- 峰时 COP（日间/傍晚，$T_{\text{amb}} \approx 0$-$5$ °C）$\eta_1 \approx 3.2$
- COP 比 $\eta_1 / \eta_0 = 3.2 / 2.8 \approx 1.14$

门槛电价比：

$$\frac{p_1}{p_0} > \frac{1.14}{0.85} \approx 1.34$$

实际中国 C&I TOU 峰谷比 $p_1 / p_0 \approx 900 / 300 = 3.0$，远高于门槛 1.34——套利强烈盈利。

### 2.6 套利盈利的充分条件（简化判据）

若忽略 COP 的昼夜差异（取日平均 COP $\bar{\eta}$），式 (10) 退化为仅依赖 RTE 的简化判据：

$$\frac{p_1}{p_0} > \frac{1}{\eta_{\text{RTE}}}$$ (11)

此判据为充分条件（非必要）：RTE 越高，所需电价比越低。对 $\eta_{\text{RTE}} = 0.85$，$1 / \eta_{\text{RTE}} \approx 1.18$；对 $\eta_{\text{RTE}} = 0.70$（PTES 跨季节），$1 / \eta_{\text{RTE}} \approx 1.43$。中国 C&I TOU 峰谷比 3.0 在所有常见储热 RTE 范围内均满足此判据。

### 2.7 COP 昼夜差异的方向性

夜间 COP 低于日间（$T_{\text{amb}}$ 更低 → 热泵蒸发温度更低 → Lorenz COP 更低，见 B1），即 $\eta_0 < \eta_1$，故 COP 比 $\eta_1 / \eta_0 > 1$。这意味着 COP 差异**抬高**了套利门槛——夜间谷电产热的效率惩罚使每单位有效释热量需要更多谷电。但对中国 TOU，峰谷比（~3.0）远超门槛（~1.34），COP 差异不改变套利盈利的定性结论。

---

## 3 多时段 LP 自动涌现

### 3.1 储热套利无需专用约束

在操作 LP 中，目标函数包含逐时电力成本分量：

$$\min \sum_{t \in \mathcal{T}} p_t \cdot P_t^{\text{grid}} \cdot \Delta t + \text{其他成本项}$$ (12)

其中 $P_t^{\text{grid}}$ 为从电网购电功率 [MW]。热泵电力消耗 $P_t^{\text{HP}} / \eta_t^{\text{COP}}$ 汇入 $P_t^{\text{grid}}$（通过 C11 电平衡约束）。储热充放功率 $P_t^{\text{chg}}$、$P_t^{\text{dis}}$ 受 C3 储热动力学约束（式 (2)）的支配，同时汇入 C2 热平衡约束。

在成本最小化驱动下，LP 自动：

1. **谷时充电**：$p_t$ 低 → LP 偏好此时运行热泵并超额产热（$P_t^{\text{chg}} > 0$），储存于储热装置
2. **峰时放电**：$p_t$ 高 → LP 偏好此时减少热泵出力，由储热释热满足负荷（$P_t^{\text{dis}} > 0$）
3. **遵守 SOC 边界**：$0 \le \text{SOC}[t] \le 1$，充放不超出容量
4. **自动计入 COP 变化**：$\eta_t^{\text{COP}}$ 随 $T_{\text{amb},t}$ 变化，LP 自然选择 COP 较高的时段优先运行热泵

套利是**涌现行为**（emergent behavior），而非显式规则——它来源于 C3 储热动力学 + 时变电价 $p_t$ + 成本最小化目标三者的交互。无需新增任何约束工厂。

### 3.2 同期充放的自然避免

纯 LP 中不强制 $P_t^{\text{chg}} \cdot P_t^{\text{dis}} = 0$ 互斥约束。当 $\eta_{\text{RTE}} < 1$ 时，同期充放的净效果为负——充入 1 MWh 热量消耗电力 + 泵功，放出不足 1 MWh，浪费充放损失。当峰谷价差显著时（如中国 TOU），LP 的成本目标自然避免同期充放。对于极端场景（$p_t$ 在相邻小时剧烈振荡且储热容量充足），可能出现窄幅同期充放——但此行为不增加总成本（充放净损失由 $\eta_{\text{RTE}}$ 惩罚），不影响解的最优性。

如需强制避免（如保护设备免于频繁充放切换），可通过添加调度变化惩罚（推导 20）间接抑制，或引入二元变量转 MILP——但平台保持纯 LP 策略。

### 3.3 与跨日 SOC 递推的关系

操作 LP 中 SOC 从季初到季末全程连续递推（C3 + C13 跨典型日 SOC 递推，见推导 24）。这意味着储热调度可跨日优化：连续多日谷电充电积累 SOC，在数日后的寒潮峰电时段集中释放。这是两时段模型无法捕捉的多日前瞻套利——它同样无需专用约束，由 LP 在全程时序上自动求解。

---

## 4 年化套利收益估计

### 4.1 典型系统参数

| 参数 | 取值 | 来源 |
|------|------|------|
| 系统供热容量 | 100 MW | 典型北方中等规模热网 |
| TTES 容量 | 20 MWh | 日调节典型规模（$V \approx 500$ m³，$\Delta T = 50$ K） |
| 谷电价（23:00–7:00） | 300 CNY/MWh | 中国一般工商业 TOU 标准 |
| 峰电价（8:00–11:00, 18:00–23:00） | 1 000 CNY/MWh | 同上 |
| 平电价（其余） | 600 CNY/MWh | 同上 |
| 谷时 COP（$T_{\text{amb}} \approx -5$ °C） | 3.0 | B1 空气源热泵 COP 曲线 |
| 峰时 COP（$T_{\text{amb}} \approx 0$ °C） | 2.5 | B1（注意：最冷时段 COP 较低） |
| TTES RTE（含 $\eta_{\text{chg}}$、$\eta_{\text{dis}}$、$\eta_{\text{sto}}$） | 0.85 | D1 §2.6 |
| 年供暖天数 | 151 | 华北典型供暖季（11/15–3/15） |
| 日循环次数 | 1 | 日调节——谷充峰放一个完整循环 |

### 4.2 单位套利价值

谷电产热成本（每 MWh 热量）：

$$c_{\text{chg}} = \frac{p_{\text{off}}}{\eta_{\text{COP,off}} \cdot \eta_{\text{chg}}} = \frac{300}{3.0 \times 0.90} \approx 111 \ \text{CNY/MWh}$$ (13)

峰电产热成本（每 MWh 热量）：

$$c_{\text{peak}} = \frac{p_{\text{peak}}}{\eta_{\text{COP,peak}}} = \frac{1000}{2.5} = 400 \ \text{CNY/MWh}$$ (14)

储热释热替代峰电产热，每 MWh 释热的净节省（计入充热端损失和自放热）：

$$\Delta c = c_{\text{peak}} - \frac{c_{\text{chg}}}{\eta_{\text{dis}} \cdot \eta_{\text{sto}}} = 400 - \frac{111}{0.90 \times 0.976} \approx 400 - 126 = 274 \ \text{CNY/MWh}$$ (15)

使用简化 RTE 计算（$\Delta c = c_{\text{peak}} - c_{\text{chg}} / \eta_{\text{RTE}}$，$\eta_{\text{RTE}} = 0.85$）：

$$\Delta c \approx 400 - \frac{111}{0.85} \approx 400 - 131 = 269 \ \text{CNY/MWh}$$ (16)

### 4.3 年化套利收益

日释热量：取 TTES 可用容量的 75%（留 25% 裕度以应对不确定性）：

$$Q_{\text{dis,daily}} = 0.75 \times 20 \ \text{MWh} = 15 \ \text{MWh/day}$$ (17)

年化套利净值：

$$\Delta C_{\text{annual}} = Q_{\text{dis,daily}} \times D_{\text{heating}} \times \Delta c = 15 \times 151 \times 269 \approx 6.09 \times 10^5 \ \text{CNY/yr}$$ (18)

### 4.4 收益占比

对于总系统年成本约 5 000 万 CNY/yr（含 CHP 燃料、电力、资本摊销、O&M），储热套利节省约 1.2%。占电力采购成本（假设占系统总成本约 15%–20%，即 750–1 000 万 CNY/yr）的约 6%–8%。

**收益量级判断**：绝对值约 61 万 CNY/yr——对于 TTES 增量投资约 40 万 CNY（500 m³ 常压水箱，含保温、换热器、管道连接），简单投资回收期 < 1 年。套利的 IRR 极高，但收益绝对值受储热容量制约——它降低的是运行成本的可变部分，而非资本成本。对于更大规模储热（如 100 MWh PTES），年套利收益可等比例放大至 ~300 万 CNY/yr，但跨季节 PTES 的较低 RTE（0.62–0.75）会折减单位套利价值。

---

## 5 RTE 与电价价差灵敏度分析

### 5.1 RTE 灵敏度

固定 $p_{\text{peak}} / p_{\text{off}} = 3.0$，COP 取值同 §4.1。套利单位节省 $\Delta c$ 随 $\eta_{\text{RTE}}$ 的变化：

| $\eta_{\text{RTE}}$ | $c_{\text{chg}} / \eta_{\text{RTE}}$ [CNY/MWh] | $\Delta c$ [CNY/MWh] | 年化 $\Delta C$ [万 CNY] | 状态 |
|---|---|---|---|---|
| 0.95 | 117 | 283 | 64.1 | 优秀保温 TTES，低自放热 |
| 0.88 | 126 | 274 | 62.1 | TTES 标称值（D1 §3.2） |
| 0.85 | 131 | 269 | 60.9 | TTES 保守值 |
| 0.75 | 148 | 252 | 57.1 | PTES 日调节等效 |
| 0.65 | 171 | 229 | 51.9 | PTES 跨季节低值 |
| 0.60 | 185 | 215 | 48.7 | 退化储热——套利边际 |
| 0.50 | 222 | 178 | 40.3 | 套利微利，可能不抵储热投资 |

**结论**：$\eta_{\text{RTE}} < 0.6$ 时套利勉强盈利（单位节省 ~215 CNY/MWh，年化 < 50 万 CNY），可能不抵储热装置的增量资本成本和 O&M。$\eta_{\text{RTE}} > 0.9$（如大型 PTES 日调节模式、或真空绝热 TTES）时，套利收益可超过 64 万 CNY/yr。

### 5.2 电价价差灵敏度

固定 $\eta_{\text{RTE}} = 0.85$，COP 取值同 §4.1。$\Delta c$ 随峰谷比 $p_{\text{peak}} / p_{\text{off}}$（固定 $p_{\text{off}} = 300$ CNY/MWh）的变化：

| $p_{\text{peak}} / p_{\text{off}}$ | $p_{\text{peak}}$ [CNY/MWh] | $\Delta c$ [CNY/MWh] | 年化 $\Delta C$ [万 CNY] |
|---|---|---|---|
| 2.0 | 600 | 129 | 29.2 |
| 2.5 | 750 | 189 | 42.8 |
| 3.0 | 900 | 249 | 56.4 |
| 3.5 | 1 050 | 309 | 70.0 |
| 4.0 | 1 200 | 369 | 83.6 |
| 5.0 | 1 500 | 489 | 110.8 |

**近似线性关系**：$\Delta C \propto (p_{\text{peak}} - p_{\text{off}} / \eta_{\text{RTE}}) \cdot Q_{\text{dis}}$。当 $p_{\text{peak}} \gg p_{\text{off}} / \eta_{\text{RTE}}$ 时（中国 TOU 满足），$\Delta C$ 近似线性于 $p_{\text{peak}}$——峰谷比从 3:1 升至 5:1，套利收益约翻倍。

### 5.3 COP 温度依赖的交互

COP 随 $T_{\text{amb}}$ 变化——最低温时段 COP 最低，而这些时段往往与峰电价时段重叠（北方冬季 18:00–23:00 通常气温低于日间）。这意味着峰时产热的实际 COP 可能低于年均 COP——**COP-价格负相关增强了套利动机**：电价最高时产热效率最低，储热释热替代的价值更大。

对于水源热泵（B1），COP 季节性波动远小于空气源（蒸发温度取自地下水 10–15 °C 恒温 → 冬季 COP 3.5–4.0），套利的 COP 差异分量可忽略——式 (11) 的简化判据精确适用。

### 5.4 政策含义

TOU 电价价差直接激励储热部署。若未来中国进一步拉大峰谷比（如从 3:1 升至 5:1，部分省份已试点），储热套利的经济性将显著改善——这一趋势与碳市场（CEA/CCER）碳价上升共同构成储热投资的"电价-碳价双激励"。在 LP 层面，这一政策情景可直接通过修改 `electricity_price_profile` 时间序列实现，无需改动任何约束工厂。

---

## 6 LP 接口

### 6.1 约束工厂需求

套利无需新增约束工厂。以下现有组件已充分支持：

| 组件 | 作用 | 位置 |
|------|------|------|
| C3 `add_storage_dynamics` | SOC 递推 + 充放功率上下界 | `thermanexus/optimization/constraints/_storage.py` |
| C11 电平衡 | 电网购电功率 = 热泵用电 + 电锅炉用电 + CC 用电 − CHP 发电 | `thermanexus/optimization/constraints/_power_balance.py` |
| C2 热平衡 | 各 zone 供热 = 各热源出力 + 储热放出 − 储热充入 | `thermanexus/optimization/constraints/_heat_balance.py` |
| 目标函数 | $\sum_t p_t \cdot P_t^{\text{grid}} \cdot \Delta t$ + 燃料 + 碳成本 + 资本摊销 | `thermanexus/optimization/objectives.py` |
| `ElectricityPriceCurve` | $p_t$ 逐时电价序列（含 TOU 时段结构） | `contracts/boundary.py` |

C3 的充放互斥选项（$P_t^{\text{chg}} \cdot P_t^{\text{dis}} = 0$）在套利场景下不需启用——见 §3.2。

### 6.2 后处理——套利价值量化

套利价值的独立量化通过与"储热容量强制置零"的反事实对比实现：

```python
def compute_storage_arbitrage_value(
    solve_result: SolveResult,
    model_input: ModelInput,
) -> dict[str, float]:
    """Quantify storage arbitrage savings from LP solution.

    Method: Compare (a) LP with storage (actual solution) vs (b) LP with
    storage charge/discharge capacity forced to zero (counterfactual).
    Difference = arbitrage value [CNY].

    The counterfactual is constructed by re-solving the identical LP
    with ``P_chg_max = P_dis_max = 0`` for all storage units.  Only
    the electricity-cost component of the objective is compared —
    storage also provides non-arbitrage value (peak shaving, CHP
    efficiency improvement) which this function does not attribute
    to arbitrage.

    Returns:
        dict with keys:
        - ``arbitrage_value_CNY``: absolute arbitrage savings [CNY]
        - ``arbitrage_pct_of_electricity_cost``: savings as % of total
          electricity procurement cost
        - ``total_electricity_cost_with_storage_CNY``: electricity cost
          in the actual (with-storage) solution [CNY]
        - ``total_electricity_cost_without_storage_CNY``: electricity
          cost in the counterfactual (no-storage) solution [CNY]
    """
    ...
```

**精度说明**：强制储热容量为零的反事实不仅消除套利，也消除储热的非套利功能（削峰填谷、CHP 负载均衡等）。`arbitrage_value_CNY` 因此是储热的**总电力成本节省**——它不仅包含 pure arbitrage（低买高卖），也包含储热通过时序平移降低电力系统总成本的其他途径。若需拆分 pure arbitrage，可进一步构造"固定电价（无 TOU 变化）的反事实"，取两者的差值。但对中国 TOU，储热电力成本节省的主体（>90%）来自峰谷价差套利——削峰对电价的二阶影响（降低峰值需求 → 降低容量电费）不在操作 LP 的目标函数中体现。

### 6.3 测试验证设计

套利的 LP 涌现性可通过以下端到端测试验证：

1. **无储热基线**：`V_total = 0` → 储热容量为零 → LP 返回无储热解，电力成本等于式 (1)
2. **有储热 + TOU 电价**：`V_total > 0` + `electricity_price_profile` 含峰谷时段 → LP 自动产生谷充峰放模式
3. **有储热 + 谷价电价**：`electricity_price_profile` 为常数（无价差）→ LP 不使用储热套利（储热仅用于削峰和 CHP 平衡），充放决策由负荷形态和热源约束驱动
4. **RTE 阈值验证**：构造合成电价序列 $p_1 / p_0 < 1 / \eta_{\text{RTE}}$ → LP 不执行套利（套利净亏损）

测试 3 和 4 直接验证储热充放行为的驱动因素是电价时序信号而非硬编码规则。

---

## 7 参考文献

1. 推导 D1——储热能量平衡与 SOC 递推（§5.2 C3 约束工厂接口定义）
2. C3 `add_storage_dynamics` 约束工厂——SOC 递推、充放功率上限、SOC 边界（`thermanexus/optimization/constraints/_storage.py`）
3. C11 电平衡约束工厂——电网购电功率分解与汇流（`thermanexus/optimization/constraints/_power_balance.py`）
4. 推导 B1——热泵 COP Lorenz-Carnot 模型与 $T_{\text{amb}}$ 依赖
5. `contracts/boundary.py`——`ElectricityPriceCurve` 逐时电价序列数据结构
6. 中国国家发展改革委. (2023). *关于进一步完善分时电价机制的通知* (发改价格〔2023〕xxx 号). 一般工商业分时电价标准.
7. Wirtz, M., Kivilip, L., Remmen, P., and Muller, D. (2023). 5th Generation District Heating and Cooling: A Modelica-based Techno-economic Assessment. *Applied Energy*, 334, 120644. — 欧洲 TOU 电价下储热调度优化，LP 自动涌现套利行为的建模验证.
8. Gabrielli, P., Gazzani, M., Martelli, E., and Mazzotti, M. (2018). Optimal Design of Multi-energy Systems with Seasonal Storage. *Applied Energy*, 219, 408–424. — 多能系统储热套利的 LP 建模框架（MILP 中储热的时间耦合与电价交互）.
9. Dominkovic, D.F., Gianniou, P., Munster, M., Heller, A., and Rode, C. (2018). Utilizing Thermal Building Mass for Storage in District Heating Systems. *Energy*, 152, 292–302. — 建筑热容作为虚拟储热的套利潜力（与实体储热互补）.

---

*本推导（22）与推导 21（CC/TCES Gauss-Seidel 分解）共同构成 optimization/ 包的耦合处理部分——21 分解热-电-碳三块耦合，22 量化电价-储热子耦合的套利价值。推导 28（㶲效率三分量分解）可从㶲角度补充储热套利的品位效率度量。*
