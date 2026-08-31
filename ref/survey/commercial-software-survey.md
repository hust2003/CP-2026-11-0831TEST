# 商业软件调研 — 供热系统优化与仿真工具

**调研日期**: 2026-07-10
**背景**: ThermaNexus 面向供热格局变革的城镇供热源荷匹配与规划寻优模型构建，需调研现有商业/开源工具的建模方法、功能、UI/UX 设计，作为架构设计参考。

## 工具概览

| 工具 | 类型 | 核心用途 | 求解范式 | 开态 | 与 ThermaNexus 关系 |
|------|------|---------|---------|------|-------------------|
| energyPRO | 商业 | 投资+运行多能优化 | MILP | 闭源 | **最相关**: 双层优化逻辑 |
| nPro | 商业 | 区域能源早期规划 | AI+仿真 | 付费+免费版 | **UI/UX 参考**: Web 端设计 |
| Termis (Danfoss) | 商业 | 热网水力建模仿真 | 热-水力耦合 | 闭源 | **运行对标**: FTO 对应 MPC |
| Balmorel | 开源 | 电力+供热联合规划 | LP(MILP) | GAMS 开源 | **算法对标**: LP 建模+模块化 |
| EnergyPLAN | 免费 | 国家/区域能源情景 | 确定性逐时仿真 | 免费 | **场景分析参考** |
| TRNSYS | 商业 | 组件级瞬态物理仿真 | 正向仿真+外部优化 | 闭源 | **thermasim 验证基准** |
| INDIGO | 开源 | 区域供冷规划设计 | oemof+Python | 开源 | GUI 布局参考 |

---

## 1. energyPRO (EMD International, 丹麦)

**网址**: https://www.emd-international.com
**版本**: v5.0 (2025)
**许可**: 商业，可申请教学许可

### 建模范式

MILP 求解器驱动，分模块覆盖全生命周期：

| 模块 | 功能 |
|------|------|
| DESIGN | 投资分析与系统定容 |
| OPERATION | 短期生产优化调度（日前市场/mFRR/aFRR，15min 分辨率）|
| COMPARE | 多场景对比评估 |
| REGION | 区域多厂协同 |

### 关键技术特性

- 多能源载体耦合（电/热/氢/CO₂）
- 热泵性能曲线导入（用户自定义或厂商数据）
- 不确定性分析集成（SimLAB）
- 热电联产可行域建模
- 储热动态约束
- 2025 年新增：工业过程热集成工具包（RAPIDH 项目）

### 运行优化案例

丹麦案例：多市场联合优化（日前+mFRR+aFRR），收益从 -260 万 DKK 提升至 +750 万 DKK。

### 对 ThermaNexus 参考价值

- **投资-运行双层优化**是你们架构的直接参照
- 多能耦合的技术组合枚举逻辑
- 商业级输入-输出范式

---

## 2. nPro (nPro Energy, 德国 / RWTH Aachen)

**网址**: https://www.npro.energy
**版本**: v4.5 (2026-06)
**许可**: 付费+免费在线版

### 建模范式

Web 端早期规划设计工具，面向 1–1500 栋建筑规模。AI 辅助优化器从百万级组合中秒级寻优。

### 关键技术特性

**需求侧**：逐时负荷生成（空间供暖/DHW/空间供冷/工艺供冷/电力/电动出行），各建筑类型差异化，支持多国多样性系数标准（TU Dresden, VDI 2072, DIN 1988-300, DS 439 等）。

**管网**：星形拓扑（无环网），自动管径选型，层流/湍流压力损耗计算（Colebrook），相对 ENERPIPE 和 druckverlust.de 偏差 < 5%。

**5GDHC**：双向流建模，地埋管长周期仿真（50 年），分散式热泵 COP 特性曲线，同时供暖/供冷平衡效应。

**经济性**：折现现金流法，NPV/IRR/回收期/LCOH，非线性成本曲线，补贴率配置（含德国 BEW 资助），CO₂ 价格轨迹（定值/线性/指数/自定义）。

**GIS**：OpenStreetMap 导入、GeoJSON 导入、DXF/PDF/PNG/GeoJSON/Excel 导出。

### UI/UX 特征

- 11 语言支持
- 团队协作与共享
- 建筑与管线筛选过滤
- 大区（≤1500 栋）性能优化
- 一键多方案对比

### 局限

- 不支持环状管网的瞬态热力-水力耦合计算
- 仅适用于早期规划阶段

### 对 ThermaNexus 参考价值

- **Web 端 UI/UX 范式**：对 Next.js 前端直接可借鉴
- 逐时需求生成方法
- 管径自动选型+压力计算实现路径

---

## 3. Termis / Leanheat Network (Danfoss, 丹麦/法国)

**网址**: https://www.danfoss.com (Leanheat Network)
**许可**: 商业，需授权

### 建模范式

热力-水力耦合仿真引擎，>30 年迭代，服务 500+ 城市。稳态+动态仿真，自动耦合水力与热力求解。

### 核心技术模块

**仿真**：
- 双管传热模型（供回水管间热影响）
- SCADA 实时数据驱动
- 气象预报集成（DMI 丹麦气象数据）
- PRESS 负荷预测模块

**优化附加模块**：
- **FTO (Flow Temperature Optimization)**：自动优化热源供水温度设定值，考虑时延、热堆积、热损，最小化运行成本
- **RTO (Return Temperature Optimization)**：利用智能电表数据识别回水冷却不足的用户，降低热损和水泵能耗

**规划**：
- 总体规划、可行性研究、管网设计、改造规划
- "What-if" 情景分析（阀门操作、水泵/机组启停、供水变化）

### 计算输出量

流量/流向、供回水压力、供回水和土壤温度、热损、水泵扬程与功率、管线负荷与压损梯度、流速、用户冷却效率 (ΔT)、CapEx/OpEx 估算。

### UI/UX 特征

- GIS 底图热力图（压力/温度/流量/热损）
- 管线纵断面压力-温度剖面
- 时间序列叠加对比
- 多角色协作（Master/Operator/Viewer）

### 对 ThermaNexus 参考价值

- 热力-水力耦合物理建模方法
- FTO 与你们 MPC 模块直接对应
- GIS + 实时数据可视化的 UI 范式

---

## 4. Balmorel (DTU, 丹麦 — 开源)

**网址**: https://github.com/balmorelcommunity/Balmorel
**关键文献**: Wiese et al. (2018), "The Balmorel open source energy system model," *Energy Strategy Reviews*, 20, 26–34.

### 建模范式

纯 LP (CPLEX 求解)，可选 MILP 扩展。目标函数为社会福利最大化（消费者效用 - 生产者成本）。2001 年至今，ISC 许可证。

### 与 ThermaNexus 设计决策的一致性

- **纯 LP 主模型 + 可选 MILP 扩展**，与你们 "Pure LP with piecewise linearization" 决策一致
- **CHP 可行域建模**：电-热比约束，直接参考其数学表述
- **模块化扩展**：12+ add-on，包括 heattrans（热网传输）、Fjernvarme（热网内生扩展）、combtech（多燃料锅炉），模块化组合方式与你们的 13 shared constraint factories 设计类似
- **储热动态约束**：充放热平衡与容量限制

### 局限

- 需要 GAMS 许可（唯一非开源依赖）
- 无热网温度/时延建模
- 确定性模型（无随机优化）
- 完全竞争/完全预见假设

### 对 ThermaNexus 参考价值

- LP 建模方法论的首要文献来源
- CHP 可行域与热网传输的数学表述
- 模块化约束体系设计范式

---

## 5. EnergyPLAN (Aalborg University, 丹麦 — 免费)

**网址**: https://energyplan.eu
**文献**: 315+ 篇同行评审论文引用

### 建模范式

确定性输入-输出模型，逐时 (8760h) 仿真整个能源系统，秒级出结果。三类 DH 组 (DH1/DH2/DH3)，各含独立热损率。

### 关键技术特性

**CHP 调度**（三种策略）：
1. 热需求跟随
2. 预设高电价时段
3. 能效优先平衡

**部门耦合**：
- 压缩式/吸收式热泵
- 低温地热接入
- 光热 + 储热
- 电解制氢废热回收（50–80°C → 4GDH）
- 电锅炉 + 尖峰锅炉

**调度优先级**（内生优先列表）：
1. 必用可再生能源（风电、光伏、径流）
2. 工业余热 + 垃圾焚烧
3. 热泵（电力富余时段优先）
4. CHP 机组（热储能调峰）
5. 电解制氢（电力过剩场景）
6. 储能充放
7. 尖峰锅炉/电锅炉（最后手段）
8. 弃电或 CHP→锅炉替代

### UI/UX

桌面端应用，输入-输出结构清晰，适合情景分析。免费，可实际运行体验交互。

### 对 ThermaNexus 参考价值

- 场景分析的输入-输出设计范式
- heat roadmap 类情景对比展示
- 免费可用，可实测交互流程

---

## 6. TRNSYS (TESS/Transsolar/CSTB)

**网址**: https://trnsys.de
**版本**: v18 (2017)
**许可**: 商业 (~$5,000–10,000)，可申请教学许可

### 建模范式

**组件级瞬态物理仿真引擎**，非优化工具。基于 Fortran 子程序 (Type)，用户通过 Simulation Studio 图形界面连线组态。标准库 ~150 Type，TESS 库 ~500 Type。

### 与 ThermaNexus 架构的根本差异

| | TRNSYS | ThermaNexus |
|---|---|---|
| 核心目的 | 瞬态物理仿真 | 投资规划 + 运行优化 |
| 求解方向 | 正向仿真 | 反向优化 |
| 优化能力 | 无内置，需 Python/MATLAB/GenOpt 耦合 | LP + NN 原生 |
| 网络规模 | 单栋~区域级 | 城市级 |

### 与 thermasim 的角色对比

TRNSYS 在架构中与 `thermasim` 同角色（physics engine），但不可替换：

1. **比赛规则**：要求可运行源代码包，商业许可排他
2. **速度**：TRNSYS 一次仿真数秒~数分钟，嵌入优化循环（数百~数千次调用）将使求解从秒级膨胀到小时级
3. **精度-规模错配**：投资 LP 需要凸化、简化技术表征（SOS2），不需要 TRNSYS 的 1°C 精度

### 对 ThermaNexus 的合理用途

作为 `thermasim` 的**离线标定与验证基准**：

```
开发阶段: TRNSYS 详细模型 → 生成参考数据 → 标定 thermasim 简化模型 → 验证误差 < 5%
运行阶段: thermanexus (优化器) → HTTP → thermasim (轻量 engine) → < 50ms/次
```

### 关键组件参考

| 类别 | 代表 Type |
|------|----------|
| 多区建筑热模型 | Type 56（TRNBuild 3D 几何建模） |
| 水-水热泵 | Type 927 |
| 分层储热 | Type 4 / Type 534 |
| 气象数据 | Type 15（TMY2/TMY3/EPW） |
| 地埋管换热 | Type 557（DST 模型） |

### 2024–2025 趋势

- TRNSYS + Python/MATLAB 联合仿真成为标准模式
- 2024 年丹麦案例：TRNSYS+MATLAB 联合仿真将热成本降低 27%
- pytrnsys 开源框架在研

---

## 7. INDIGO (EU H2020, 2020 结题 — 开源)

**网址**: https://github.com (开源)
**项目**: Horizon 2020 GA No. 696098，协调方 IK4-TEKNIKER/VEOLIA

### 核心工具

1. **IndPT 规划工具**：基于 oemof + Python，GUI 含五个标签（Analysis / GIS Tool / Parameters / Results / Sensitivity Analysis）
2. **热-流体动力模型库**：组件级精细物理模型

### 功能覆盖

- 全链能源系统模型（资源→供能→供冷→输配→消费）
- LCA 环境影响评价
- 敏感度分析
- 储冷容量估算

### 局限

- 聚焦供冷（虽经供暖验证），锅炉/CHP 建模弱
- 项目已结题，活跃维护不确定

### 对 ThermaNexus 参考价值

- oemof+Python 架构佐证你们的技术栈选择
- GUI Tab 布局设计（五标签）

---

## 推荐调研优先级

结合比赛三大考核维度：

| 考核维度 | 优先调研 | 重点提取 |
|---------|---------|---------|
| 源-网-荷-储全环节建模 (50分) | energyPRO, Balmorel | 投资-运行双层 LP 决策变量设计、CHP 约束、储热方程 |
| 算法寻优与多尺度耦合 (25分) | Termis FTO/RTO, energyPRO | 多目标协同方法、城市-区域-用户三级聚合策略 |
| 可视化与分析深度 (15分) | nPro, Termis | GIS 热力图、能流桑基图、方案对比仪表盘、逐时供需匹配 |

### 获取可行性

| 工具 | 获取方式 |
|------|---------|
| EnergyPLAN | 免费下载 |
| Balmorel | GitHub 开源 |
| nPro | 免费在线版可用 |
| TRNSYS | 可申请教学许可 |
| energyPRO | 可申请教学许可 |
| Termis | 仅商业授权（文档和截图公开可得） |
| INDIGO | GitHub 开源 |

---

## 关键文献

1. Wiese et al. (2018). "The Balmorel open source energy system model." *Energy Strategy Reviews*, 20, 26–34.
2. Kuntuarova et al. (2024). "Design and simulation of district heating networks: A review of modeling approaches and tools." *Energy*, 305.
3. Höffner & Glombik (2024). "Energy system planning and analysis software — A comprehensive meta-review with special attention to urban energy systems and district heating." *Energy*, 307.
4. Lund et al. (2021). "EnergyPLAN — Advanced Energy Systems Analysis Computer Model." *Energy*, 155, 526–537.
5. Elomari et al. (2025). "A hybrid data-driven co-simulation framework integrating Python with TRNSYS." *Journal of Building Engineering*, 104.
6. Anania et al. (2025). "Thermal-hydraulic modelling of a flexible substation layout." *Energy*, 328.

---

## 补充：供热管网拓扑优化前沿方法

以下方法不在传统"商业软件"范畴内，属于 2023–2026 年学术前沿，对 ThermaNexus 的拓扑优化模块 (forge/) 有直接参考价值：

### PCST (Price-Collecting Steiner Tree) — 毫秒级城市管网设计

**来源**: Kuper et al. (2025), *Energy* 333, 137223

Goemans-Williamson 原始-对偶近似算法。边权重 = 管段投资成本，顶点权重 = 连接该建筑的热力收益。自然回答"哪些建筑值得连接"——低热密度边远建筑可能被放弃。城市级（~11,600 消费者）计算耗时毫秒级，最优性间隙 ~5%，速度优势 1,000–10,000 倍于 MILP。

**对 ThermaNexus**: forge/topology.py 的 Steiner MILP 可被 PCST 替代或作为初始解种子。~5% 间隙远小于负荷预测误差——"更快但近似"优于"更准确但不可解"。

### 多周期拓扑优化 → 环网自然涌现

**来源**: Wack et al. (2024), *Applied Energy* 367, 123380

当从最不利单工况切换到多周期优化（覆盖全年运行变化），最优拓扑**自发从分离的枝状网合并为统一的环状网**——不需要人为预设"环网更优"。合并后余热利用率 +42.8%，总成本 -17.9%，N-1 故障备用容量成本仅 +3.1%。

**方法论含义**: 环网不是工程师拍脑袋决定的——它是多工况下经济优化的涌现属性。对答辩叙事极有价值："我们的优化器不在枝状和环状之间二选一——它从全年多工况数据中自然推演出最优拓扑结构。"

### 密度法+伴随法拓扑优化 — 多项式标度

**来源**: Wack et al. (2023), *Energy* 278, 127977; Blommaert et al. (2020), *Applied Energy* 280, 116025

管段 0/1 存在性松弛为连续密度变量 ρ∈[0,1]，SIMP 惩罚迫使收敛到 0/1。伴随法计算梯度——计算量不随管段数增长。600 户规模：MINLP ~29h → 密度法 ~35 min。

**对 ThermaNexus**: 若未来扩展到 building 级（~100–10,000 节点），密度法是唯一已知的多项式标度方法。短期可作为 forge/ 的验证工具——密度法的"软"拓扑与 MILP 的"硬"拓扑交叉校验。

### OTS (最优拓扑切换) — 阀门动态切换重构运行网

**来源**: 电力系统 OTS 文献 (Hedman et al.; Fisher et al.)

已建环路段通过阀门动态切换，正常工况径向运行，高峰/故障时打开环路利用冗余。**DH 领域零已发表文献**。对 ThermaNexus：一级环路段加 binary 阀门开度变量 → 运营 LP 的 OTS 约束，~30 行 Python。阀门比新增管段便宜得多——在不增加投资的前提下提升 N-1 安全水平。

### 可靠性段阀门分隔设计

**来源**: Mao et al. (2020), *Sustainable Cities and Society* 63, 102463

用阀门将管网划分为可靠性段——段内故障只影响该段用户。枝状网上游段分配更多热负荷但更少故障倾向组件。对 ThermaNexus：在 forge/ 最优拓扑上叠加阀门分段作为后处理步骤。
