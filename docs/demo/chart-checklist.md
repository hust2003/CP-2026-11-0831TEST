# 图表清单 —— 答辩可复用出图与前端资产

> 原则（`report-strategy.md` §9.3）：每张图必须回应一个评分标准或预判质疑，不因为"好看"而出图。
> 状态：`live` = 前端实时 API 数据；`static` = 静态 JSON；`todo` = 需生成。

## 核心图表

| 数据来源 | 图表 | 前端组件 | 位置 | 状态 | 回应什么 |
|---------|------|---------|------|------|---------|
| `POST /pareto` | Pareto 散点 + ε 滑块 + 技术组合饼图 | `ParetoChart` + `TechMixChart` | 方案 Tab | live | 减碳边际成本曲线（70% 演示主菜） |
| `GET /network/{id}` + `POST /hydraulic` | 管网图 + **一次后验红绿**（流速/压降/回温，单帧） | `NetworkEditor` + 水力后验面板 | 拓扑 Tab | live | LP 一次到位（SOS2 管径决策）+ Hardy-Cross 物理验证（S12 叙事，S1 T6 起无迭代动画） |
| `POST /optimize` | 容量配置 / 调度曲线 / 成本分解 | `CapacityChart`/`DispatchChart`/`CostChart` | 求解 Tab（store） | live | 协同优化机制 |
| `POST /validate` | LP vs 仿真逐时对比 + 舒适度卡 | `ComparisonChart` + 卡片 | 校验 Tab | live | **极寒日验证——第一张图** |
| `POST /diagnostics` | 约束违规 / 源利用率 / 异常 | 面板内联 | 校验 Tab | live | 可解释性：模型知道瓶颈在哪 |
| `data/derived/peak_design_comparison.json` | Benchmark 对比卡（410亿 vs 464亿, 11.61%） | PreparePanel 内嵌 | 准备 Tab | static | 传统方法基准（过装 10–30%） |
| `data/derived/zone_comparison.json` | 单区 vs 多区对比 | — | — | static | 分区粒度影响 |

## 可选 / 待生成（todo）

| 数据来源 | 图表 | 说明 | 状态 |
|---------|------|------|------|
| `zone_comparison.json` + `peak_design_comparison.json` | **五维 Benchmark 雷达图**（投资/碳排/峰值容量/新能源消纳/可靠性） | 新 `BenchmarkRadarChart.tsx`（Recharts RadarChart），slide-outline 第 7 页 | todo |
| `POST /optimize` demand | 负荷持续曲线 | `LoadDurationChart` 组件已存在 | todo（接数据） |
| `POST /optimize` flows | 能流桑基图 | `SankeyChart` | todo（接数据） |
| `POST /mpc/run` | MPC 轨迹 + 指标 | `MPCDashboard` | 已有（/mpc 页） |
| `POST /operation` | 全季储热 SOC 曲线 | `StorageChart`（3624h 跨月调节） | todo（接数据） |

## 演示时间预算（§9.4）

| 内容 | 占比 | 时间 |
|------|------|------|
| Pareto ε 交互探索 | 70% | ~4–5 min |
| 水力一次后验（单帧红绿） | 30% | ~1 min |
| **合计** | | ≤ 8 min（含场景/验证过渡） |

## 数据状态速查

| 文件/端点 | 位置 | 刷新方式 |
|----------|------|---------|
| `peak_design_comparison.json` | `data/derived/`（正本）+ `frontend/public/data/`（前端副本） | `uv run python scripts/peak_design_baseline.py 西安` |
| Pareto 前沿 | 实时（virtual-small-001 30–60s） | 方案 Tab「计算」按钮 |
| 水力后验 | 实时（一次 LP + Hardy-Cross，单帧） | 拓扑 Tab「水力校核」 |
| 极寒季验证 | 实时（~40s） | 校验 Tab「运行验证」 |
| 运行诊断 | 实时（~20s） | 校验 Tab「运行诊断」 |

## 维护说明

- `frontend/public/data/peak_design_comparison.json` 是 `data/derived/` 的拷贝——重跑 peak_design 脚本后需同步复制。
- 新图表组件放 `frontend/components/charts/`（纯展示，props 进 JSX 出），经 `index.ts` barrel 导出。
