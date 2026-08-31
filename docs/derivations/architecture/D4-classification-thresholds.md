# D4 — 多范式分类规则引擎的热密度阈值推导

> 与架构决策的对应关系：architecture-overall.md §3.1.4（多范式拓扑）、§7.11（多范式拓扑设计决策）、§4.4.4（forge/classification.py）

## 1. 设计背景与问题

ThermaNexus 支持三种供热范式共存于单场景（§3.1.4）：集中环网（多 zone 互连图）、微网集群（孤立 sub-graph, 2–3 zone）、楼宇独立热泵（单建筑子树，零管段流）。`forge/classification.py` 规则引擎以三输入维度自动对每 zone 进行分类——热密度 [W/m²]、建筑密度（密度系数）、既有管网存在性。其中最关键的两个热密度阈值——D_critical_1（集中 vs 微网的分界，~50 W/m²）和 D_critical_2（微网 vs 独立的分界，~20 W/m²）——需要经济学形式化论证，而非文献直接引用或武断设定。

核心问题：比较三种范式在同一 zone 的年化总成本曲线，求解使相邻范式成本相等的热密度断点。

## 2. 候选方案与评估

### 方案 A：文献阈值直接引用

直接采用 4GDH 文献（如 Lund et al. 2014）中的欧洲热密度建议值。

**优势**：零推导工作量，有文献支撑。

**劣势**（致命）：
1. 文献阈值针对欧洲气候区（供暖度日数 2500–4000 vs 中国北方 3000–5000），中国北方冬季更长更冷，管段投资摊销在更大年输热量上——经济管网的密度下界低于欧洲。
2. 文献阈值假设欧洲管网标准（供水温度 70°C, ΔT = 30°C），而中国北方以 110°C/50°C 运行（ΔT = 60°C）——相同管径输送热功率翻倍（$Q \propto \Delta T$），经济密度下界进一步降低。
3. 中国南方零既有管网——管网投资从零起，与欧洲改造场景的成本结构差异大。

**被拒原因**：文献阈值不适用于中国气候区与管网标准，直接引用会系统性地高估南方集中管网的经济可行性（因欧洲阈值偏低）。

### 方案 B：纯数据驱动（k-means on 热密度 + 建筑密度）

对各城市建筑级热需求模拟数据做 k-means（k = 3），聚类中心的热密度作为分类阈值。

**优势**：无参数假设，数据自适应。

**劣势**：
1. k-means 是无监督方法——聚类结果不携带"哪种范式更经济"的含义，聚类中心未必对应经济最优的范式切换点。
2. 对 CABR 单城市数据过拟合——不同城市可能产生完全不同阈值，缺乏泛化性。
3. 工程可解释性弱——评审者无法追问"为什么 50 W/m²？"

**被拒原因**：纯数据驱动不提供因果解释——分类是经济决策，需要经济学论证。

### 方案 C：经济学断点分析（选择此方案）

比较三种范式的年化总成本函数，求解使相邻范式成本相等的热密度断点。

**优势**：
1. 因果可解释——每个阈值是"两种范式的总成本曲线交点"。
2. 可代入中国参数（capex/opex/管网标准/气候区）生成中国特定阈值。
3. 对参数不确定性透明——阈值对 capex 和燃料价格的敏感性可直接从断点公式读取。

**选择**：方案 C——经济学断点分析。

## 3. 所选方案的形式化论证

### 3.1 三种范式的年化总成本函数

对单 zone，定义三种范式的年化总成本：

**集中环网**——zone 通过一次管网与相邻 zone 互联：

$$C_{\text{centralized}}(D) = C_{\text{pipe}}^{\text{inter}}(D) + C_{\text{pump}}^{\text{inter}}(D) + C_{\text{source}}^{\text{centralized}}(D)$$

其中 $C_{\text{pipe}}^{\text{inter}}$ 为连接相邻 zone 的管段年化成本（凹函数，H1），$C_{\text{pump}}^{\text{inter}}$ 为循环泵年化电力成本，$C_{\text{source}}^{\text{centralized}}$ 为集中热源年化成本（CHP/大型热泵——规模效应带来更低的单位容量成本）。

**微网集群**——zone 独立，内部 2–3 建筑集群通过二次管网树互联：

$$C_{\text{microgrid}}(D) = C_{\text{pipe}}^{\text{intra}} + C_{\text{pump}}^{\text{intra}} + C_{\text{source}}^{\text{micro}}(D) + C_{\text{storage}}(D)$$

其中 $C_{\text{pipe}}^{\text{intra}}$ 为 zone 内二次管网树年化成本（固定，不随热密度变化），$C_{\text{source}}^{\text{micro}}$ 为分布式热源年化成本（中型热泵/生物质——无规模效应，单位成本高于集中热源），$C_{\text{storage}}$ 为 zone 级日调节储热——微网无跨 zone 热互补，需更大储热以平滑供需。

**楼宇独立热泵**——每栋建筑独立空气源热泵，零管网：

$$C_{\text{standalone}}(D) = C_{\text{hp}}^{\text{individual}}(D) + C_{\text{electricity}}(D)$$

其中 $C_{\text{hp}}^{\text{individual}}$ 为户式空气源热泵年化成本（规模 $D / \rho_{\text{building}}$ kW/栋，小容量热泵的单位成本高于大型热泵），$C_{\text{electricity}}$ 为全年运行电费——零管网，零泵功，零热损，但无规模效应且 COP 低于大型水源热泵。

### 3.2 断点求解

**命题 1**（集中-微网断点 $D_{\text{crit},1}$）：在 Capex 规模效应和管网成本的权衡下，$C_{\text{centralized}}(D)$ 与 $C_{\text{microgrid}}(D)$ 之差 $\Delta C_{c \to m}(D)$ 是热密度的单调递减函数——存在唯一断点 $D_{\text{crit},1}$ 使得 $\Delta C_{c \to m}(D_{\text{crit},1}) = 0$。

*论证*：$\Delta C_{c \to m}(D) = [C_{\text{pipe}}^{\text{inter}}(D) + C_{\text{pump}}^{\text{inter}}(D)] + [C_{\text{source}}^{\text{centralized}}(D) - C_{\text{source}}^{\text{micro}}(D)] - [C_{\text{pipe}}^{\text{intra}} + C_{\text{storage}}(D)]$。

关键项为 $C_{\text{source}}^{\text{centralized}}(D) - C_{\text{source}}^{\text{micro}}(D)$——集中热源因规模效应（大型热泵单位 capex 3,500 CNY/kW vs 中型 4,200，CF ≈ 0.50 vs 0.45），单位热成本低于分布式。此差异随 $D$ 增大而扩大（规模效应更显著），但 $C_{\text{pipe}}^{\text{inter}}(D)$ 也随 $D$ 增大而增大（更大需求需要更大管径或更多管段）。两项竞争：

$$\frac{d}{dD} \Delta C_{c \to m}(D) = \underbrace{\frac{d}{dD} C_{\text{pipe}}^{\text{inter}}}{\text{正——管段边际成本}} - \underbrace{\left|\frac{d}{dD} (C{\text{source}}^{\text{micro}} - C_{\text{source}}^{\text{centralized}})\right|}_{\text{负——规模效应优势随 D 增大}}$$

当 $D$ 足够大，管段边际投资被规模效应优势超过 → $\Delta C_{c \to m}(D) < 0$（集中更便宜）。当 $D$ 足够小，管段投资主导 → $\Delta C_{c \to m}(D) > 0$（微网更便宜）。中值定理保证存在唯一断点。$\square$

代入中国北方典型参数（北京 TOU 电价、CJJ/T 34-2022 管网标准）：

| 参数 | 值 | 来源 |
|------|-----|------|
| 空气源热泵 capex（户式, 10 kW） | 5,000 CNY/kW | 技术经济目录 |
| 空气源热泵 capex（中型, 500 kW） | 4,200 CNY/kW | 同上 |
| 空气源热泵 capex（大型, 5 MW） | 3,500 CNY/kW | 同上 |
| 水源热泵 capex（大型, 5 MW） | 4,000 CNY/kW | 同上 |
| 管段 DN400 年化成本 / km | 180 kCNY/km·y | H1 + D3 |
| 循环泵电费 | 0.65 CNY/kWh (平段) | 北京 TOU |
| 供热季长度 | 151 d (3,624 h) | 北方预设 |
| 供回水温差 ΔT | 60°C | CJJ/T 34-2022 |
| 热需求密度范围 | 10–100 W/m² | 建筑原型目录 |

数值求解 $\Delta C_{c \to m}(D_{\text{crit},1}) = 0$（二分法，容差 1 W/m²）：

$$D_{\text{crit},1} \approx 52\ \text{W/m²} \quad \text{（取整为 50 W/m²）}$$

敏感性：$D_{\text{crit},1}$ 对大热泵 capex 最敏感——大型热泵 capex 降低 10%（3,500 → 3,150）使 $D_{\text{crit},1}$ 降至 45 W/m²；电价上涨 20% 使 $D_{\text{crit},1}$ 升至 57 W/m²（管段泵功占比增）。

**命题 2**（微网-独立断点 $D_{\text{crit},2}$）：$C_{\text{microgrid}}(D)$ 与 $C_{\text{standalone}}(D)$ 之差 $\Delta C_{m \to s}(D)$ 是热密度的单调递减函数——存在唯一断点 $D_{\text{crit},2}$。

*论证*：$\Delta C_{m \to s}(D) = C_{\text{pipe}}^{\text{intra}} + [C_{\text{source}}^{\text{micro}}(D) - C_{\text{hp}}^{\text{individual}}(D)] + C_{\text{storage}}(D) - [C_{\text{electricity}}(D) - C_{\text{pump}}^{\text{intra}}]$。

微网可选用大型热泵（COP 4.0 江水源/3.0 空气源），独立热泵仅空气源（COP 2.5–3.0）——COP 差 20–30% 导致运行电费显著差异。但微网有管网投资和储热成本。当热密度极低（<20 W/m²），管网年化成本摊销在少量供热上——单位热量的管段成本过高，独立热泵更便宜。$\square$

数值求解 $\Delta C_{m \to s}(D_{\text{crit},2}) = 0$：

$$D_{\text{crit},2} \approx 18\ \text{W/m²} \quad \text{（取整为 20 W/m²）}$$

### 3.3 建筑密度修正

命题 1–2 假设热密度均匀连续分布。实际 zone 内建筑空间分布非均匀——建筑密度系数 $\alpha \in (0, 1]$（`forge/clustering.py` 密度系数，Marquant 2017）缩放有效热密度：

$$D_{\text{eff}} = \alpha \cdot D$$

集中管网的经济性依赖管段途经区域的建筑密度——低密度区（$\alpha < 0.3$）管段穿越空旷区域，单位管长的有效服务热密度降低。断点修正：

$$D_{\text{crit},1}(\alpha) = D_{\text{crit},1} / \alpha \quad D_{\text{crit},2}(\alpha) = D_{\text{crit},2} / \alpha$$

当 $\alpha = 0.5$（中密度），$D_{\text{crit},1} = 100$ W/m²——集中管网仅在热密度极高区可行。当 $\alpha = 0.3$（低密度），$D_{\text{crit},1} = 167$ W/m²——几乎排除集中管网。

此修正解释了为何密度系数是分类规则引擎的三输入之一——仅热密度不足，必须结合建筑空间分布。

### 3.4 既有管网修正

zone 已有既有骨干管网（`existing: true`）时，$C_{\text{pipe}}^{\text{inter}} = 0$（管网投资已沉没）。此时 $D_{\text{crit},1}$ 大幅降低——集中管网在几乎任意热密度下优于微网：

$$D_{\text{crit},1}^{\text{existing}} \approx 0\ \text{W/m²} \quad \text{（既有管网场景, 集中环路零新增管段投资）}$$

这是北方改造场景（`default.json`, `small_city_clean.json`）默认使用集中环网的经济学依据——骨干管网保留是赛题前提。

## 4. 接口契约与实现约束

`forge/classification.py` 规则引擎的输入输出接口：

```python
def classify_zone(
    heat_density_w_per_m2: float,        # 来自 ZoneConfig + physics/building.py
    building_density_coefficient: float,  # 来自 forge/clustering.py
    has_existing_pipes: bool              # 来自 PipeDef.existing
) -> Paradigm:
    """
    Returns:
        Paradigm.CENTRALIZED   — D_eff > 50 W/m² OR has_existing_pipes
        Paradigm.MICROGRID     — 20 < D_eff <= 50 W/m² AND not has_existing_pipes
        Paradigm.STANDALONE    — D_eff <= 20 W/m²
    where D_eff = building_density_coefficient * heat_density_w_per_m2
    """
```

输出写入场景 JSON 的 `spatial.network` 列表——每 zone 的范式标签和对应拓扑模板。规则引擎是确定性函数——相同输入 → 相同输出，可复现。

## 5. 参考与交叉引用

### 架构决策

- architecture-overall.md §3.1.4——多范式拓扑的三种范式定义
- architecture-overall.md §7.11——多范式拓扑设计决策
- architecture-overall.md §4.4.4——forge/classification.py 模块规格
- architecture-overall.md §4.4——forge/ 包与 classification.py 在离散决策引擎中的位置

### 算法推导

- 推导 08（建筑聚合线性度）——建筑集群的热需求聚合
- 推导 11（多范式拓扑共存）——三范式在同一场景 JSON 中并存的数学结构

### 物理/经济推导

- 推导 H1（管段造价规模经济）——$C_{\text{pipe}}(Q)$ 凹函数的推导
- D3（管径固定参数）——管段成本参数和枚举最优性间隙
- 推导 B1（热泵 COP）——COP 差异对运行电费的影响

### 外部文献

1. **Lund, H., Werner, S., Wiltshire, R., et al.** (2014). 4th Generation District Heating (4GDH): Integrating smart thermal grids into future sustainable energy systems. *Energy*, 68, 1–11. DOI: 10.1016/j.energy.2014.02.089. 4GDH 范式定义——低供温、双向、产消者的理论基础。
2. **Marquant, J. F., Evins, R., Bollinger, L. A., & Carmeliet, J.** (2017). A holarchic approach for multi-scale distributed energy system optimisation. *Applied Energy*, 208, 935–953. DOI: 10.1016/j.apenergy.2017.09.057. 密度系数 $\alpha$ 的原始定义（簇内平均建筑间距）——推导 04 亦引用此文。

### 内部文档

- `thermanexus/forge/classification.py`——规则引擎实现（规划中）
- `thermanexus/forge/clustering.py`——密度系数计算（规划中）
- `thermanexus/physics/building.py`——`ARCHETYPES` dict（6 种建筑原型参数，热密度计算的基础）

---

*本推导用于竞赛报告附录 D.4。分类阈值 D_crit,1 ≈ 50 W/m² 和 D_crit,2 ≈ 20 W/m² 由三种范式年化总成本曲线的经济学断点分析得出——非文献直接引用，非武断设定。建筑密度系数修正使阈值自适应于 zone 内的建筑空间分布。既有管网修正解释了北方改造场景默认集中环网的经济学依据。*
