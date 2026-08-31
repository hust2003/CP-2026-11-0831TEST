# CLAUDE.md — thermanexus/visualization/

静态 matplotlib 图表包——仅用于 `scripts/` 和 Jupyter notebook。前端图表使用 Recharts（不经过此包）。

## 依赖规则

```
visualization/ 只依赖:
  - analysis/        (后处理指标——生成图表数据)
  - matplotlib       (绑图)
  - NumPy

visualization/ 禁止导入:
  - optimization/、physics/、data/、forge/、control/
  - api/ 或 frontend/
```

## 外部依赖清单

| 导入符号 | 来源模块 | 用途 |
|---------|---------|------|
| `knee_point, levelized_cost_of_heat, cost_breakdown, ...` | `thermanexus.analysis` | 后处理指标——图表数据源 |
| `matplotlib.pyplot` | `matplotlib` | 绑图 |
| `numpy.ndarray` | `numpy` | 数值数组 |

## 公开接口

| 导出符号 | 来源模块 | 消费方 |
|---------|---------|--------|
| `plot_timeseries(...) → matplotlib.Figure` | `thermanexus.visualization.plots` | scripts/ |
| `plot_pareto_front(points, ...) → matplotlib.Figure` | `thermanexus.visualization.pareto_plot` | scripts/ |
| `plot_sankey(flows, ...) → matplotlib.Figure` | `thermanexus.visualization.sankey` | scripts/ |

## 模块职责与实现状态

| 模块 | 职责 | 状态 |
|------|------|------|
| `plots.py` | 时序图 + 热力图 | 🔲 待实现 |
| `pareto_plot.py` | 2D Pareto 散点图 | 🔲 待实现 |
| `sankey.py` | 能量流 Sankey 图 | 🔲 待实现 |

## 约定

- 字体：Times New Roman 11pt（EN），SimSun（CN）
- 色图：viridis
- 导出：SVG + 300 dpi PNG
- 零 web 依赖——不用于 app（前端使用 Recharts）

## 上下文引用

- 全局约定 → [CLAUDE.md](../../CLAUDE.md)（Layer 0）
- 接口契约 → [docs/archived/interface-contracts.md](../../docs/archived/interface-contracts.md)
