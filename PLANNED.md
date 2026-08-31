# PLANNED — 实现状态追踪

> Created: 2026-06-16 · Updated: 2026-06-20 (v3.5) · **2026-07-31 起转为历史记录（见下）**
>
> **角色变更（2026-06-19）**：模块规格和设计决策已合并至 [docs/design/architecture-overall.md](docs/design/architecture-overall.md)（v1.2）。PLANNED.md 现转为**实现状态追踪**——记录每项任务的完成状态（⭕ 未开始 / 🔵 进行中 / ✅ 已完成）。新增模块的详细规格以 architecture-overall.md 为准，此处仅保留任务标识和状态。

> **角色变更（2026-07-31）**：本文档各节状态停留在 2026-06-20 ~ 2026-07-15，
> 已不再作为当前实现状态的权威来源。**当前状态以 HANDOFF.md（未追踪）+ [DECISIONS.md](DECISIONS.md) + 各包 `CLAUDE.md` 为准**。
> 下文 §4–§6 的历史偏差清单保留作审查记录，但多项已被后续实现解决，关键修正如下（2026-07-31 核对）：
>
> - C8 `_tree.py` / C9 `_capture.py` 已从 stub 变为完整实现（约束迁入 optimization/constraints/）；
> - `projection.py` 已实现 C2（热平衡）+ C7（舒适代理）+ C3 仅 SOC 上下界（无充放/递推动态）；
> - `solve_with_hydraulic_feedback()` 已实现（solver.py）；
> - CHP 最低出力（O8 `_chp.py`）与热电耦合（O9 `_chp_coupling.py`）已接入；
> - `train_tft()` / `train_mpc_policy()` 已实装，模型产物在 `models/`；
> - 约束体系已扩展至 **C1–C18 + 附加工厂**（见 `thermanexus/optimization/CLAUDE.md` 清单）。
>
> **2026-07-31 复核（对照代码逐项核对 §4–§7 清单）**：以下项**仍未实现**：
> - 峰值负荷/极寒日显式约束（§4 #3、§6.2）——优化约束中无对应实现（仅 api/routes/validate.py 峰值校验，非 LP 约束）；
> - 泵功耗进入电平衡 C11（§4 #4、§6.2）——泵功耗仅在水力校验报告（physics/network + api/hydraulic），未进电平衡/目标；
> - `coupling.py` / `capture_subproblem.py` / `tces_subproblem.py`（O7、§9.2）——优化侧分解模块未实现（分析侧 exergy_storage / coupling_diagnostics / capture 已有）；
> - `scripts/admm_self_check.py`（§6.5）——不存在；
> - ONNX 模型产物（C3/F6）——训练函数已实装，`models/*.onnx` 按 .gitignore 不入库，需本地训练生成。
> 其余 §6–§7 清单项均已核对落地（模块/函数/测试存在；部分实现位置与清单不同，见 INSIGHTS §5 文档索引）。

**与现有文档的关系**：
- [CLAUDE.md](CLAUDE.md)：架构规范（"应该怎么做"）
- [docs/design/architecture-overall.md](docs/design/architecture-overall.md) (v1.2)：**模块规格和设计决策的权威来源**——PLANNED 原 §1–§5, §8–§9 全部模块规格已合并于此
- [DECISIONS.md](DECISIONS.md)：关键决策记录（"为什么选这个"）
- [INSIGHTS.md](INSIGHTS.md)：发现与分析（"这说明了什么"）
- Sprint 计划（`docs/archived/plans/`）：时间线（"什么时候做"）

---


## 1-5B. 模块规格与设计补充

详细模块规格已合并至 [architecture-overall.md](docs/design/architecture-overall.md)。推迟决策见 [DECISIONS.md](DECISIONS.md)。赛题对齐缺口分析见 [归档 INSIGHTS §5](docs/archived/insights-archive-20260731.md)。

---
## 4. 评审改进项总览

汇总归档 INSIGHTS §6 七项改进项的实现规格（详见各子项出处）。全部在现有 LP 架构内，零破坏性变更。

| # | 改进项 | 行数 | Sprint | 出处 |
|---|--------|------|--------|------|
| 1 | 热源启停/最小运行时间 | ~30 | Sprint 3 | 归档 INSIGHTS §6 改进项 #1 |
| 2 | COP 二维耦合展示 | 0（已有 `PiecewiseLinear2D`） | Sprint 3 | 归档 INSIGHTS §6 改进项 #2 |
| 3 | 峰值负荷定义（显式极寒日约束） | ~10 | Sprint 2 | 归档 INSIGHTS §6 改进项 #3 |
| 4 | 泵功耗进入电平衡 | ~15 | Sprint 3–4 | §1.3 |
| 5 | 模型误差鲁棒性 | ~20 | Sprint 5 | 归档 INSIGHTS §6 改进项 #5 |
| 6 | 传统方法 Baseline | ~50 | Sprint 5 | §1.5 |
| 7 | 决策解释层 | ~100 | Sprint 5 | §1.6 |

合计 ~225 行。

---

## 5. 架构设计阶段推迟的决策

以下项在架构设计阶段因信息不足而推迟——当前状态和触发条件在此明确。

### 5.1 储热站容量上限——二值门控扩展为容量受限

**状态**：待实现。当前 `SitingConstraints` 对储热技术仅做二值门控（`aquifer_available: bool`、`borehole_available: bool`）。PTES 默认无空间约束。

**方案**：`SitingConstraints` 增加三个可选字段：

```
ptes_max_mwh: float | None = None     # PTES 可用土地面积上限
btes_max_mwh: float | None = None     # BTES 地质条件允许的最大钻孔储热容量
ates_max_mwh: float | None = None     # ATES 含水层允许的最大储热容量
```

`None` = 沿用现有二值逻辑（不设限），赋值则作为 `add_siting_constraints` 的容量上限输入。~10 行 Python（`config/models.py`），约束工厂已有容量上限逻辑，零结构变更。

**理由**：PTES 需要土地面积（~2–3 m²/MWh）、BTES 受钻孔密度限制、ATES 受含水层渗透率限制。当前二值门控在规划尺度可接受（详细上限需地质勘探），但增加可选上限字段后，有勘探数据的场景可注入约束，无数据场景不受影响。

**实现**：Sprint 3（与 siting 约束工厂同期）。

### 5.2 管径优化——固定参数 vs LP 变量

**状态**：推迟。当前管径 `diameter_mm` 是场景 JSON 固定参数。

**分析**：引入管径作为连续变量会使压损约束变为非凸（Δp ∝ 1/D⁵），破坏 LP 结构。固定管径 + 离散候选集（预设 3–4 种候选管径 per 管段）是实用折中。北方改造场景管径固定（既有管网保留），南方场景候选集已可通过 GIS 管段生成覆盖。

**触发条件**：若赛后有人质疑"为什么不优化管径"，已有充分回答——非凸性天然不适合 LP，离散候选集是工程师标准做法。

### 5.3 簇间分离优化层——|Z| > 10 时的扩展路径

**状态**：当前不实现。当前 |Z| = 4–6，一次网 LP ~40K 变量完全可解。

**预留接口**：`optimization/` 的模块化约束工厂已支持分解——若未来需分离簇间优化，约束工厂可直接在 per-cluster 模型和 inter-cluster 模型中复用。不需要重写约束代码。

**触发条件**：zone 数扩展到 10+ 且投资 LP 求解时间 > 60s。

### 5.4 建筑反向潮流——热产消者

**状态**：推迟。移除 `max(·,0)` 钳位的分析已完成（归档 INSIGHTS §1），~5 行变更。

**推迟理由**：(a) 竞赛场景默认建筑为净消费者——北方改造场景主要需求发生在寒潮日，太阳得热微弱，反向潮流的实际发生频率极低；(b) 4GDH 概念在竞寒语境中不是评分项——作为"前瞻性"在报告 §8 展望中提及即可，不需要代码实现。

**触发条件**：若 CABR 明确关注 4GDH 或提供含低能耗建筑的场景数据。Sprint 6 报告定稿前再次确认是否纳入。

---

## 5B. 架构设计补充——赛题对齐缺口（2026-06-24）

对赛题"三、题目介绍"逐项审查，识别出六项架构层面尚未充分设计或未被显式标注的缺口。已排除"架构已设计、仅源码/数据未到位"的项（如运行 LP 全季验证、MPC NN 模式、跨季节储热 C13、㶲效率分析模块、GISMapView 等——这些在 §6–§9 已有实现规划，不在此列）。

六项均可在现有架构上完善，无结构性障碍。

### 5B.1 方案遍历策略——离散-连续双层筛选框架

**赛题要求**："自动生成海量技术组合并筛选出兼顾全生命周期经济性与低碳性的最优解集"

**分析**：LP 在连续容量空间上已实现隐式筛选——不经济的技术自动归零，经济的技术自动定容。但以下离散选择 LP 单次求解无法跨越：

- 技术路线开关：含/不含跨季节储热——PTES=0 时其余技术的最优配置可能不同，但 LP 一次求解只能看到 PTES 可用这一种假设下的最优解
- 拓扑变体：Steiner MILP 的多方案——不同管段选择改变热源调度经济性边界
- 存量退出深度：CHP 最低负荷的离散档位（30%/50%/70%）——不同退出深度下热泵的竞争地位不同

这些离散维度需显式枚举——不是 LP 的缺陷，而是离散决策天然需要分支。

**双层筛选策略**：

1. **粗筛（连续层）**：全技术 LP 求解 → 观察哪些技术被归零或触达上界 → 归零技术归档为"已考虑、不经济" → 活跃技术集进入精筛。这一步将组合空间从"所有技术 × 所有容量"压缩至"活跃技术子集"。
2. **精筛（离散层）**：对活跃技术集的离散组合做系统遍历——笛卡尔积生成 N 个场景变体 → 各变体独立跑 LP + ε-约束 Pareto 扫描 → 全局 Pareto 聚合（跨变体去除非支配解）。

**全局最优性保证**：

- 连续子空间内：LP 全局最优性定理保证无遗漏——在每个变体对应的连续子空间内，simplex 找到的是全局最优
- 离散变体间：枚举维度覆盖完备——若枚举了"跨季节储热有/无"、"拓扑方案 A/B/C"，则不存在遗漏
- 筛选逻辑自洽：粗筛→精筛不是盲目穷举——先让 LP 指出哪些技术值得认真考虑，再在值得考虑的子集中做离散遍历

**编排方式**：所有变体调用同一 `solve()` 函数，仅输入参数不同。离散维度定义在编排脚本中——不进入 LP 代码、不进入约束工厂、不进入 forge/ 核心模块。编排脚本是 `optimization/` 和 `forge/` 的消费者，不属于任一核心包。

**实现**：

- `scripts/technology_screening.py`（~100 行，Sprint 4–5）：离散维度定义（技术开关 × 拓扑变体 × 存量退出深度）→ 变体生成 → 逐变体调 LP + ε-约束 → 收集 SolveResult
- `analysis/pareto.py` 新增 `merge_pareto_frontiers(results: list[SolveResult]) -> list[SolveResult]`（~30 行）：跨变体全局 Pareto 过滤，每个非支配解附带"技术路线标签"（如"CHP 50%最低负荷 + PTES + 无 CC"）
- 详见 §6.5 实现清单；设计决策见 [DECISIONS.md D49](DECISIONS.md#2026-06-24-d49--方案遍历策略离散-连续双层筛选框架)

**与 forge/ 的关系**：forge/ 的拓扑/选址生成是组合枚举的输入源——Steiner MILP 产出多个拓扑变体，自动进入组合矩阵。不依赖 forge/ 的场景可手动定义离散维度。

### 5B.2 空间覆盖效率量化指标

**赛题要求**："基于地理信息优化热源布局与输配半径，提升系统的空间覆盖效率"

**分析**：forge/ 已优化拓扑和选址，管段长度、热损率、输配半径等单项指标在求解结果中可用，但未被整合为综合的"空间覆盖效率"度量。"提升"意味着需要一个可比较的量化指标——无度量则无证据。

**方案**：`analysis/spatial_efficiency.py`（~30 行，Sprint 4），输出三项指标：

- `network_density`（m/km²）：单位供热面积的管网总长度
- `weighted_delivery_radius`（km）：以热源容量加权的平均输配半径
- `distribution_loss_ratio`（%）：输配热损占总供热量的比例

纯后处理——读已有管段长度、管段热损、zone 面积数据，不改 LP。

### 5B.3 全生命周期成本方法论显式化

**赛题要求**："兼顾全生命周期经济性"

**分析**：当前目标函数使用年化投资成本（CAPEX × CRF）+ 年运营成本——这是能源系统规划的工程标准做法。但"全生命周期"的声称需显式配套：各技术寿命假设（热泵 15–20 年 vs 管道 30–50 年 vs 储热 20–30 年）、折现率选择、残值处理。年度化掩盖了置换时序——若评审追问这些假设，当前设计缺乏明确的方法论回答。

**方案**：不改代码。在场景 JSON 的 `EconomicParams` 或报告方法论章节中显式记录：(a) 各技术默认经济寿命和对应的 CRF；(b) 折现率默认值和灵敏度扰动范围（±2%）；(c) 年度化近似的工程合理性论证（规划阶段的投资决策不涉及实际置换时序——置换触发取决于设备实际状态，非优化决策变量）。在灵敏度分析中展示折现率扰动对 Pareto 前沿的影响。设计决策见 [DECISIONS.md D50](DECISIONS.md#2026-06-24-d50--全生命周期成本方法论年化近似)。

### 5B.4 场景二生物质供应链约束

**赛题要求**：场景二"基于分布式热泵、生物质能或区域微网的低成本清洁供热体系"

**分析**：生物质仅作为热源参数存在（`fuel_type: "biomass"`），无供应链约束。但生物质有物理边界——收运半径 ~50–100 km 经济半径、季节性供应波动（秋收后秸秆集中供应）、与农业系统的竞争（饲料/还田 vs 燃料）。LP 可能调度出生物质全年满发的"最优解"，在物理上不可行。场景二以生物质为主要候选技术路径之一，此约束缺失可能导致优化结果无法落地。

**方案**：`TechnoEconomicConfig` 新增两个可选字段（不影响不使用生物质的场景）：

- `biomass_annual_mwh: float | None = None`：基于收运半径和耕地面积的年度可用总量上限
- `biomass_monthly_availability: list[float] | None = None`：12 个月可用性系数（0–1），反映收获季节性

约束工厂 `_sources.py` 新增 ~10 行——若字段非 None 则激活年度上限和月度可用性约束。不改 LP 结构，不增加变量类别。

### 5B.5 需求侧灵活性显式化

**赛题要求**："随机波动的用户末端"——用户侧被赛题列为与"城市级大网迟滞"和"区域微网灵活"并列的第三个动态响应维度

**分析**：建筑热惯性 + C7 舒适约束（T ∈ [18,22]°C）已赋予模型利用建筑热质量做负荷时移的能力——预加热/预冷在舒适带内的调度。此能力在技术上已存在，但在架构文档中未被识别和标注为"需求侧灵活性"。这是一个叙事缺口，非技术缺口。

**方案**：

- 架构文档 `architecture-overall.md` §7.5（MPC）增加"隐式需求响应"定位——建筑热质量作为短期储能资源
- `analysis/demand_flexibility.py`（~20 行，Sprint 4）：`flexibility_utilization(t_indoor, t_outdoor)`——量化预加热幅度（ΔT 高于稳态需求的小时数）和时段占比
- 零 LP 变更

### 5B.6 微网 vs 集中管网分区逻辑区分

**赛题要求**：场景二"集约化"要求微网集群，场景一的 zone 是热力站服务区——两者分区逻辑有本质差异

**分析**：OPTICS 自动分区（PLANNED §2.1）仅用空间坐标聚类。但微网集群（场景二的多建筑共享热泵站）和集中管网 zone（场景一的热力站辐射区）的分区目标不同：

- 集中管网 zone：空间邻近性主导——热力站位置 + 输配半径 → 自然形成服务区边界
- 微网集群：负荷时序互补性主导——哪些建筑的负荷峰谷互补，共享同一热泵站可降低总装机

当前 OPTICS 统一使用空间聚类，未区分这两种逻辑。Marquant 2017 的 HI（均一性指数）+ 负荷规模联合权重（PLANNED §2.4）已为此提供基础，但尚未为场景二做专门适配。

**方案**：`forge/classification.py` 新增 `classify_microgrid_clusters()`（~40 行，Sprint 5），特征向量 = 空间坐标 + 归一化日负荷曲线（或 HI），聚类目标从"空间紧凑"切换为"负荷互补"。集中管网分区仍用纯空间 OPTICS。调用侧通过 scenario type 自动选择分区策略。

### 5B.7 地源热泵——中国低碳社区核心热源补充（2026-06-30）

**赛题要求**：场景二（中小城市清洁替代）和场景三（南方新建）均以分布式热泵为主要候选技术路径。赛题 §3 明确要求模型覆盖"高/中/低品位梯级利用"。

**分析**：当前热源目录（8 类）包含 `air_source_hp` 和 `water_source_hp`，但缺失 `ground_source_hp`（GSHP）。文献检索确认 GSHP 是中国新建低碳社区中使用最广泛的可再生热泵：

- Cheng et al. (2020, *Applied Energy*, 91 引)：同里新能源小镇（苏州）和通州副行政中心（北京）均以地源热泵 + CHP + 光伏 + 储热为核心技术组合
- Li et al. (2023, *Applied Energy*, 35 引)：北京社区 IES 双层优化案例，GSHP 为供热主力
- 中国绿色建筑评价标准（GB/T 50378-2019）将地源热泵列为可再生能源利用的推荐技术

推导文档 [B1-heat-pump-cop.md](docs/derivations/physics/B1-heat-pump-cop.md) 已包含 GSHP 的 COP 模型（Staffell et al. 2012, `COP = 8.77 − 0.150 ΔT + 0.000734 ΔT²`），CABR 平台 `mteng_params.json` 已给出 GSHP 默认 COP = 4.0。物理模型和参数均已有推导和来源依据，仅需将其暴露为可选热源类型。

GSHP 的物理特性区别于 ASHP 和 WSHP：
- COP 高且稳定（地下恒温 10–15 °C 全年），不像 ASHP 在 −15 °C 时 COP 可 <2.0
- 不需水体（不同于 WSHP），但需钻孔场地——适用条件介于 ASHP（无 siting 约束）与 WSHP（需 `water_source_available`）之间
- 场景二（中小城市，有土地可用）和场景三（南方新建，零基建）是其最优适用场景；场景一（既有城区，钻孔空间受限）退化为次要选项

**方案**：

| 层 | 文件 | 变更 | 行数 | Sprint |
|----|------|------|------|--------|
| config/ | `contracts/scenario.py` | `SourceParams.source_type` 枚举新增 `"ground_source_hp"` 字面量；`SitingConstraints` 已有 `borehole_available`（当前仅用于 BTES），无需新增字段——GSHP 复用此门控 | ~3 | 3 |
| physics/ | `heat_source.py` | 新增 `GroundSourceHP(HeatSource)` 子类：`grade="medium"`，`source_type="new"`，`efficiency()` 返回 COP = f(T_ground, T_supply)，T_ground 取 12°C 常数（10 m 以下全年恒温层），COP 二次回归系数从 [B1](docs/derivations/physics/B1-heat-pump-cop.md) 读取；`max_load()` 无环境温度折减（地下恒温，Bischi 2014 折减不适用） | ~30 | 3 |
| optimization/ | `constraints/_siting.py` | GSHP 的 siting 门控复用 `borehole_available` 字段——若 `False` 则容量上限设零（逻辑与 WSHP 复用 `water_source_available` 同构），零额外代码 | 0 | — |
| config/ | `techno_economic.json` | 新增 GSHP 默认技术经济参数：capex ~800 CNY/kW（垂直埋管，含钻孔），寿命 20a，维护 2% | ~5 | 3 |
| tests/ | `tests/test_physics/test_heat_source.py` | GSHP COP 计算测试（2 个工况点 × 手算值验证） | ~15 | 3 |

**外部文献对齐**：
- Fu et al. (2021, *Energy*, 77 引)：低碳 DH 2025 路线中热泵定位为热电解耦工具——GSHP 的稳定 COP 使其优于 ASHP 作为调峰手段
- Cheng et al. (2020)：同里和通州案例的 GSHP 容量均 >10 MW——在中国低碳社区实证中，GSHP 的装机规模远超 ASHP
- 引用此两篇可作为架构新增 GSHP 的文献依据——不是"我们觉得应该加"，而是"中国已建成的低碳社区选了它，我们的模型必须覆盖以对接实证"

**总计**：~53 行 Python + ~5 行 JSON，零 LP 代码修改，零破坏性变更。

---

## 6. 实现清单（按模块）

汇总以上各项的 Python 实现量，按模块和 Sprint 编排。

### 6.1 physics/

| 模块 | 功能 | 行数 | Sprint |
|------|------|------|--------|
| `distribution.py` | `suggest_substation_location()` — MST 根节点枚举 | ~60 | 3 |
| `distribution.py` | `_pipe_length_euclidean()` / `_pipe_length_osm()` | ~40 | 3 |
| `distribution.py` | 未指定根时自动调用建议 + `substation_candidates` 衔接 | ~20 | 3 |
| `network.py` | `PipeDef.transport_delay_h` + 时滞约束工厂 | ~20 | 3 |
| `heat_source.py` | `GroundSourceHP` 子类——COP = f(T_ground, T_supply)，零环境温度折减（§5B.7） | ~30 | 3 |

### 6.2 optimization/

| 模块 | 功能 | 行数 | Sprint |
|------|------|------|--------|
| `constraints.py` | 泵功耗进入电平衡 (C11) | ~15 | 3–4 |
| `constraints.py` | 峰值负荷独立约束（极寒日显式化） | ~10 | 2 |
| `constraints.py` | 热源启停/最小运行时间软约束 | ~30 | 3 |
| `constraints.py` | 生物质供应约束——年度总量上限 + 月度可用性系数（场景二，§5B.4） | ~10 | 3 |
| `_base_model.py` | CHP 最低出力约束——must_run 热源 `x_out[i,t] >= min_load[i]`（场景一，§6.4c O8） | ~5 | 3 |
| `_base_model.py` | CHP 热电耦合——创建 `x_chp_elec` 变量 + 附加 ConvexHull + 激活约束工厂（场景一，§6.4c O9） | ~30 | 3 |
| `constraints/_siting.py` | GSHP siting 门控——复用 `borehole_available`（与 BTES 同字段，零代码增量，§5B.7） | 0 | 3 |
| `adaptive_piecewise.py` | 自适应分段断点细化 | ~50 | 5 |
| `warmstart.py` | 热启动 MLP（归档 INSIGHTS §1 已详述） | ~300 | 5 |

### 6.3 analysis/

| 模块 | 功能 | 行数 | Sprint |
|------|------|------|--------|
| `metrics.py` | `aggregation_error_audit()` — 聚合误差审计 | ~80 | 5 |
| `metrics.py` | `homogeneity_index()` — 均一性指数 | ~40 | 4 |
| `comfort_quality.py` | 舒适满意度 / 温度波动 / 超调频次 | ~30 | 4 |
| `spatial_efficiency.py` | 管网密度 / 加权输配半径 / 输配热损比（§5B.2） | ~30 | 4 |
| `demand_flexibility.py` | 需求侧灵活性利用率——预加热幅度与时段占比（§5B.5） | ~20 | 4 |
| `pareto.py` | `merge_pareto_frontiers()` — 跨变体全局 Pareto 聚合 + 技术路线标签（§5B.1） | ~30 | 4–5 |
| `explain.py` | 决策解释层——dual value → 工程语言 | ~100 | 5 |
| `storage_bound.py` | GSM 储能下限分析 | ~150 | 5 |
| `economics.py` | `decompose_marginal_price()` — LMP 三分量 | ~50 | 5 |
| `partitioning.py` | Leiden 社区检测 + 复合边权重 | ~60 | 5 |
| `sensitivity.py` | 模型误差鲁棒性（负荷 ±10% 扰动） | ~20 | 5 |

### 6.4 data/

| 模块 | 功能 | 行数 | Sprint |
|------|------|------|--------|
| `clustering.py` | `suggest_zone_partitioning()` — OPTICS 自动分区 | ~200 | 5 |
| `clustering.py` | `density_coefficient()` — 建筑密度系数 | ~30 | 4 |

#### 6.4.1 实现审查缺口（2026-06-20 审查，来源：[specs/2026-06-19-data-design.md](docs/superpowers/specs/2026-06-19-data-design.md)）

以下为 data/ 设计规格 v1.1 与实际实现的差异项，需在后续 Sprint 修复。

| # | 项 | 严重性 | 说明 | Sprint |
|---|------|--------|------|--------|
| D1 | **`load_weather()` 未实现** | 高 | 规格 §2 定义 `load_weather(lat, lon, year, ...)` 为 Open-Meteo 获取 + 文件缓存入口。`_season_date_range()` 辅助函数已就绪，但函数本身不存在，`__init__.py` 未导出。当前 `weather.py` 仅含纯计算（辐照度模型 + 度时数），无外部数据获取能力。实现：~40 行 Python | 3 |
| D2 | **`HybridDemandSource.__init__` 签名不匹配** | 中 | 规格：`(file_path: str, prior: BuildingParams)`；实际：`(file_path: str, prior_type: str = "residential_heavy")`。实现通过字符串键从 `ARCHETYPES` 查找先验，而非接受 `BuildingParams` 对象。需决定：是否将 `prior_type: str` 作为最终设计并回写规格，或改为接受 `BuildingParams` | 3 |
| D3 | **`demand_source.py` 测试覆盖率 28%** | 中 | 仅测试了 `DemandSource`（ABC）和 `PhysicsDemandSource`（3 个测试）。`HistoricalDemandSource.get_demand()` 和 `HybridDemandSource.get_demand()` 路径完全未覆盖。补齐 ~5 个测试可将 data/ 总体覆盖率从 82.8% 推至 ≥85% 目标 | 3 |
| D4 | **`calibration.py:21` 多余 `type: ignore`** | 低 | `# type: ignore[import-untyped]` 针对 `scipy.optimize.lsq_linear`，但该符号可能已有 stub。mypy 报告 `Unused "type: ignore" comment`。一行删除 | 3 |

#### 6.4.2 外部统计数据库（新增 2026-07-15，见 DECISIONS.md D55）

composer 单点注入的两个 SQLite 后端，builder 脚本可重放，.db 用 LFS 跟踪。

| # | 项 | 状态 | 说明 |
|---|------|------|------|
| DB1 | **`data/processed/buildingdata-xauat.db`** | ✅ 已建 | 西建大 1045 站气象/气候区/典型年，schema: `stations` + `missing_endpoints`，脚本 `scripts/build-db-xauat.py` |
| DB2 | **`data/processed/statistical-data-cnki.db`** | ✅ 已建 | CNKI 105 年度指标 / 378 地域 / 175101 行，schema: `databases / indicators (P0–R) / regions (level) / obs_values` + `v_values` / `v_coverage` 视图，脚本 `scripts/build-db-cnki.py` |
| DB3 | **`data/processed/README.md` 两库合一文档** | ✅ 已建 | schema、查询示例、口径与限制、composer 对接说明 |
| DB4 | **CLAUDE.md / DOCMAP.md / DECISIONS.md 更新** | ✅ 已并入 D55 | 数据源与存储章节、D55 决策记录、DOCMAP 数据章节 |

查询入口：`v_values` 视图（db/db_name/indicator/unit/priority/region/region_level/year/value 全连接），composer 按 `ref/survey/cnki-database/COMPOSER-FIELDS-TO-USE.md` 的 P0–R 优先级选用。

**data/ 整体覆盖率**：82.8%（64 测试全部通过，385 语句中 319 覆盖）。低于规格 §9 的 85% 目标，缺口集中于 `demand_source.py`（28%, 55/76 语句未覆盖）。

### 6.4b forge/ — 离散决策引擎

forge/ 设计规格（[specs/2026-06-19-forge-design.md](docs/superpowers/specs/2026-06-19-forge-design.md) v1.0）10 个模块全部实现，80 测试全部通过，总体覆盖率 91.6%（超过 85% 目标）。以下为审查发现的偏差项。

| # | 项 | 严重性 | 说明 | Sprint |
|---|------|--------|------|--------|
| F1 | **`pipe_sizing.py` 签名缺 `config`/`input` 参数** | 高 | 规格：`(pipes: list[PipeDef], config: Config, input: ModelInput, solve_fn, build_investment_fn, diameter_options)`；实际：`(pipes: list, solve_fn, build_investment_fn, diameter_options)`。缺失 `config` 和 `input`——当前从管长自行估算流量，无法利用预计算的 `ModelInput` 做精确管径比选 | 3 |
| F2 | **OSM 道路最短路径未实现** | 高 | `topology_candidate.py` `road_graph` 参数已定义但未使用——当前始终 fallback 到欧氏距离 × 1.3；`_gis_filter_water()` 为 stub（始终返回 True） | 3 |
| F3 | **`diagnostics.py` `audit_aggregation_error()` 签名偏差** | 中 | 规格：`(config: Config, input: ModelInput, solve_fn: Callable, n_typical_days_list)`；实际：`(input=None, solve_fn=None, n_typical_days_list=None)`。缺失 `config`，`solve_fn` 变为可选（None 时 fallback 到启发式代理 `_heuristic_cost()`），规格未定义此降级行为 | 3 |
| F4 | **`siting_substation.py` `BuildingCluster` 类型缺失** | 中 | 规格要求 `clusters: list[BuildingCluster]`, `candidates: list[str]`（必选）；实际使用内部 `_Building` TypedDict，`candidates` 变为可选。`BuildingCluster` 类型未在代码库中定义 | 3 |
| F5 | **mypy 类型问题（4 项）** | 低 | `topology_candidate.py:168` 冗余 `or` 条件（左侧永假——可能为 `osmnx` 条件导入 bug）；`topology_candidate.py:80` `osmnx` 条件导入 mypy 不可见；`siting_substation.py:123,129` `dijkstra` 重载匹配 + `int` 类型赋值；`__init__.py:28` `select_typical_days` 未显式导出致 `attr-defined` | 3 |

**forge/ 整体覆盖率**：91.6%（80 测试全部通过，526 语句中 482 覆盖）。ruff lint 零警告。

### 6.4c optimization/ — 连续优化引擎

optimization/ 设计规格（[specs/2026-06-19-optimization-design.md](docs/superpowers/specs/2026-06-19-optimization-design.md) v1.3）核心模块全部实现，59 测试全部通过，总体覆盖率 86.7%（超过 85% 目标）。以下为审查发现的偏差项。

| # | 项 | 严重性 | 说明 | Sprint |
|---|------|--------|------|--------|
| O1 | **`solve_with_hydraulic_feedback()` 未实现** | 高 | 规格 §6 列在 `solver.py` 公共 API 中，作为 generator yield 中间状态驱动前端动画（Sprint 4）。当前 `solver.py` 无此函数。水力-热力收敛可视化依赖此项 | 4 |
| O2 | **C8 `_tree.py` 为 stub** | 中 | 17 行，主体委托 `model._distribution_tree.add_to_model(model)`。等待 `physics/distribution.py` 完成后填充实际树流约束逻辑（规格预期 ~35 行） | 4 |
| O3 | **C9 `_capture.py` 为 stub** | 中 | 15 行，主体委托 `model._capture_unit.add_to_model(model)`。等待 `physics/capture_unit.py` 完成后填充实际碳捕集约束逻辑（规格预期 ~30 行） | 5 |
| O4 | **`_carbon_capture.py` 为 stub** | 中 | 14 行，主体 `pass`。规格预期 ~35 行含 CO₂ 价格/运输/封存成本。Sprint 5 占位 | 5 |
| O5 | **`pareto.py` union 类型潜在 bug** | 中 | `SolveResult.objective` 为 `float \| None`，`filter_pareto_set()` 中 `<=`/`>=` 比较触发 mypy 错误——若 objective 为 None 则运行时排序崩溃 | 3 |
| O6 | **`compute_gap()` 排放缺口未计算** | 低 | `benchmarks.py` 中 `emission_gap_pct` 硬编码 0.0，注释 "Emission gap not computed in this version" | 3 |
| O7 | **5 个 Sprint 5–6 模块按计划未实现** | 信息 | `warmstart.py`、`hypergraph.py`、`coupling.py`、`capture_subproblem.py`、`tces_subproblem.py`——规格标注 Sprint 5–6，非偏差 | 5–6 |
| O8 | **CHP 最低出力约束未接入** | 高 | `_base_model.py` 中 `x_out` 变量为 `NonNegativeReals`，未对各热源设置 `min_load` 下限。场景一（北方改造）CHP 因电力义务必须运行，LP 可将其调度至零出力——物理上不可行。`CoalCHP.min_load()` 已返回 40% 额定出力，`source_type="must_run"` 已标记，仅缺 `_base_model.py` 中 ~5 行：遍历 `must_run` 热源 → 对 `x_out[i,t]` 设 `lb=min_load[i]` | 3 |
| O9 | **CHP 热电耦合（convex_hull）未接入** | 高 | `convex_hull` 约束工厂已完整实现（`_piecewise.py:103–119`），`CoalCHP.feasible_region()` 返回背压-抽凝梯形可行域（`physics/heat_source.py:196–227`），C11 电平衡约束工厂已实现但 `x_chp_elec` 变量从未创建。需在 `_base_model.py` 中：(a) 创建 `x_chp_elec[i,t]` 变量；(b) 将 `ConvexHull` 对象附加到模型；(c) 将 `"convex_hull"` 加入约束激活列表。~30 行。激活后 CHP 热出力将受电力义务下限约束——背压线 `P_e ≤ α·P_h` 反向给出 `P_h ≥ P_e/α`，场景一边际成本为零的 CHP 基荷热将自然涌现 | 3 |

**optimization/ 整体覆盖率**：86.7%（59 测试全部通过，667 语句中 578 覆盖）。ruff lint 零警告。mypy 错误集中于 Pyomo 无 stub（非逻辑缺陷）。

### 6.4d api/ + frontend/ — HTTP 层 + 展示层

api/ + frontend/ 设计规格（[specs/2026-06-19-api-frontend-design.md](docs/superpowers/specs/2026-06-19-api-frontend-design.md) v1.1）审查。

#### api/ 状态

全部 10 个端点已实现，全部 9 个 Pydantic schema 已定义。API 测试文件缺失（`tests/test_api_optimize.py` 不存在）。ruff: 21 个问题（N806 变量命名 10 个、B905 zip strict 4 个、F841 未使用变量 1 个等——均为 [optimize.py](thermanexus/api/routes/optimize.py) 中的代码风格问题）。

| # | 项 | 严重性 | 说明 | Sprint |
|---|------|--------|------|--------|
| A1 | **API 集成测试缺失** | 高 | 规格要求 `httpx` 集成测试（每端点 200/404/超时、YAML 往返、OptimizeResult schema 校验）。`tests/test_api_optimize.py`、`tests/test_api_pareto.py` 不存在 | 3 |
| A2 | **`POST /llm/chat` 为占位** | 中 | 端点结构正确，但返回固定响应而非实际 LLM API 代理。Sprint 4–5 | 4–5 |
| A3 | **响应信封未实现** | 低 | CLAUDE.md 约定 `{status, data}` 信封，实际使用 FastAPI 原生 Pydantic 响应（更 idiomatic）。`ErrorResponse` schema 已定义但从未使用 | — |
| A4 | **ruff lint 21 问题** | 低 | N806 变量命名（T_mean, GHI 等应 snake_case）、B905 zip strict、F841 未使用变量——均集中在 `routes/optimize.py` 的合成气象数据辅助函数 | 3 |

#### frontend/ 状态

`tsc --noEmit` 零错误。所有页面已超出 skeleton 状态，9 个图表组件全部实现，NetworkEditor+FlowAnimation 提前完成。Sprint 4–5 组件（GISMapView、LLM 三个组件）和 lib 文件（llm.ts、scenario-tools.ts）按计划缺失。

| # | 项 | 严重性 | 说明 | Sprint |
|---|------|--------|------|--------|
| F1 | **`GISMapView.tsx` 缺失** | 中 | 规格 §5 Sprint 4，MapLibre GL JS 地图组件。依赖坐标数据，当前无坐标场景回退 NetworkEditor | 4 |
| F2 | **LLM 组件全部缺失** | 中 | `LLMChat.tsx`、`LLMSettings.tsx`、`LLMDiff.tsx`——规格标注 Sprint 4–5。依赖 `lib/llm.ts` 和 `lib/scenario-tools.ts`（也缺失） | 4–5 |
| F3 | **`lib/llm.ts` 缺失** | 中 | LLM function calling loop——Sprint 4–5。CLAUDE.md 已记录预期签名 | 4–5 |
| F4 | **`lib/scenario-tools.ts` 缺失** | 中 | 12 写工具 + 5 读工具——Sprint 4–5。CLAUDE.md 已记录预期签名 | 4–5 |
| F5 | **`noUncheckedIndexedAccess` 未启用** | 低 | `tsconfig.json` 中 `strict: true` 但不含此标志。代码已防御性使用 optional chaining 和 `??`，实际行为符合预期 | 3 |
| F6 | **ONNX 模型文件缺失** | 低 | `public/` 目录为空——`lib/onnx.ts` 引用的 `load_forecast.onnx`、`mpc_policy.onnx` 未放入 | 4 |

### 6.4e control/ — MPC + 神经网络

control/ 设计规格（[specs/2026-06-19-control-design.md](docs/superpowers/specs/2026-06-19-control-design.md) v1.0）全部 5 个模块已实现。33 测试通过 + 7 skip（ONNX 模型缺失）。总体覆盖率 63.8%（低于 80% 目标——因训练函数为 stub，ONNX 推理路径不可达）。

| # | 项 | 严重性 | 说明 | Sprint |
|---|------|--------|------|--------|
| C1 | **`train_tft()` 为 `NotImplementedError` stub** | 高 | `forecast.py`——TFT 架构定义 + 训练循环 + ONNX 导出全部缺失。规格预期 ~250 行含完整训练管线。`LoadForecasterTFT` 推理已实现但无 ONNX 模型可加载 | 4 |
| C2 | **`train_mpc_policy()` 为 `NotImplementedError` stub** | 高 | `train.py`——ResMLP 架构定义 + MPC LP 数据生成 + 训练循环 + ONNX 导出全部缺失。规格预期 ~200 行。`MPCPolicy` 推理已实现但无 ONNX 模型可加载 | 4 |
| C3 | **ONNX 模型文件缺失** | 高 | `models/load_forecast.onnx`、`models/mpc_policy.onnx` 不存在——`models/` 目录不存在。C1/C2 的阻塞后果：所有 ONNX 推理路径和 NN mode 均无法运行，MPC 仅 LP mode 可用 | 4 |
| C4 | **`projection.py` 约束不完整** | 中 | 仅实现了热平衡约束（C2），C3（储热动态）和 C7（舒适约束）以 TODO 占位。规格要求三个约束全部激活 | 4 |
| C5 | **`_build_mpc_lp()` 非显式方法** | 低 | 规格在 MPCController 上定义了 `_build_mpc_lp()` 方法，实际代码在 `_step_lp()` 中内联调用 `_build_base_model()`。功能等价 | — |
| C6 | **`_update_building_state()` 内联 1R1C** | 低 | CLAUDE.md 声称使用 `physics.Building1R1C`，实际为独立的前向欧拉实现。功能等价但不复用 physics/ 已验证模型 | 3 |

**control/ 总体覆盖率**：63.8%（157/246 语句）。缺口集中于 ONNX 依赖路径——训练 stub → 无模型文件 → 推理路径（NN mode、预测、策略网络）全部不可达。

### 6.5 scripts/

| 脚本 | 功能 | 行数 | Sprint |
|------|------|------|--------|
| `peak_design_baseline.py` | 传统峰值设计法 baseline 对比 | ~50 | 5 |
| `cop_comparison.py` | 恒定 COP vs SOS2 COP 差异量化 | ~100 | 5 |
| `empirical_gap.py` | MILP-LP 紧性验证 | ~200 | 5 |
| `admm_self_check.py` | ADMM 分解 vs 全系统 LP 精度 | ~100 | 5 |
| `technology_screening.py` | 离散-连续双层筛选编排——变体生成 + 逐变体 LP + 全局 Pareto 聚合（§5B.1） | ~100 | 4–5 |

---

## 7. 前端实现清单

| 组件 | 功能 | 行数 | Sprint |
|------|------|------|--------|
| 候选根节点排名面板 | 展示 top 3 + 手动切换 + 对比触发 | ~80 | 4 |
| GIS 叠图标记 | 推荐根节点地图标记 + 候选着色 | ~50 | 4 |
| 自动分区建议界面 | OPTICS 结果渲染 + 手动调整 + 确认 | ~100 | 5 |
| HI 热力图 | 对角 = zone 内部, 非对角 = zone 对互联后 | ~60 | 4 |
| 密度热力图 | GIS 叠图, 高密度区 → 高 DH 适宜性 | ~40 | 4 |
| 管段 tooltip | hover 显示 HI 变化 + 负荷规模增量 | ~30 | 5 |

---

---


## 8. INSIGHTS.md 审查补充实现项

原 §8.1–§8.3 的详细实现规格已吸收至 [architecture-overall.md](docs/design/architecture-overall.md) 和 [归档 INSIGHTS §8](docs/archived/insights-archive-20260731.md)。汇总见表 §9。

---
## 9. 实现清单更新（§6–§7 补充）

以下在 §6 和 §7 已有清单基础上新增。

### 9.1 physics/ 补充

| 模块 | 功能 | 行数 | Sprint | 出处 |
|------|------|------|--------|------|
| `network.py` | 管段热惰性——长输管线 RC 递推（方案 B） | ~40 | 4 | §8.1.7 |
| `building.py` | 1R1C 朝向分解——太阳得热分向计算 | ~30 | 3 | §8.1.6 |

### 9.2 optimization/ 补充

| 模块 | 功能 | 行数 | Sprint | 出处 |
|------|------|------|--------|------|
| `objectives.py` | `dispatch_variation_penalty` 可选参数 | ~20 | 3 | §8.1.1 |
| `constraints.py` | `HeatSource.max_load(T_ambient)` 环境温度修正 | ~5 | 3 | §8.1.2 |
| `coupling.py` | 通用块坐标下降框架 | ~80 | 5–6 | §8.2.5 |
| `capture_subproblem.py` | 碳捕集子 LP——Gauss-Seidel 热-电-碳分解 | ~60 | 5–6 | §8.2.5 |
| `tces_subproblem.py` | TCES 子 LP——品位-储热双层分解 | ~60 | 5–6 | §8.2.5 |
| `solver.py` | `solve_with_hydraulic_feedback()` 包装器 | ~60 | 4 | §8.2.2 |

### 9.3 analysis/ 补充

| 模块 | 功能 | 行数 | Sprint | 出处 |
|------|------|------|--------|------|
| `exergy.py` | 㶲效率分解（按品位/技术/时段） | ~100 | 4 | §8.1.4 |
| `capture.py` | 边际减排成本曲线 + 热回收贡献 + 碳价盈亏平衡 | ~120 | 5 | §8.2.6 |
| `exergy_storage.py` | 品位-时间图谱 + TCES 调度代价 + 高品位利用 | ~120 | 5 | §8.2.6 |
| `coupling_diagnostics.py` | 耦合诊断：迭代轨迹 + λ_grade(t) + 强度系数 | ~70 | 5–6 | §8.2.5 |

### 9.4 data/ 补充

| 模块 | 功能 | 行数 | Sprint | 状态 |
|------|------|------|--------|------|
| `calibration.py` | 建筑参数最小二乘标定 | ~60 → 实际 138 | 3 | ✅ 已完成（Sprint 2） |
| `weather.py` | 平面辐照度计算——朝向分解依赖 | ~40 → 实际并入 weather.py 313 行 | 3 | ✅ 已完成（Sprint 2） |
| `weather.py` | `load_weather()` — Open-Meteo 获取 + 文件缓存 | ~40 | 3 | 🔲 未实现（见 §6.4.1 D1） |
| `demand_source.py` | `HistoricalDemandSource` + `HybridDemandSource` 测试补齐 | ~5 测试 | 3 | 🔲 覆盖率 28%（见 §6.4.1 D3） |

### 9.5 config/ 补充

| 模块 | 功能 | 行数 | Sprint | 出处 |
|------|------|------|--------|------|
| `models.py` | `EconomicParams.electricity_price_profile` | ~10 | 2 | §8.1.3 |
| `models.py` | `BuildingParams` 朝向字段（10 个可选） | ~20 | 3 | §8.1.6 |

### 9.6 forge/ 补充

forge/ 10 个模块全部实现（~1,663 行，80 测试，91.6% 覆盖）。以下为审查发现的待修复项。

| 模块 | 功能 | 行数 | Sprint | 状态 |
|------|------|------|--------|------|
| `topology.py` | Steiner MILP 源多样性约束——关键 zone 冗余 | ~80 | 5 | 🔲 未实现（PLANNED §8.2.3） |
| `pipe_sizing.py` | 补全 `config`/`input` 参数——接受预计算 ModelInput | ~20 | 3 | 🔲 签名偏差（见 §6.4b F1） |
| `topology_candidate.py` | OSM 道路最短路径 + `_gis_filter_water()` 实现 | ~50 | 3 | 🔲 stub（见 §6.4b F2） |
| `diagnostics.py` | 补回 `config` 参数 + `solve_fn` 必选化 | ~10 | 3 | 🔲 签名偏差（见 §6.4b F3） |
| `siting_substation.py` | 定义 `BuildingCluster` 类型，`candidates` 改必选 | ~10 | 3 | 🔲 类型偏差（见 §6.4b F4） |
| `classification.py` | `classify_microgrid_clusters()` — 负荷时序互补性聚类（场景二微网分区，§5B.6） | ~40 | 5 | 🔲 新增 |

### 9.7 前端补充

| 组件 | 功能 | 行数 | Sprint | 出处 |
|------|------|------|--------|------|
| `GISMapView.tsx` | MapLibre GL JS GIS 地图叠加层 | ~250 | 4 | §8.2.4 |
| `NetworkEditor.tsx` 扩展 | 水力约束违规红色脉冲动画 + 收敛绿色 | ~120 | 4 | §8.2.2 |
| `scenario-tools.ts` 扩展 | 5 个优化结果读工具 | ~200 | 4 | §8.2.1 |

### 9.8 排期调整

| 项目 | 原 Sprint | 新 Sprint | 出处 |
|------|----------|----------|------|
| `scripts/cop_comparison.py` | 5 | 2–3 | §8.1.8 |

---

### 9.9 汇总

| 类别 | 项数 | Python 行数 | TypeScript 行数 | Sprint 分布 |
|------|------|------------|----------------|------------|
| 易实现项 (§8.1) | 8 | ~365 | 0 | Sprint 2–4 |
| 应实现项 (§8.2) | 6 | ~530 | ~570 | Sprint 4–6 |
| 报告级 (§8.3) | 1 | 0 | 0 | — |
| 赛题对齐补充 (§5B) | 6 | ~230 | 0 | Sprint 3–5 |
| **合计** | **21** | **~1125** | **~570** | Sprint 2–6 |

所有新增项均不改 LP 结构，零破坏性变更。

---

*PLANNED · 版本 3.6 · 2026-06-24 · 新增 §5B 赛题对齐缺口分析（6 项）+ 对应实现条目*
