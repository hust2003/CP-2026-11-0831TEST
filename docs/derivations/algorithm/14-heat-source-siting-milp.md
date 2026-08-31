# 推导 14 — 热源站选址 MILP：zone 内多候选站址选择

> 对应架构模块：`thermanexus/forge/siting.py` · 热源站 MILP 方法 · architecture-overall.md §4.4.2

## 1. 问题的数学结构

### 1.1 问题陈述

给定 zone $z$ 内 $k_z$ 个候选热源站址（各站址有不同的管网接入成本、土地使用成本、冷却水可用性），需选择子集、分配热源技术类型、确定各站址容量——使 zone 年化总成本（站址开发 + 热源投资 + 运行）最小，且满足 zone 的总热需求。

此问题是 facility location 问题的变体——与推导 13（Steiner 拓扑选择）互补：推导 13 回答"管段建不建"，本推导回答"热源站建在哪"。

### 1.2 关键设计——zone 间解耦

关键观察：各 zone 的站址选择问题互不耦合——站址在 zone 内，zone 间热传输由 topology.py 管段优化决定。Z 个独立 MILP，可全并发——此分解策略是 §1.3 中"Z 个独立 MILP, 全并发 ~5 s"的关键。

### 1.3 符号定义

| 符号 | 含义 | 单位 |
|------|------|------|
| $z$ | zone 索引 | — |
| $k_z$ | zone $z$ 内候选站址数 (≤5) | — |
| $\mathcal{S}_z$ | 候选站址集, $\vert\mathcal{S}_z\vert = k_z$ | — |
| $\mathcal{T}$ | 热源技术集, $\vert\mathcal{T}\vert = 8$ | — |
| $F_{z,s}$ | 站址 $s$ 的固定开发成本（征地/场地准备/冷却水接入） | kCNY/y |
| $C_{z,s}^{\text{pipe}}$ | 站址 $s$ 到 zone 热力站的一次管网接入成本（管段长度 × 单位造价） | kCNY/y |
| $C_{t}^{\text{capex}}$ | 技术 $t$ 的单位容量投资年金 | kCNY/MW·y |
| $y_{s} \in \{0, 1\}$ | 站址 $s$ 是否启用 | — |
| $x_{s,t} \geq 0$ | 站址 $s$ 上技术 $t$ 的安装容量 | MW |
| $D_z$ | zone $z$ 的峰值热需求 | MW |

## 2. MILP 形式化

### 2.1 目标函数

$$\min \sum_{s \in \mathcal{S}_z} \left[ F_{z,s} \cdot y_s + \sum_{t \in \mathcal{T}} C_{t}^{\text{capex}} \cdot x_{s,t} + C_{z,s}^{\text{pipe}} \cdot y_s \right]$$

站址开发成本（$F_{z,s}$）和管网接入成本（$C_{z,s}^{\text{pipe}}$）仅在站址启用时发生。热源容量成本与安装容量成正比。

### 2.2 约束

**站址启用约束**：

$$x_{s,t} \leq M \cdot y_s \quad \forall s \in \mathcal{S}_z, t \in \mathcal{T}$$

仅当站址启用时方可安装容量。$M$ 为足够大的常数（取 $2 \cdot D_z$ 即安全）。

**每站址技术数量上限**（可选, 取决于空间约束）：

$$\sum_{t \in \mathcal{T}} \mathbf{1}[x_{s,t} > 0] \leq T_{\max} \quad \forall s \in \mathcal{S}_z$$

其中 $T_{\max} \leq 3$（单站址物理空间通常容纳 1–3 种技术）。此约束对 MILP 引入额外的二元变量（每技术 × 每站址的启用指示器）——若 $k_z \leq 5$ 和 $T_{\max} = 3$，新增二元变量 ≤15/zone，HiGHS 仍可解。

**站址数量上限**：

$$\sum_{s \in \mathcal{S}_z} y_s \leq S_{\max}$$

$S_{\max} \leq 3$——单 zone 通常 ≤3 个热源站。

**需求满足约束**：

$$\sum_{s \in \mathcal{S}_z} \sum_{t \in \mathcal{T}} \text{CF}_t \cdot x_{s,t} \geq D_z$$

其中 $\text{CF}_t$ 为技术 $t$ 的容量因子（冬季峰值时段的有效出力比）——太阳能集热 CF <0.1, CHP CF ~0.85。

**空间相容性约束**：

$$x_{s,t} = 0 \quad \text{若技术 $t$ 与站址 $s$ 不兼容}$$

不兼容条件：(a) 水源热泵无冷却水源（`water_source_available = false`），(b) 太阳能集热站址遮阴/用地不足，(c) 工业余热无可接入的工业源。

**冷却水约束**（水源/江水源热泵）：

$$\sum_{t \in \{\text{water_source_hp}\}} x_{s,t} \leq Q_{\text{water},s}$$

其中 $Q_{\text{water},s}$ 为站址 $s$ 的可取冷却水热功率上限（河川流量 × ΔT × $c_p$）。

### 2.3 变量规模

单 zone MILP：

| 变量类型 | 数量 | 典型值 |
|---------|------|--------|
| $y_s$ (二元) | $k_z$ | ≤5 |
| $x_{s,t}$ (连续) | $k_z \times \vert\mathcal{T}\vert$ | ≤40 |
| 技术启用指示器 (二元, 可选) | $k_z \times \vert\mathcal{T}\vert$（若 $T_{\max} < \vert\mathcal{T}\vert$） | ≤40 |

二元变量 ≤45/zone——HiGHS MILP 可秒解。36 zone × 并发 → 总墙钟 = 单 zone 最慢求解时间 + 并发开销 ≈ 2–5 s。

## 3. 候选站址生成

候选站址 $\mathcal{S}_z$ 的来源（优先级从高到低）：

1. **GIS 筛选**（Sprint 5）：zone 多边形内搜索符合面积/用地类型/坡度约束的候选地块——每 zone 选取 top 5
2. **用户指定**：场景 JSON 中已有 `heat_source_sites` 字段时——跳过 MILP，直接使用用户指定站址
3. **网格生成**（fallback）：zone 质心 + 2 km 半径内 4 个均匀分布点——不依赖 GIS 数据

候选站址的管网接入成本 $C_{z,s}^{\text{pipe}}$ 取站址到 zone 热力站（二次网树根节点）的道路最短路径长度 × 单位管段造价。

## 4. 与 optimization/ 的接口

forge/siting.py 输出写入场景 JSON：

```json
{
  "heat_source_sites": [
    {
      "id": "site_zone_a_1",
      "zone": "zone_a",
      "latitude": 39.9042,
      "longitude": 116.4074,
      "technologies": ["coal_chp", "air_source_hp"],
      "max_capacity_mw": {"coal_chp": 300, "air_source_hp": 150}
    }
  ]
}
```

optimization/ 的投资 LP 读取 `heat_source_sites` → 固定站址坐标和可安装技术集 → 仅决策各站址各技术的容量（连续变量）。MILP 求解的场地选择在 LP 外部完成——LP 仅见固定站址上的容量优化。

## 5. 数值验证计划

合成算例 Z = 4/6/12/36, 随机生成每 zone $k_z = 3$–$5$ 候选站址。比较：

| 方法 | 类型 | 求解器 |
|------|------|--------|
| 全选 + LP（全部候选启用, LP 优化容量） | 基线（下界, 无固定开发成本） | HiGHS LP |
| MST 启发式（选管网接入成本最低的站址） | 启发式 | scipy |
| MILP（本推导方法） | 精确 | HiGHS MILP |

验证：(a) MILP vs 全选+LP 的总成本差异（固定开发成本 → MILP 选子集 vs 全选, 差异 = 节省的站址开发成本），(b) MILP vs MST 启发式的最优性间隙（预期 <5%），(c) 单 zone 求解时间 vs $k_z$ 和 $\vert\mathcal{T}\vert$。

## 6. 参考与交叉引用

### 算法推导

- 推导 13（Steiner 拓扑选择）——互补 MILP：拓扑 vs 站址
- D2（统一选址约束设计论证）——SitingConstraints 的设计原理
- 推导 10（GIS 管段候选生成）——道路网络路径长度, 共享 osmnx 基础设施

### 内部文档

- `thermanexus/forge/siting.py`——MILP 选址实现（规划中, Sprint 5）
- `thermanexus/config/models.py`——`HeatSourceSite` Pydantic 模型（输出格式）
- `thermanexus/optimization/constraints.py`——`add_siting_constraints` 消费 heat_source_sites

---

*本推导用于竞赛报告附录 A.14。热源站选址 MILP 通过 zone 间解耦实现 Z 个独立小规模 MILP（每 zone ≤45 二元变量），全并发总墙钟 ~5 s。输出为场景 JSON 的 `heat_source_sites` 字段——optimization/ LP 仅见固定站址上的连续容量优化。*
