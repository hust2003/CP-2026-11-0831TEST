# 推导体系扩展计划

> 2026-06-16 · 基于 architecture-overall.md §7 和 INSIGHTS.md 的缺口分析

## 1. 背景

现有 27 份推导（9 algorithm + 18 physics）覆盖了 11 项关键设计决策中的 6 项（§7.1–§7.5、§7.10）。5 项决策缺少推导支撑，4 项跨学科模块需要方法论文档。此外，部分设计论证（需求端抽象、空间选址等）本质上是架构推理而非物理/算法推导——需要新的文档类别承载。

## 2. 新增目录结构

```
docs/derivations/
├── algorithm/          ← 已有 (01–09)，新增 10–11
├── physics/            ← 已有 (A1–H1, 18 份)，新增 A3
├── architecture/       ← 新建——设计论证与架构推理
│   ├── README.md
│   ├── D1-demand-source-abstraction.md
│   ├── D2-unified-siting-constraints.md
│   └── D3-pipe-diameter-fixed-parameter.md
├── reference/          ← 已有 (references.md)
└── cross-disciplinary/  ← 新建——跨学科模块方法论
    ├── README.md
    ├── X1-gsm-storage-lower-bound.md
    ├── X2-lmp-three-component-decomposition.md
    ├── X3-milp-lp-tightness-empirical.md
    ├── X4-optics-clustering-hi-leiden.md  ← +2026-06-17 已完成
    └── X5-verhelst-cop-empirical-validation.md  ← +2026-06-17 新建（Sprint 2-3 验证，提前于一般跨学科文档）
```

### 2.1 architecture/ 定位与模板

**定位**：设计论证——回答"为什么选择这个设计"，非"这个物理如何转化为 LP"。

**与 algorithm/ 的区别**：algorithm 证明算法性质（误差界、收敛性、可行性），architecture 证明设计选择的合理性（为什么这个抽象不妨碍正确性、为什么替代方案被拒绝）。

**模板**（5 节，比物理推导精简——无 §2 第一性原理推导、无 §5 LP 接口）：

```
# Dn — 中文标题

> 与架构决策的对应关系（architecture-overall.md §X.Y）

## 1. 设计背景与问题
（200–400 字。该设计要解决什么建模问题、在 DH 全链条中的位置）

## 2. 候选方案与评估
（300–500 字。2–4 个候选方案，每个的优劣，被拒原因）

## 3. 所选方案的形式化论证
（核心节，400–800 字。对选定设计的正确性/完备性/鲁棒性证明）

## 4. 接口契约与实现约束
（200–400 字。该设计对实现的具体要求——哪些类/函数/配置字段受其约束）

## 5. 参考与交叉引用
（相关 architecture 决策、algorithm/physics 推导、外部文献）
```

### 2.2 cross-disciplinary/ 定位与模板

**定位**：跨学科模块的方法论文档——对已有成熟方法（GSM 储能下界、LMP 分解等）的工程适配，非原创推导。更接近于"教科书公式→工程 LP 变量"的翻译笔记。

**模板**（5 节）：

```
# Xn — 中文标题

> 原始出处与在 ThermaNexus 中的用途

## 1. 方法论背景
（原始文献、核心定理、适用前提）

## 2. 公式翻译——从原文献到 ThermaNexus 变量
（核心节。逐方程映射：原文献符号 → ThermaNexus Pyomo Var/Param）

## 3. 实现要点
（数值稳定性、边界处理、与现有模块的接合点）

## 4. 验证策略
（如何确认翻译正确——与原始文献的数值对照或退化案例测试）

## 5. 参考
```

## 3. 新增推导清单

### 3.1 algorithm/ — 算法推导（2 份）

| # | 文件 | 标题 | 核心内容 | 对应架构决策 | 依赖 | 优先级 |
|---|------|------|---------|-------------|------|--------|
| 10 | `10-gis-pipe-candidate-generation.md` | GIS 驱动候选管段生成 | Delaunay 三角化 → 路网/河流过滤 → 路径长度计算 → 候选集稀疏性证明（1.5–3 边/zone）→ 与全连接图完备性比较 | §7.8 | C1 (管段热损), H1 (管段造价) | **高** |
| 11 | `11-multi-paradigm-topology.md` | 多范式拓扑——共享碳预算的多图 LP | 多图 LP 分解结构、碳预算全局耦合约束、独立图可分离性证明、楼宇热泵退化案例 | §7.11 | 02 (ε-约束), 03 (两阶段分解) | **高** |

### 3.2 physics/ — 物理推导（1 份）

| # | 文件 | 标题 | 核心内容 | 对应架构决策 | 依赖 | 优先级 |
|---|------|------|---------|-------------|------|--------|
| A3 | `A3-building-prosumer-reverse-flow.md` | 建筑热产消者——反向潮流的物理可行性与 LP 兼容性 | 移除 max(·,0) 钳位后：(a) LP 不变性证明（负 demand 不破坏凸性），(b) 反向流下管段热损/压损公式的适用性，(c) 产消者边界条件（何时建筑由消费转为生产） | §7.9 | A1 (1R1C), C4 (分布树) | **中** |

### 3.3 architecture/ — 设计论证（3 份）

| # | 文件 | 标题 | 核心论证 | 对应架构决策 | 优先级 |
|---|------|------|---------|-------------|--------|
| D1 | `D1-demand-source-abstraction.md` | 需求端抽象——三源统一接口 | Physical vs Historical vs Hybrid 的权衡；为什么调度侧保持 LP-only 而非数据驱动；`DemandSource` ABC 接口设计的完备性论证 | §7.6 | **中** |
| D2 | `D2-unified-siting-constraints.md` | 统一空间选址约束——配置驱动 vs 代码驱动 | 集中式 `SitingConstraints` per zone vs 分布式 per-technology 约束；可扩展性证明（新增约束零 LP 代码变更）；GIS 层→siting 键的映射逻辑 | §7.7 | **中** |
| D3 | `D3-pipe-diameter-fixed-parameter.md` | 管径固定参数——工程折中论证 | 为什么管径不作为 LP 连续变量（Δp ∝ 1/D⁵ 非凸）；离散候选集替代方案；在北方改造（骨干管网固定）和南方新建（预设候选管径）两个场景下的适用性边界 | INSIGHTS §5 | **低** |

### 3.4 cross-disciplinary/ — 跨学科方法论（3 份）

| # | 文件 | 标题 | 原始出处 | 核心翻译 | 优先级 |
|---|------|------|---------|---------|--------|
| X1 | `X1-gsm-storage-lower-bound.md` | GSM 储能下界分析 | Graves & Willems (2000) *J. Dynamic Systems, Measurement, and Control* | GSM 多储罐下界→ThermaNexus 单区多储热类型的聚合下界 | **低** (Sprint 5) |
| X2 | `X2-lmp-decomposition.md` | 节点边际热价三分量分解 | Schweppe et al. (1988) *Spot Pricing of Electricity* §6–7；Wirtz (2023) DH 适配 | LMP 三分量（边际能源/拥塞/损耗）→ ThermaNexus 管网 dual variables 的后处理分解 | **低** (Sprint 5) |
| X3 | `X3-milp-lp-tightness.md` | MILP-LP 紧性实证验证方法论 | —（原创方法论） | 降阶场景 (2 zones × 4 sources × 24h) MILP 全枚举 vs LP 最优解——gap 量化、紧性条件推导 | **低** (Sprint 5) |

## 4. 执行计划

### 4.1 第一批（高优先级，2 份）

**10-gis-pipe-candidate-generation.md** + **11-multi-paradigm-topology.md**

- 直接支撑架构决策 §7.8 和 §7.11
- 对南方新建场景有直接工程影响
- 无硬依赖（仅引用已有推导 C1/H1/02/03 的结果）
- 可并行起草
- 预计工作量：每份 ~2h (Explore agent 搜索 → 主 agent 撰写)

### 4.2 第二批（中优先级，2 份）

**A3-building-prosumer-reverse-flow.md** + **D1-demand-source-abstraction.md**

- A3 支撑 §7.9（4GDH 定位），物理推导，~500 行
- D1 支撑 §7.6，设计论证，~400 行
- 可并行起草
- 预计工作量：每份 ~1.5h

### 4.3 第三批（中低优先级，2 份）

**D2-unified-siting-constraints.md** + **D3-pipe-diameter-fixed-parameter.md**

- D2 支撑 §7.7
- D3 支撑 INSIGHTS §5 设计缺口
- 可并行起草
- 预计工作量：每份 ~1h

### 4.4 第四批（低优先级，3 份，Sprint 5）

**X1 + X2 + X3** — 跨学科模块方法论

**前置条件**（与其他批次不同——先实现后写文档）：
- X1 需要投资 LP 真实输出：储热容量 + 全年 SOC 时序 + `analysis/storage_bound.py` stub
- X2 需要运行 LP 真实 dual values + 管段拥塞信号 + `analysis/economics.py` `decompose_marginal_price()` stub
- X3 需要降阶场景 MILP 全枚举 vs LP 对比数据 + `scripts/empirical_gap.py` stub

**推荐工作流**：跑完整 LP → Jupyter notebook 手工逐方程翻译验证 → 整理为 X1–X3 文档。每份 ~1 h。

详见 `docs/derivations/cross-disciplinary/README.md` §执行顺序与前置依赖。

## 5. 命名约定

- **algorithm/**：两位数字前缀（01–11），按创建顺序，不按依赖顺序
- **physics/**：字母前缀（A 建筑、B 热源、C 管网、D 储热、E 㶲分析、F 气象、G 碳捕集、H 经济），字母后数字为批次内编号
- **architecture/**：D 前缀（D = Design rationale），数字按创建顺序
- **cross-disciplinary/**：X 前缀（X = Cross-disciplinary），数字按创建顺序

## 6. 共享上下文更新

新增推导涉及以下共享上下文变更：

| 文件 | 新增内容 |
|------|---------|
| `_shared/cross-cutting.md` | 碳预算全局约束符号（用于 11 多范式拓扑） |
| `_shared/network-transport.md` | GIS 候选管段生成参数（Delaunay 半径阈值、道路缓冲区宽度、最小管段长度） |

## 7. 验收标准

每份新推导完成时检查：

- [ ] 结构完整（architecture: 5 节; cross-disciplinary: 5 节），无 TBD/TODO
- [ ] 交叉引用路径含子目录（`algorithm/`、`physics/`、`architecture/`、`cross-disciplinary/`）
- [ ] 引用键与 `references.md` 一致（新引用需追加到 references.md）
- [ ] LP 接口（若有）表述为具体 Pyomo 约束形式
- [ ] 术语符合编写约定（供暖曲线、余热、分段线性化）

## 8. 与现有文档体系的关系

```
architecture-overall.md §7 (关键设计决策)
    ├─ §7.1–7.5, 7.10  → existing algorithm/ + physics/  ✅
    ├─ §7.6            → architecture/D1 (需求端抽象)    🔲
    ├─ §7.7            → architecture/D2 (空间选址)      🔲
    ├─ §7.8            → algorithm/10 (GIS 管段)         🔲
    ├─ §7.9            → physics/A3 (热产消者)           🔲
    └─ §7.11           → algorithm/11 (多范式拓扑)       🔲

INSIGHTS.md §5 (设计缺口)
    ├─ 管段传输延迟      → (已在计划中，未分配推导号)
    ├─ 管径固定参数      → architecture/D3               🔲
    └─ 供热品质后处理    → (analysis/ 代码模块，无需推导)

architecture-overall.md §4.9 (跨学科模块)
    ├─ GSM 储能下界      → cross-disciplinary/X1         🔲
    ├─ LMP 三分量        → cross-disciplinary/X2         🔲
    └─ MILP-LP 紧性      → cross-disciplinary/X3         🔲
```

## 9. 暂不纳入推导的概念（设计选择，非数学缺口）

以下概念在 architecture-overall.md 或 INSIGHTS.md 中提及，但本质上是工程策略/设计选择，不适合推导形式——在架构文档中论证即可：

| 概念 | 原因 |
|------|------|
| 随机/鲁棒优化推迟至 MPC 层 | 策略选择，非数学缺口 |
| 设备退化—城市级规划的次要因素 | 量级论证已在 INSIGHTS §5，无需独立推导 |
| 能源价格不确定性—参数扫描优于随机模型 | 方法论偏好，已在 INSIGHTS §5 论证 |
| 供热品质后处理指标 | `analysis/comfort_quality.py` 代码逻辑，非推导 |
| 用户侧响应—隐式存在无显式模型 | 架构定位，已在 INSIGHTS §5 声明 |
| 模型外部验证—缺乏实测对比基准 | 验证策略，非推导 |

## 10. 总工作量估算

| 批次 | 文件数 | 预计工时 |
|------|--------|---------|
| 第一批（algorithm 10 + 11） | 2 | ~4h |
| 第二批（physics A3 + architecture D1） | 2 | ~3h |
| 第三批（architecture D2 + D3） | 2 | ~2h |
| 第四批（cross-disciplinary X1–X3） | 3 | ~3h |
| 共享上下文更新 | 2 | ~0.5h |
| references.md 追加 | — | ~0.5h |
| README 更新 | 3 | ~0.5h |
| **合计** | **11** | **~13.5h** |
