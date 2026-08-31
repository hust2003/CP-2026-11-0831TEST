# INSIGHTS — 赛题洞察、开放缺口与决策索引

> 2026-07-31 重构：原 1901 行研究日志（2026-06-12 ~ 07-15）已整体归档至
> [docs/archived/insights-archive-20260731.md](docs/archived/insights-archive-20260731.md)。
> 本文档只保留**当前仍然有效**的洞察、**尚未关闭**的缺口与**决策去向**索引：
> - "为什么这么设计" → [DECISIONS.md](DECISIONS.md)（D1–D56）
> - "当前实现状态" → HANDOFF.md（未追踪）+ 各包 `CLAUDE.md`
> - "报告怎么论证" → [docs/design/report-strategy.md](docs/design/report-strategy.md)

## 1. 赛题三维协同与架构对照（2026-07-31 快照）

| 维度 | 赛题要求 | 当前架构落点 | 状态 |
|---|---|---|---|
| **时** | 全供暖季协调大网迟滞 / 微网灵活 / 用户波动 | 投资 LP（典型日）→ 运行 LP（3624h 逐时）→ MPC（48h 窗口，P90 鲁棒） | ✅ 闭环 |
| **空** | GIS 布局优化与输配半径 | forge（Delaunay+GIS 候选 + Steiner MILP + siting）+ C10 选址 + C17 既有管网输送 | ✅ 闭环 |
| **质** | 品位梯级利用、最大化㶲效率 | C6 供温可行域 + C12 高品位门控 + C14 温度梯级 + C16 温度匹配；后处理 `analysis/exergy.py` | 🟨 约束层完整；㶲效率已实现但未接 API/前端 |

评分标准逐项映射见 [README.md](README.md)（约束体系/求解规模）与
[report-strategy.md](docs/design/report-strategy.md)（论证策略）。

## 2. 开放缺口与状态

> 状态：🟥 未实现 · 🟨 部分实现 · ⚪ 有意不做（边界）。
> 数据与演示路径（P0）见 HANDOFF.md，其余多数已在 PLANNED.md 或推导 TOC 登记。

### 2.1 数据与演示路径（P0）

| 缺口 | 状态 | 说明 / 去向 |
|---|---|---|
| 演示场景缺利旧字段（substations / existing_sources / distance / pipe_unit_cost） | 🟨 | C16–C18 与 reuse 评分在演示路径上休眠；HANDOFF P0 |
| 三场景投资 LP 本机不可行（无网 → 合成天气回退） | 🟨 | pre-existing；需有网环境复核（e2e 以 skip 记录） |

### 2.2 模型与链路（P1–P2）

| 缺口 | 状态 | 说明 / 去向 |
|---|---|---|
| N-1 事故工况保证率校核（CJJ/T 34-2022 §5.0.7, §7.1） | 🟥 | 标准最大缺口；运行 LP 后最不利 N-1 后处理校核（~50 行） |
| 管网传输延迟 / 热惰性进 LP | 🟨 | `physics/network.py` 已建模字段（D32），约束工厂未消费 |
| 水力在线 SOS2 压损约束 | 🟨 | velocity 软约束反馈环已有；完整压损线性化未做（HANDOFF P2 #15） |
| 长输管线回温 ≤40°C（CJJ §4.2.3） | 🟥 | 回温已是逐时变量 `x_return_temp`（25–60°C，_base_model.py）；≤40°C 长输约束未进 LP（physics/network 仅后检查标记） |
| 多工况水力校核（CHP / 热泵满出力分别核算） | 🟥 | 现仅全季平均校核一次 |
| 绝对压力 / 水压图校核 | 🟥 | 高差场景（重庆/鹤岗）需隔压站标注（§2.0.15） |
| 补水热负荷 | 🟥 | 2% 补水 ≈ 9.3 MW 量级；C2 线性项（~15 行） |
| 标准管径 Pydantic validator | 🟨 | `forge/pipe_sizing.py` 枚举已覆盖；`PipeDef` 校验未加 |
| 储热容量空间上限（PTES 土地 / BTES 钻孔 / ATES 含水层） | 🟥 | 现仅二值门控；PLANNED §5.1 |
| 建筑年代分层 | 🟨 | 仿真侧已有：`contracts/sim_spec.py` `THERMAL_MASS_BY_ERA` + era（forge/scenario_builder 消费）；physics/data 优化路径未消费（B2） |
| 管道保温老化 | 🟥 | k 0.03→0.05–0.08 W/(m·K)，管损低估 2–3×（B1） |
| 多污染物排放 | 🟥 | 仅 CO₂；SO₂/NOx/PM2.5 与排污权价未建模（B4） |
| 用户可靠性分级 | 🟥 | 医院/养老院/学校需求不同；L1 区域 20°C 下限（B5） |
| 极端时段注入典型日集 | 🟥 | k-medoids 排斥极端日；现仅独立峰值约束（B7） |
| 朝向分解推导（A5）与在线标定推导（D5） | 🟥 | 推导未写（TOC 🔲） |
| 㶲效率 / 敏感性分析接入 API 与前端 | 🟨 | `analysis/exergy.py`、`sensitivity.py` 已实现；接线未做 |
| 不可行 LP 优雅处理 | 🟥 | appsi_highs 对不可行 LP 抛 RuntimeError，"infeasible" 分支不可达 |
| 泵功耗进入电平衡（PLANNED §4 #4） | 🟥 | 泵功耗仅在水力校验报告（physics/network + api/hydraulic）；未进 C11 电平衡/目标 |
| 耦合分解模块（coupling / capture_subproblem / tces_subproblem，PLANNED §9.2） | 🟥 | 优化侧分解未做；分析侧 exergy_storage / coupling_diagnostics / capture 已有 |
| `scripts/admm_self_check.py`（PLANNED §6.5） | 🟥 | 不存在 |

### 2.3 已决策为"不做 / 边界"（不重开）

- **管径连续优化**：非凸（Δp ∝ 1/D⁵）；固定管径 + 离散枚举是工程师标准做法（推导 D3）。
- **显式需求响应模型**：C7 舒适带内温度漂移即隐式 DR；灵活性包络（B6）为可选后处理。
- **5GDHC**：三场景评估后不引入（D54）；场景三报告可作备选拓扑论述；DW 分解 / 影子价格要素可复用。
- **DHW 生活热水**：中国集中供热不供 DHW（Zhang et al. 2016; Su et al. 2018），供温曲线无 60°C 下限。
- **随机价格模型**：参数扫描（sensitivity.py）比随机优化更可解释、可操作。
- **卫星数据 / 代理模型加速（B8/B9）**：仅作报告"数据增强 / 可扩展性"论述。
- **设备退化曲线**：寿命折减 + 敏感性维度即可，退化不确定性大于效应本身。

## 3. 已解决的关键洞察（历史 → 现状）

| 历史洞察 | 现状 |
|---|---|
| 逐时电价缺口 | ✅ `electricity_price_profile` 已实现（contracts/scenario.py） |
| 利旧三匹配（时间 / 空间 / 温度） | ✅ reuse 四维评分 + C16/C17/C18 约束 |
| 大温差换热（太原 1.3–1.5） | ✅ `SubstationDef.deltaTRatio`（C18） |
| 城市场景差异化 | ✅ C15 `city_mode`（northern_large / northern_small / southern_new） |
| "温度对口，梯级利用" | ✅ C14 cascade + 推导 07 |
| CHP 最低出力 / 热电耦合 | ✅ O8/O9（`_chp.py` / `_chp_coupling.py`） |
| NN 训练可行性与特征工程决策 | ✅ TFT / ResMLP 已实装（specs/2026-07-21） |
| 供热品质后处理 | ✅ `analysis/quality.py`（comfort 指标） |
| 频域分析定位 | ✅ 决策：频域 = 特征工程子项（归档 §15.10） |
| 供热韧性三机制 | ✅ 已并入 report-strategy §7.6 叙事 |
| 保留骨干管网设计哲学 | ✅ 既有管段不可删 + 既有热源保有量下限 + 增量优化（C1/C17） |

## 4. 报告素材与答辩要点（归档 §7 / §16 摘要）

- **课题组特等奖资产**（华科 CCUS 作品，同课题组）：LCA 流程（openLCA + Ecoinvent）、工程经济公式体系、求解器交叉验证作为"第三方检测"等价物、章节小结惯例——细节见归档 §7。
- **碳价阈值叙事**：ε-约束 Pareto 每个拐点对应一个碳价阈值（如 CC 捕集平衡价 ~180–280 CNY/t）——把技术决策浓缩为可传播的一句话。
- **梯度边界叙事**：Pareto 两端不可行点定义可行域边界，比只展示最优前沿更诚实。
- **框架化定位**（16.3 仍为开放项，~2 人天）：显式 plugin registry、CLI（composer 已有）、扩展指南与框架品牌文档——直接回应"代码质量与可移植性"10 分。

## 5. 文档索引（"这件事去哪找"）

| 主题 | 位置 |
|---|---|
| 决策记录 | [DECISIONS.md](DECISIONS.md)（D1–D56） |
| 报告策略 / 叙事 | [docs/design/report-strategy.md](docs/design/report-strategy.md) |
| 赛题原文 + 演讲 | [ref/topic/](ref/topic/)、[ref/lecture/](ref/lecture/) |
| 推导总目 | [docs/derivations/TOC.md](docs/derivations/TOC.md)（64 ✅ + 10 🔲） |
| 缺口专题文献 | [ref/literature/gap-literature/](ref/literature/gap-literature/) |
| 会议纪要 | [docs/meetings/](docs/meetings/) |
| 历史研究日志（全文） | [docs/archived/insights-archive-20260731.md](docs/archived/insights-archive-20260731.md) |
