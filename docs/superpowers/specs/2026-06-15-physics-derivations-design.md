# 物理推导文档体系设计规格

> 2026-06-15 · 状态：已确认 · 下一阶段：writing-plans

## 1. 背景与范围

### 背景

`docs/derivations/` 下已有 9 份算法/方法论推导（01–09），覆盖分段线性化误差传播、Pareto 完备性、两阶段分解保真度、层级分解误差、热启动学习界、水力解耦误差、㶲级联涌现、建筑聚合线性性、MPC 递归可行性。9 份推导全部假设物理模型为给定——证明算法性质，不推导物理模型本身。

`thermanexus/physics/` 下除 `building.py`（384 行，1R1C 完整实现）和 `piecewise.py`（279 行，5 种分段线性化框架——无物理内容）外，其余模块均为骨架（总计 ~60 行 docstring）。物理参数分布于 CLAUDE.md 技术目录、场景 JSON、建筑原型定义和文献引用中，缺乏统一的第一性原理派生源。

### 目标

撰写 20 份物理推导文档，为所有物理子系统提供第一性原理建模依据。每份文档同时服务三重目的：

1. **竞赛报告附录**：每份推导的"支撑的声称"节可直接引用为报告附录章节
2. **模块实现接口合同**：每份推导的"LP 接口"节是物理模块和优化模块之间的契约
3. **参数取值溯源**：每份推导的"参数取值与依据"节记录所有物理参数的来源和有效范围

### 非目标

- 不覆盖已有算法推导 01–09 的内容（物理推导是补充，不是替代）
- 不包含数值实验验证（验证计划见 `derivations/README.md` 数值验证映射表）
- 不改变 `thermanexus/physics/` 代码（推导为代码提供依据，不修改代码）

## 2. 目录结构

```
docs/derivations/
├── 01-piecewise-error-propagation.md   ← 已有
├── 02-epsilon-constraint-pareto.md     ← 已有
├── ...                                 ← 已有
├── 09-mpc-recursive-feasibility.md     ← 已有
├── README.md                           ← 已有，需新增 physics/ 索引
└── physics/
    ├── README.md                       ← 物理推导索引
    ├── _shared/
    │   ├── supply-side.md              ← 热源公用符号、常数、引用
    │   ├── demand-side.md              ← 建筑+气象公用符号、常数、引用
    │   ├── network-transport.md        ← 管网公用符号、常数、引用
    │   ├── storage.md                  ← 储热公用符号、常数、引用
    │   └── cross-cutting.md            ← 㶲分析、碳捕集、管价的跨领域常数
    ├── A1-1r1c-building-model.md
    ├── A2-archetype-parameters.md
    ├── B1-heat-pump-cop.md
    ├── B2-chp-feasible-region.md
    ├── B3-solar-thermal-collector.md
    ├── B4-combustion-sources.md
    ├── B5-waste-heat-electric-boiler.md
    ├── C1-pipe-heat-loss.md
    ├── C2-pipe-pressure-loss.md
    ├── C3-network-hydraulics.md
    ├── C4-distribution-tree.md
    ├── D1-storage-energy-balance.md
    ├── D2-thermochemical-storage.md
    ├── E1-heating-curve.md
    ├── E2-exergy-fundamentals.md
    ├── F1-weather-data-model.md
    ├── G1-carbon-capture.md
    └── H1-pipe-cost-economics.md
```

## 3. 单份推导结构

每份物理推导按统一 7 节组织：

```
# 编号 — 中文标题

> 与 ThermaNexus 算法推导体系的关系，已有 01–09 中哪些关联本推导

## 1. 物理背景与建模目标
（200–400 字。子系统的物理角色、在 DH 全链条中的位置、建模要回答的具体问题）

## 2. 第一性原理方程推导
（核心节，800–2000 字。从基本物理定律出发的完整推导链，每步可追溯。关键方程编号，便于报告引用）

## 3. 参数取值与依据
（200–500 字。每个物理参数：符号、量值、单位、来源——GB 标准条款/文献 DOI/工程手册页码/实验数据）

## 4. 简化假设与有效范围
（200–400 字。被忽略效应的列表、忽略的量化判据、模型适用的工况边界。标注哪些边界可能被突破及突破后的后果）

## 5. LP 接口
（200–400 字。物理量→Pyomo Var/Param 映射、约束的数学形式、与 constraint factories 的对应关系。使队员可直接将推导翻译为代码）

## 6. 支撑的声称
（3–6 条。每条为一句可引用的陈述句，标注对应的竞赛评分标准编号。这些声称是报告附录的直接素材）

## 7. 参考文献
（5–15 篇。GB 标准、教材、期刊论文、工程手册。引用格式与 01–09 保持一致）
```

与算法推导 01–09 的结构差异：
- 物理推导新增 §3（参数依据）和 §4（有效范围）——这是物理建模特有的、团队并行开发必需的
- §2 替代了算法推导的"数学推导"——内容从证明变为第一性原理派生
- §5 替代了算法推导的"形式化结论/上界"——内容从数学上界变为代码接口

## 4. 共享上下文（5 份）

共享上下文不包含推导本身，仅提供跨文件公用的符号约定、物理常数、标准编号、文献键。

每份共享上下文 ~200–400 词，结构：符号表 → 常数表 → 标准/文献索引 → 标注约定。

| 文件 | 服务批次 | 内容 |
|------|---------|------|
| `_shared/supply-side.md` | B (B1–B5) | 水/蒸汽/烟气物性、燃烧化学计量常数、Carnot 因子公因式、热源温度分级阈值表、Staffell(2012) COP 回归系数 |
| `_shared/demand-side.md` | A (A1,A2) + F (F1) | 空气 ρcp=1.20 kJ/(m³·K)、ISO 13790 符号对应表、太阳常数 1367 W/m²、GB 55015/50189/50736 编号索引、6 种建筑原型参数快查表 |
| `_shared/network-transport.md` | C (C1–C4) | 管壁粗糙度 ε=0.1 mm、Darcy 摩擦因子量级表、供/回水设计温度(110/50°C)、树/环拓扑术语约定、CJJ/T 34 相关条款 |
| `_shared/storage.md` | D (D1,D2) | 水密度/比热温变表（50–110°C）、4 类储热自放热率/RTE/C-rate 汇总表、RTE 三分量分解约定（η_chg×η_sto×η_dis） |
| `_shared/cross-cutting.md` | E (E1,E2) + G (G1) + H (H1) | 㶲分析死态温度 T₀=273.15K、Carnot 因子表、MEA 吸收反应焓、管材单价数据源、贴现率约定 |

## 5. 20 项推导清单

### A. 建筑热物理（2 项）

| 编号 | 文件 | 核心推导内容 | 对应模块 |
|------|------|-------------|---------|
| A1 | `A1-1r1c-building-model.md` | 五分量热平衡第一性原理、围护结构+通风热损线性性、时间常数 τ 推导、稳态假设判据 τ≫1h、与 TRNSYS 详细模型的误差量级讨论 | `building.py` |
| A2 | `A2-archetype-parameters.md` | 6 种原型的 U/ACH/SHGC/热惰性从 GB 55015/50189/50736 的参数派生逻辑、典型构造层次对应 | `building.py` (ARCHETYPES) |

### B. 热源热力学（5 项）

| 编号 | 文件 | 核心推导内容 | 对应模块 |
|------|------|-------------|---------|
| B1 | `B1-heat-pump-cop.md` | 逆 Rankine 循环→Carnot COP→Lorenz COP→实际 COP、等熵效率物理来源、2D 网格值的数值计算、空气源 vs 水源 COP 差异的物理原因 | `heat_source.py`, `piecewise.py` |
| B2 | `B2-chp-feasible-region.md` | Rankine 循环抽汽热力学、背压式 vs 抽凝式、凸多边形顶点 α/β/P_e_max 从焓降和抽汽比推导 | `heat_source.py`, `piecewise.py` |
| B3 | `B3-solar-thermal-collector.md` | Hottel-Whillier-Bliss 方程、集热器效率曲线、入射角修正、冬季低 CF 量级估计、GHI→倾斜面辐照度 | `heat_source.py`, `weather.py` |
| B4 | `B4-combustion-sources.md` | 煤/气/生物质燃烧化学计量统一框架、η 曲线（含部分负荷衰减）、碳排放因子从燃料组分推导 | `heat_source.py` |
| B5 | `B5-waste-heat-electric-boiler.md` | 工业余热温度分级（高>300°C/中100–300°C/低<100°C）、换热器端差模型、工业排程约束；电锅炉 η≈0.99 与快速爬坡（无热惯性）物理 | `heat_source.py` |

### C. 管网热物理与水力（4 项）

| 编号 | 文件 | 核心推导内容 | 对应模块 |
|------|------|-------------|---------|
| C1 | `C1-pipe-heat-loss.md` | 柱坐标稳态导热→温度沿程指数衰减、k = UπD/(ṁcp) 推导、Taylor 展开展开截断误差、3/5 段选择准则 | `network.py`, `piecewise.py` |
| C2 | `C2-pipe-pressure-loss.md` | Darcy-Weisbach→ΔP∝ṁ²、Colebrook-White/Churchill 摩擦因子、SOS2 三段曲率误差、泵功公式推导 | `network.py`, `piecewise.py` |
| C3 | `C3-network-hydraulics.md` | 节点质量守恒+环路压力守恒 (Kirchhoff)、泵相似律 Q∝N, H∝N², P∝N³、树/环拓扑的水力区别、子树等效阻抗 | `network.py` |
| C4 | `C4-distribution-tree.md` | 树拓扑方向消去证明、父→子温度逐段衰减、叶节点容量约束的物理依据、子树独立可解性 | `distribution.py` |

### D. 储热热力学（2 项）

| 编号 | 文件 | 核心推导内容 | 对应模块 |
|------|------|-------------|---------|
| D1 | `D1-storage-energy-balance.md` | 显热储热能量方程、双节点分层模型的热层/冷层能量守恒、自放热率从罐体几何和保温推导、四类储热统一 RTE 分解框架 | `storage.py`, `piecewise.py` |
| D2 | `D2-thermochemical-storage.md` | Clausius-Clapeyron→充/放能温度阈值、反应焓、高品位充能约束的热力学依据 (MgO/Mg(OH)₂ 体系) | `storage.py` |

### E. 㶲分析与供温可行性（2 项）

| 编号 | 文件 | 核心推导内容 | 对应模块 |
|------|------|-------------|---------|
| E1 | `E1-heating-curve.md` | 散热器传热方程 Q=K·A·ΔT_m^n、质调节供温曲线 T_supply(t) = f(T_out(t))、n 参数物理来源与保守取值论证 (n=0.3 vs GB 标准 0.77)、回水温度曲线 | 约束 #6 |
| E2 | `E2-exergy-fundamentals.md` | 㶲 = Q·(1−T₀/T) 的热力学推导、混合㶲损、能量效率 vs 㶲效率的差异量级、三带概念框架的㶲学定位、吴仲华总能系统理论简述 | 约束 #6, 分析层 |

### F. 气象与边界条件（1 项）

| 编号 | 文件 | 核心推导内容 | 对应模块 |
|------|------|-------------|---------|
| F1 | `F1-weather-data-model.md` | 太阳赤纬/高度角/方位角、GHI→倾斜面辐照度 (Perez 1990)、地下温度年周期解析解 (热传导方程)、TMY 选取方法 (Finkelstein-Schafer) | `data/weather.py` |

### G. 碳捕集（1 项）

| 编号 | 文件 | 核心推导内容 | 对应模块 |
|------|------|-------------|---------|
| G1 | `G1-carbon-capture.md` | MEA 化学吸收反应焓 ~80 kJ/mol CO₂、再生热三分量 (显热+汽化热+反应焓)、Beiron(2023) 65% 热回收率的热力学依据、与 DH 回水温度的热集成条件 | `capture_unit.py` |

### H. 经济-物理交叉（1 项）

| 编号 | 文件 | 核心推导内容 | 对应模块 |
|------|------|-------------|---------|
| H1 | `H1-pipe-cost-economics.md` | 沟槽+回填固定成本 vs 管材∝D^1.3、凹成本函数的经济学来源、三段 SOS2 分界点 (20/80 MW → DN300/DN600 近似) 的成本数据推导 | `network.py`, `piecewise.py` |

## 6. 执行策略

**方案 B：按领域分批**。每批完成后主 agent 审阅对应共享文档，确保跨文件一致性后再启动下一批。

| 批次 | 组 | 并行项 | 审阅点 |
|------|-----|--------|--------|
| 1 | A 建筑 | A1, A2 | `_shared/demand-side.md` |
| 2 | B 热源 | B1–B5 | `_shared/supply-side.md` |
| 3 | C 管网 | C1–C4 | `_shared/network-transport.md` |
| 4 | D 储热 | D1, D2 | `_shared/storage.md` |
| 5 | E 㶲分析 | E1, E2 | `_shared/cross-cutting.md` |
| 6 | F/G/H | F1, G1, H1 | `_shared/cross-cutting.md` + `_shared/demand-side.md` |
| 7 | 审计 | 全量 20 份一致性 pass | — |

每批 subagent 使用 Explore agent 类型，输入包含：
1. 对应 `_shared/` 上下文文件
2. 单份推导的 7 节结构要求
3. 相关的 `thermanexus/physics/` 源代码
4. CLAUDE.md 中相关技术描述

## 7. 质量验收标准

每份推导完成后检查：
- [ ] 7 节结构完整，无 TBD/TODO 占位
- [ ] §2 推导链闭合——每一步从前一步可逻辑追溯
- [ ] §3 每个参数有来源（标准条款/文献 DOI/工程手册页码）
- [ ] §4 列出至少 2 条简化假设，每条附量化判据
- [ ] §5 LP 接口表述为具体 Pyomo 约束形式，队员可直接翻译
- [ ] §6 的声称与竞赛评分标准编号对应
- [ ] 引用键与 `ref/literature/analysis/05-report-citations.md` 一致
- [ ] 符号使用与同领域共享上下文一致

## 8. 与现有文档的关系

- **算法推导 01–09**：互补关系。物理推导派生模型方程，算法推导分析模型在优化中的性质
- **CLAUDE.md 技术目录**：物理推导是技术目录中参数值的溯源文档
- **`thermanexus/physics/` 代码**：物理推导是代码的依据文档，不修改代码
- **文献体系**：物理推导引用文献键与 `05-report-citations.md` 保持一致，新增引用需同步更新
