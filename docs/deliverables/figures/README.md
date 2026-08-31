# 交付图表（docs/deliverables/figures/）

本周实验图表，供报告 / PPT / 答辩使用。全部由 `scripts/make_deliverable_figures.py`
生成（matplotlib，150 dpi，中文标注 Noto Sans CJK SC）——**只读已有数据文件与报告
数字表，不运行任何 LP 求解 / 仿真 / 闭环**。图生成日期：2026-08-08；数据记录日期
均为 2026-08-07（详见各图底部来源注记）。

## 图清单

| 文件 | 内容 | 数据源 | 口径注记 |
|---|---|---|---|
| `s9-pareto-frontier.png` | S9 组合枚举成本-排放前沿（双面板：virtual-small 21 解 / xian 16 解） | `data/composed/s9/{scenario}/ranking.json`（实读，`optimal_solutions`） | 点级全局非支配最优解集；成本用 `cost_cny` 口径（`objective_cny` 已知 2 个去重点异常，S10 §6.3 单位遗留）；xian 组合代表点 596.82 亿/2486 万t 与 `ranking.md` 一致，点级最优解集 max cost_cny = 607.95 亿 |
| `s9-enumeration-funnel.png` | S9 枚举漏斗：64 全集 → 42 合理组合 → LP 可行 → 组合级前沿 → 最优解集 | `docs/demo/s9-mix-enumeration.md` §1/§3/§4 | 组合级前沿 12/5（代表点非支配）、最优解集 21/16（点级目标值去重，来自 13/8 组合）；xian 7 个无高温源组合判不可行 |
| `s10-sensitivity-npv.png` | S10 敏感性 tornado + NPV 响应线（折现率/天然气价/电价 ±20%） | `docs/demo/s10-economic-depth.md` §5 表 | 全量口径 NPV(30y@5%)，基准 −196.9 亿；读数：折现率最敏感（±8%），气次之，电价几乎不敏感；年化成本为历史万元口径，图中百分比读数不受缩放影响 |
| `s5-comfort-band-progression.png` | 舒适带命中率修复路径（xian /validate 4 阶段演进 + wuhan 48h B1 修复前后） | `docs/demo/s5-oversupply-elimination.md` §1/§2 + `docs/demo/b1-mpc-state-injection.md` §4 | 带 [18,24]°C（xian）/ [18,22]°C（wuhan）；seed=42 为可复现确定值（过供热 0h 达成）；77.6%/93.6% 等为不可复现随机样本 |
| `s8-scenario-overview.png` | 三场景覆盖对照（投资 objective 对数柱 + 规模结构 + 运行层） | `docs/demo/s8-three-scenario-coverage.md` §1/§3 | 投资 objective 四场景统一口径（典型日投资层年化）；wuhan/chengdu 为 2026-08-07 本地 ERA5 气象复算值；运行层为纯运行成本口径 |
| `b2-incremental-finance.png` | 改造 vs do-nothing 增量财务（objective/CAPEX/OPEX 横柱 + IRR 15.83%） | `docs/demo/b2-legacy-baseline.md` §4 | 既有优先 + 最小补缺口径（existing_first）；增量 CF0 −142.04 亿、年省 +22.76 亿/年、回收期 6.24 年；与 S10 旧数字（2026-08-06 状态）不可直接对比 |
| `evaluation-l1-l6-framework.png` | 评价体系 L1–L6 判据结构图 | `docs/demo/plan-evaluation.md` §1 | 验收线为模块级常量（`analysis/evaluation.py`）；实测 virtual-small 87 条 = 29 达标 / 19 警告 / 39 记录 |

## 复现

```bash
uv run python scripts/make_deliverable_figures.py            # 全部 7 张 → docs/deliverables/figures/
uv run python scripts/make_deliverable_figures.py --out-dir /tmp/figs   # 指定输出目录
uv run python scripts/make_deliverable_figures.py --only s9-pareto-frontier  # 单张图
```

依赖：`matplotlib>=3.9`（dev 依赖组，2026-08-08 加入 pyproject.toml，与
feat-s4-slurm-calibration 先例一致）。S9 两图需要 `data/composed/s9/` 批量产物
（gitignored；缺失时脚本报错提示先跑 `mix_batch`，见 s9 报告 §5）。

## 数据可用性与已知差异

- **S9 数据可用**：`data/composed/s9/virtual-small-001/` 与 `xian-001/` 含 42 组合
  全量 JSON + `ranking.json`/`ranking.md`（生成 2026-08-07 21:30）；
  `xian-54-001/`（54-zone K5 重跑，2026-08-09，合成气象口径）同样已生成
  `ranking.json`（42/42 optimal、15 组合级前沿、28 点级最优解）——但 **s9 两图
  尚未更新至 54-zone**：`fig_s9_pareto` 面板与 `fig_s9_funnel` 数据为硬编码
  13-zone 口径（xian-001），需先改 `scripts/make_deliverable_figures.py`
  （加第三面板/第三序列 + 注记；不涉及 LP，只读 `ranking.json`，生成成本极低），
  再重跑 `--only s9-pareto-frontier --only s9-enumeration-funnel`。54-zone 数字
  见 s9 报告 §5。
- **已知数字差异（如实标注在图上）**：s9 报告 §4 组合代表点 596.82 亿/2486 万t
  取自组合代表点口径（`ranking.md`）；点级最优解集 `cost_cny` 最大 607.95 亿——
  两口径并存，图与 README 均注明。
- **S10 敏感性年化成本列为历史万元口径**（×10000），NPV 列与报告 §2 手算一致；
  图只引用百分比变化（不受缩放影响）。
- **S8 xian 428.6 亿为 S2 T3 记录**（13 分区）；现盘复跑 `results/investment_xian-001.json`
  410.3 亿为不同运行——图内注明引用日期口径。
