# ThermaNexus 先修知识教程

本目录包含 ThermaNexus 项目所需先修知识的详细教程（P1–P19，共 19 份），与团队培训的前置知识幻灯片配套（报告需求文档见 `reports/`）。每篇教程比面授演示更深入，包含数学推导、代码示例、项目文件引用和实际工程背景。

## 阅读指南

| 编号 | 教程 | 文件 | 主要受众 | 预估阅读时间 |
|------|------|------|---------|------------|
| P1 | 线性规划基础 | [P1-linear-programming-basics.md](P1-linear-programming-basics.md) | 能源学院 | 45 min |
| P2 | 线性规划进阶 | [P2-advanced-linear-programming.md](P2-advanced-linear-programming.md) | 能源学院 | 35 min |
| P3 | 分段线性化技术 | [P3-piecewise-linearization.md](P3-piecewise-linearization.md) | 全体 | 30 min |
| P4 | 集中供热物理基础 | [P4-district-heating-physics.md](P4-district-heating-physics.md) | 数学学院 | 50 min |
| P5 | 热源与储热技术 | [P5-heat-sources-and-storage.md](P5-heat-sources-and-storage.md) | 数学学院 | 35 min |
| P6 | 㶲分析基础 | [P6-exergy-analysis.md](P6-exergy-analysis.md) | 数学学院 | 30 min |
| P7 | 模型预测控制入门 | [P7-model-predictive-control.md](P7-model-predictive-control.md) | 全体 | 35 min |
| P8 | 项目工具链 | [P8-project-toolchain.md](P8-project-toolchain.md) | 全体 | 35 min |
| P9 | MILP 建模基础 | [P9-milp-modeling-basics.md](P9-milp-modeling-basics.md) | 全体 | 35 min |
| P10 | 图论与管网拓扑优化 | [P10-graph-theory-topology-optimization.md](P10-graph-theory-topology-optimization.md) | 全体 | 45 min |
| P11 | 时空聚类方法 | [P11-temporal-spatial-clustering.md](P11-temporal-spatial-clustering.md) | 全体 | 40 min |
| P12 | 离散管径选型与诊断验证 | [P12-pipe-sizing-and-diagnostics.md](P12-pipe-sizing-and-diagnostics.md) | 全体 | 35 min |
| P13 | 数值仿真与异构建模 | [P13-numerical-simulation-heterogeneous-modeling.md](P13-numerical-simulation-heterogeneous-modeling.md) | 全体 | 35 min |
| P14 | Next.js + TypeScript 基础 | [P14-nextjs-typescript-basics.md](P14-nextjs-typescript-basics.md) | 全体 | 45 min |
| P15 | 前端组件架构与数据流 | [P15-frontend-component-architecture.md](P15-frontend-component-architecture.md) | 全体 | 35 min |
| P16 | 可视化组件库 | [P16-visualization-libraries.md](P16-visualization-libraries.md) | 全体 | 40 min |
| P17 | 调度品质：振荡惩罚与舒适度验证 | [P17-dispatch-quality-oscillation-comfort.md](P17-dispatch-quality-oscillation-comfort.md) | 全体 | 35 min |
| P18 | TOU 电价与储热套利经济学 | [P18-tou-storage-arbitrage.md](P18-tou-storage-arbitrage.md) | 能源+数学 | 30 min |
| P19 | 碳捕集：物理、经济与耦合分解 | [P19-carbon-capture-economics-coupling.md](P19-carbon-capture-economics-coupling.md) | 全体 | 35 min |

## 使用方式

- **能源学院成员**：P1–P2 为必读（LP建模），P3 + P7–P8 + P17–P18 为必读（技术选型+调度品质+储热套利），P9–P10 + P12–P13 为必读（forge离散决策+thermasim仿真），P19 推荐（碳捕集加分项），P14–P16 可选（前端），P4–P6 可选（供热物理），P11 可选
- **数学学院成员**：P4–P6 + P12–P13 为必读（供热物理+异构仿真），P3 + P7–P8 + P17 为必读（项目方法+调度品质），P9–P11 + P18–P19 为必读（forge/MILP/图论/聚类/储热套利/碳捕集），P14–P16 可选（前端），P1–P2 可选（LP理论）
- **跨专业自学**：按 P1 → … → P19 顺序建立完整知识链
- **前端开发者**：P14 → P15 → P16 为核心，P8 为工具链基础，P1–P7 + P17 了解后端能力边界

## 与 Beamer 的关系

Beamer 演示（~60 min）是面授版本——精简、可视化、要点式。本教程系列是自学版本——每个模块扩展至 3–5 倍篇幅，增加：

1. 数学推导细节（如 simplex 单纯形表迭代、对偶变量严格定义）
2. 项目代码引用（如 `thermanexus/physics/building.py` 的具体实现）
3. 工程背景（如 CJJ/T 34-2022 规范依据、中国供热实际数据）
4. 习题与延伸阅读（每篇末尾）

## 约定

- 公式使用 LaTeX 数学模式（`$...$` 行内、`$$...$$` 行间）
- 代码引用使用项目相对路径（如 [`thermanexus/physics/building.py`](../../thermanexus/physics/building.py)）
- 项目术语首次出现时标注中英文（如「一次管网（primary network）」）
- 参考文献使用作者-年份制（如「Beiron et al. 2023」），完整引用见各篇末尾
