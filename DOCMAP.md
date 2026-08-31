# DOCMAP — 项目文档索引

## 根目录文档

| 文件 | 内容 | 角色 |
|---|---|---|
| [CLAUDE.md](CLAUDE.md) | 架构规范、依赖规则、开发命令 | Claude Code 会话入口 |
| [DECISIONS.md](DECISIONS.md) | 关键架构决策记录（D1–D56） | "为什么选这个" |
| [PLANNED.md](PLANNED.md) | 实现状态追踪（2026-07-31 起转为历史记录；当前状态以 HANDOFF/DECISIONS 为准） | "还有什么没做" |
| [INSIGHTS.md](INSIGHTS.md) | 赛题洞察 + 开放缺口状态 + 决策索引（2026-07-31 重构；原研究日志已归档） | "这说明了什么、还差什么" |

## 归档 (`docs/archived/`)

| 文件 | 内容 | 归档日期 |
|---|---|---|
| [insights-archive-20260731.md](docs/archived/insights-archive-20260731.md) | INSIGHTS 原 1901 行研究日志全文（§1–§16：架构策略、需求对齐、文献驱动、缺口、盲点审查、5GDHC、NN 决策、在线标定、频域分析、框架化策略等） | 2026-07-31 |
| [plans/](docs/archived/plans/) | Sprint 计划 32 份（2026-06-11 ~ 07-31）——历史过程产物，当前状态以 HANDOFF/DECISIONS 为准 | 2026-07-31 |
| [interface-contracts.md](docs/archived/interface-contracts.md) | 跨包接口契约（自创建起即骨架，已被 MODULE-BOUNDARIES.md 取代） | 2026-07-31 |
| [alternatives-considered.md](docs/archived/alternatives-considered.md) | 设计取舍记录（16 项，决策已并入 DECISIONS.md） | 2026-07-31 |
| [complexity-analysis.md](docs/archived/complexity-analysis.md) | 计算复杂度分析（规模数据已并入 architecture-overall/thermanexus-core） | 2026-07-31 |
| [lean-formalization-assessment.md](docs/archived/lean-formalization-assessment.md) | Lean 4 形式化可行性评估（ThermaNexusFormal 已实装 14 个证明） | 2026-07-31 |

## 架构设计 (`docs/design/`)

| 文件 | 内容 |
|---|---|
| [architecture-overall.md](docs/design/architecture-overall.md) | **系统架构总览**——§1–2 执行摘要 + 系统全景 + 子文档索引 |
| [architecture/](docs/design/architecture/) | 架构子文档：领域模型与数据组织 / thermanexus 计算引擎 / 后端 API / 前端 / 设计决策 / 基础设施 / thermasim |
| [architecture-for-team.md](docs/design/architecture-for-team.md) | 架构概览——面向开发组员 |
| [architecture-for-supervisor.md](docs/design/architecture-for-supervisor.md) | 设计论证——面向外部评审 |
| [module-boundaries.md](docs/MODULE-BOUNDARIES.md) | **每个模块的输入、输出、文件定义**——数据契约与边界一览 |
| [team-allocation.md](docs/design/team-allocation.md) | 开发任务分配（面向组员） |
| [key-assumptions.md](docs/design/key-assumptions.md) | 关键假设清单（23 项，含依据/有效范围/速览表） |
| [report-strategy.md](docs/design/report-strategy.md) | 报告论证策略与模块映射 |
| [file-dependency-graphs.md](docs/design/file-dependency-graphs.md) | 文件依赖关系图（Mermaid） |
| [topology-methods.md](docs/design/topology-methods.md) | 管网拓扑方法——环-枝概念澄清 + 跨学科方法综述 |
| [thermanexus-ml-design.md](docs/design/thermanexus-ml-design.md) | 双核 ML 设计 |
| [dual-core-advantage-assessment.md](docs/design/dual-core-advantage-assessment.md) | 双核优势评估 |

## 数学推导 (`docs/derivations/`)

| 目录 | 内容 | 数量 |
|---|---|---|
| `algorithm/` | 方法论推导（01–22, 24–32） | 31 份 |
| `physics/` | 物理推导（A1–A4, B1–B5, C1–C4, C7, D1–D3, E1–E2, F1, G1, H1）+ `_shared/`（5 份）+ VERIFICATION | 28 份 |
| `architecture/` | 设计论证（D1–D4, D6–D8） | 7 份 |
| `cross-disciplinary/` | 跨学科推导（X3–X5） | 3 份 |
| `reference/references.md` | 引文总目 | 176 条，7 类 |

## 规格与计划 (`docs/superpowers/`)

`specs/`（30 文件）和 `plans/`（33 文件）——2026-06 至 08 各子系统的设计规格与实现计划。`2026-06-*` 计划多为历史过程产物（部分内容已被 [architecture-overall.md](docs/design/architecture-overall.md) 吸收，当前状态以 [DECISIONS.md](DECISIONS.md)/HANDOFF.md 为准）；`2026-07-*`/`2026-08-*` 为实施期文档，仍具参考价值。**最新**：[2026-08-11-building-stats-consumption-design.md](docs/superpowers/specs/2026-08-11-building-stats-consumption-design.md)（building_stats 消费一期——npz 热工数组 + ComposeOutput 声明 + 类型需求曲线 + 跨源校验）+ [对应实现计划](docs/superpowers/plans/2026-08-11-building-stats-consumption.md)；[2026-08-10-mpc-cooling-window-design.md](docs/superpowers/specs/2026-08-10-mpc-cooling-window-design.md)（MPC 制冷段闭环窗口——C7 季节感知舒适带 + 投资容量注入 + 峰值制冷周）+ [对应实现计划](docs/superpowers/plans/2026-08-10-mpc-cooling-window.md)；[2026-08-10-building-thermal-params-design.md](docs/superpowers/specs/2026-08-10-building-thermal-params-design.md)（逐栋建筑热工参数补充，composer 全链路）+ [对应实现计划](docs/superpowers/plans/2026-08-10-building-thermal-params.md)。

## 验证报告 (`docs/`)

| 文件 | 内容 | 日期 |
|---|---|---|
| [2026-08-11-xian-building-load-validation.md](docs/2026-08-11-xian-building-load-validation.md) | 西安跨源负荷校验（qf 静态 vs 1R1C 物理；54 zones、城市密度 41.14 W/m²、zone 自洽 0.0%、静态/动态峰值比 0.275） | 2026-08-11 |

## 数据 (`data/`)

> 完整 schema、sql 示例、口径说明见 [`data/processed/README.md`](data/processed/README.md)。两库均由 builder 脚本从 `data/raw/` 重放，用 Git LFS 跟踪 .db。

| 路径 | 内容 | 构建脚本 |
|---|---|---|
| `data/processed/buildingdata-xauat.db` (LFS) | 1045 站气象/气候区/典型年 (西建大 buildingdata.xauat.edu.cn) | `scripts/build-db-xauat.py` |
| `data/processed/statistical-data-cnki.db` (LFS) | CNKI 国家统计局: 105 年度指标 / 378 地域 / 175101 行 | `scripts/build-db-cnki.py` |
| `data/raw/buildingdata-xauat/` | xauat 抓取原始 JSON (1045 站 + index/SUMMARY/ README) | — |
| `data/raw/statistical-data-cnki/` | 抓取的 105 个年度指标 CSV | — |

字段选用与 composer 优先级 (P0/P1/P2/R) 见 `ref/survey/cnki-database/COMPOSER-FIELDS-TO-USE.md`（同目录下 `01-06-*.md` 为各数据库全量字段清单）。

## 竞赛与文献 (`ref/`)

| 文件/目录 | 内容 |
|---|---|
| [topic/cabr-profile.md](ref/topic/cabr-profile.md) | CABR 机构画像 + 建研能碳云平台实测 |
| [topic/CP-202611…比赛方案.md](ref/topic/CP-202611中国建筑科学研究院有限公司-面向供热格局变革的城镇供热源荷匹配与规划寻优模型构建比赛方案.md) | 赛题原文（另存 PDF） |
| [lecture/从规模扩张到系统重构-胡景童.md](ref/lecture/从规模扩张到系统重构-胡景童.md) | 胡景童演讲原文 + 《要点与扩展》整理（2026-07-29/30） |
| `book/供热工程/` | 《供热工程》章节整理（第 1–17 章，19 份）+ 整书 PDF |
| [literature/README.md](ref/literature/README.md) | 文献系统组织指南 |
| [literature/analysis/01-filter.md](ref/literature/analysis/01-filter.md) | 71 篇文献 → 3 级评估 |
| [literature/analysis/02-sorted.md](ref/literature/analysis/02-sorted.md) | 阅读顺序 + 设计洞察（43 篇，8 阶段） |
| [literature/analysis/04-cross-disciplinary.md](ref/literature/analysis/04-cross-disciplinary.md) | 跨学科侦察（9 领域，103 篇） |
| [literature/analysis/05-report-citations.md](ref/literature/analysis/05-report-citations.md) | 报告引用清单（90 条） |
| [literature/analysis/06-dhw-exergy-cascade-supplement.md](ref/literature/analysis/06-dhw-exergy-cascade-supplement.md) | DHW + 供温级联补充 |
| [literature/analysis/06-guidelines.md](ref/literature/analysis/06-guidelines.md) | 文献使用规范 |
| `literature/gap-literature/` | 缺口专题文献（温度梯级/利旧/燃气 CHP/电耦合/大温差/水力/换热站，7 份） |
| `example/` | 示例报告（hust-ccus, bj06） |
| `survey/` | CNKI 字段清单、季节储热、商业软件、北洋组论文等调研 |
| `literature/ris-retrieval/` | 核心参考文献 RIS（combined 11 条 + 单篇 12 条，CN 标注，gitignored） |
| `literature/ris-retrieval/fulltext/` | 下载全文（17 篇，MD + CN，gitignored） |

## Per-Package Context (`*/CLAUDE.md`)

| 文件 | 内容 |
|---|---|
| [thermanexus/physics/CLAUDE.md](thermanexus/physics/CLAUDE.md) | 物理组件模型——building, piecewise, heat_source, storage, network, distribution, capture_unit |
| [thermanexus/data/CLAUDE.md](thermanexus/data/CLAUDE.md) | 数据管线——weather, demand, clustering, demand_source, calibration, pipeline |
| [thermanexus/forge/CLAUDE.md](thermanexus/forge/CLAUDE.md) | 离散决策引擎——topology, siting, clustering, classification, pipe_sizing, diagnostics |
| [thermanexus/optimization/CLAUDE.md](thermanexus/optimization/CLAUDE.md) | LP 引擎——C1–C18 + 附加工厂、投资/运行 LP、Pareto、求解器 |
| [thermanexus/control/CLAUDE.md](thermanexus/control/CLAUDE.md) | MPC + NN——TFT、ResMLP、Projection LP、ONNX 导出 |
| [thermanexus/analysis/CLAUDE.md](thermanexus/analysis/CLAUDE.md) | 后处理指标——economics, emissions, exergy, comfort, sensitivity, capture |
| [thermanexus/visualization/CLAUDE.md](thermanexus/visualization/CLAUDE.md) | matplotlib 静态图（scripts 用，非 app） |
| [orchestration/CLAUDE.md](orchestration/CLAUDE.md) | 唯一后端服务（:8002）——路由、schemas、HTTP 端点表 |
| [contracts/CLAUDE.md](contracts/CLAUDE.md) | 共享 Pydantic 数据契约——thermanexus 与 thermasim 的公共类型语言 |
| [thermasim/CLAUDE.md](thermasim/CLAUDE.md) | 数据生成与仿真响应纯库（零 HTTP）——由 orchestration 进程内驱动 |
| [frontend/CLAUDE.md](frontend/CLAUDE.md) | Next.js 前端——路由、组件、lib |
| [tests/CLAUDE.md](tests/CLAUDE.md) | 测试套件 + 夹具 |
