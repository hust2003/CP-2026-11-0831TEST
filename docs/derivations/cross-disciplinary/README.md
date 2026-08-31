# 跨学科方法论

跨学科模块的方法论文档——对已有成熟方法（GSM 储能下界、LMP 三分量分解等）的工程适配翻译。非原创推导，是"**教科书公式→ThermaNexus Pyomo 变量**"的逐方程翻译笔记。

对应 [architecture-overall.md](../../design/architecture-overall.md) §4.9 的 8 项跨学科模块中，有明确数学依赖的项。

## 模板（5 节）

1. **方法论背景** — 原始文献、核心定理、适用前提
2. **公式翻译——从原文献到 ThermaNexus 变量** — 逐方程映射：原文献符号 → Pyomo Var/Param
3. **实现要点** — 数值稳定性、边界处理、与现有模块的接合点
4. **验证策略** — 如何确认翻译正确（与原始文献的数值对照或退化案例测试）
5. **参考** — 原始文献 + ThermaNexus 相关推导

## 文件索引

| # | 文件 | 原始出处 | 核心翻译 | 状态 |
|---|------|---------|---------|------|
| X1 | X1-gsm-storage-lower-bound.md | Graves & Willems (2000) | GSM 多储罐下界→单区多储热类型聚合下界 | 🔲 Sprint 5 |
| X2 | X2-lmp-decomposition.md | Schweppe et al. (1988); Wirtz (2023) | LMP 三分量（能量/拥塞/损耗）→管网 dual variables 后处理分解 | 🔲 Sprint 5 |
| X3 | [X3-lp-milp-tightness-empirical.md](X3-lp-milp-tightness-empirical.md) | —（原创方法论） | 降阶场景 MILP 全枚举 vs LP 最优解——gap 量化、紧性条件、验证协议 | ✅ |
| X4 | [X4-optics-clustering-hi-leiden.md](X4-optics-clustering-hi-leiden.md) | Ankerst (1999), Jafari-Marandi (2016), Traag (2019) | OPTICS 空间聚类 + HI 均一性指数 + Leiden 社区检测——从原文献到 ThermaNexus 变量翻译 + 协同逻辑 | ✅ |
| X5 | [X5-verhelst-cop-empirical-validation.md](X5-verhelst-cop-empirical-validation.md) | Verhelst et al. (2012) | COP 简化代价的实证验证——将 Verhelst 四级 OCP 比较框架翻译为 ThermaNexus 变量，量化 COP 误差 → 成本偏差的衰减因子 | ✅ |

## 执行顺序与前置依赖

**与 physics/ 和 algorithm/ 推导不同**：physics 和 algorithm 推导先于代码——推导指导实现。X1–X2 相反——**先有代码和数据，再写文档**。原因：

| 文档 | 依赖的 LP 输出 | 依赖的代码 |
|------|---------------|-----------|
| X1 (GSM) | 投资 LP 输出的储热容量 + 全年 SOC 时序 | `analysis/storage_bound.py`（至少 stub） |
| X2 (LMP) | 运行 LP 输出的管段 dual values + 节点热边际价格 | `analysis/economics.py` `decompose_marginal_price()` |
| X3 (紧性) | 降阶场景 MILP 全枚举 + LP 最优解 + gap | `scripts/empirical_gap.py` |

**推荐工作流**（Sprint 5 初期）：

1. 运行完整 LP（`scripts/run_all.py`），拿到真实 dual values、binding constraints、objective values
2. 在 Jupyter notebook 中手工翻译——打开原始文献，逐方程映射到 ThermaNexus 变量名，用真实数据验证翻译正确
3. 将 notebook 中验证过的翻译整理为 X1–X2 文档，包含真实 LP 输出的数值示例

X5 的验证脚本（`scripts/cop_comparison.py`）仅需 physics/ 的 COP 函数 + 简化单 zone LP——不需要完整 optimization/ 输出。建议在 Sprint 2-3 提前执行——为 algorithm/01 提供早期实证支撑。

每份文档约 1 h（翻译 + 验证），非从零推导的 ~3 h。文档中的数值示例来自真实求解结果——比构造算例更有说服力。

## 与算法推导的区别

- **算法推导**（01–32）：对 ThermaNexus 自身算法的性质证明——原创数学，先推导后实现
- **跨学科方法论**（X1–X5）：将外部成熟方法适配到 ThermaNexus——翻译工作，先实现后写文档

两者文档结构不同：算法推导含形式化引理/定理证明；跨学科方法论含逐方程符号映射表。
