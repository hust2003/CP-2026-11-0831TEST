# S9-screening 技术组合遍历——虚拟档三档实测报告（赛题 L19）

> 对齐：赛题"自动生成海量技术组合并筛选出兼顾全生命周期经济性与低碳性的最优解集"；
> 框架：DECISIONS.md D49 离散-连续双层筛选（spec §5B.1）。旧 xian-001 实证见
> `s9-mix-enumeration.md`。数据生产者：`orchestration.experiments.screening_compare`
> （复用 `scripts/technology_screening.py::generate_variants` + `run_epsilon_constraint`
> + `merge_pareto_frontiers`，注入全季峰值日管径下限）。
> 输出：`data/derived/experiments/screening_{tier}/result.json + meta.json`
> （gitignored，本报告为数据载体）。记录日期：2026-08-16。

## 1. 组合网格设计与既有容量语义

| 档 | 场景 | 类型 | 技术源全集 | 变体维度（新建技术） | 变体数 |
|---|---|---|---|---|---|
| north | virtual-north-001 | 存量转型（7 源） | coal_chp/gas_boiler/air_source_hp/solar_thermal/biomass_boiler/electric_boiler/water_source_hp | {water_source_hp, air_source_hp, solar_thermal} | 8 |
| smallcity | virtual-smallcity-001 | 存量转型（4 源） | coal_chp/gas_boiler/air_source_hp/biomass_boiler | {coal_chp, biomass_boiler} | 4 |
| south | virtual-south-001 | 新建（4 源） | 同上 | {coal_chp, air_source_hp} | 4 |

**既有容量语义（2026-08-16 核实 investment.py，与任务假设的差异已实证）**：
变体开关只作用于**新建**容量（`enabled=False` → `x_new[i,z].setub(0)`）；既有容量注入点是
`zone.existing_sources` + `optimization.existing_first`（下界，既有优先最小补缺）。
- north/smallcity 为存量转型档（`existing_first=True`，north zone 级既有 coal_chp 300 MW +
  gas_boiler 200 MW；smallcity 既有 gas_boiler 100 MW）。**关闭带既有容量的技术会显式
  `raise ValueError`**（"existing 24.7 MW of gas_boiler/0 超过上限 0.0 MW——既有容量无法保留"），
  不会静默吞掉既有容量——"存量不可退出"是框架语义而非 bug，变体维度因此只取无既有容量的
  新建技术（首版网格含 coal_chp/gas_boiler 开关即触发该错误，小城档实测记录于 result.json
  error 变体与 sbatch 注释）。
- south 为新建档（无既有容量、无 existing_first），任意技术开关均只影响新建。
- 单变体异常在脚本内隔离（status="error" + message），不拖垮整档。

## 2. 每档结果表

| 档 | 变体数 | optimal | 全局前沿点数 | 基准档（全开）成本最优 | 基准档最低排放 | 全局成本最优 vs 基准 | 全局最低排放 vs 基准 | 零碳化溢价 |
|---|---|---|---|---|---|---|---|---|
| north | 8 | 8/8 | 64 | 8.82 亿元/年 | 111.7 tCO₂ | 0.0%（同点） | **0 tCO₂（-100%）** | **116.6%** |
| smallcity | 4 | 4/4 | 28 | 2.58 亿元/年 | 14.0 tCO₂ | 0.0%（同点） | 14.0 tCO₂（0%） | **58.3%** |
| south | 4 | 4/4 | 37 | 3.11 亿元/年 | 0 tCO₂（已零碳） | 0.0%（同点） | 0 tCO₂（-） | **13.4%** |

口径：成本 = 投资 LP 年化总成本 [CNY/yr]；排放 = 年碳排放 [tCO₂/yr]；零碳化溢价 =
（全局前沿零碳端点成本 − 全局成本最优）/ 全局成本最优；零碳端点 = 排放 ≤ 前沿最高排放 1%
（锚定前沿排放跨度而非基准排放——基准已近零碳时仍稳健）。

**关键发现**：

1. **16/16 变体全部 optimal、零不可行**——虚拟档组合空间无工程约束冲突（对比 xian 改造档
   27/42 optimal、15 个无高温源组合不可行：改造约束自动收敛可行域，见旧 S9 报告）。
2. **基准档（全开）三档均已在全局 Pareto 前沿的成本最优点上**（cost_improvement = 0%）。
   LP 连续容量空间隐式筛选的直接证据：多开技术不劣化成本——不经济技术自动归零（north 成本
   最优解中 water_source_hp/solar_thermal 零装机，smallcity 中新建 coal_chp 仅 0.7 MW）。
   变体遍历的价值不在"找到更便宜的组合"，而在**路线标签透明化 + 排放端点可及性**（D49 论证：
   输入 JSON → 输出容量对评审者不可见，技术路线标签使筛选过程透明）。
3. **零碳化溢价随存量深度单调上升**：south（新建）13.4%（与旧 S9 virtual-small 实测 ~15%
   一致）→ smallcity（存量 gas 100 MW）58.3% → north（存量 coal 300 + gas 200 MW）116.6%——
   "存量越重、脱碳越贵"，为答辩提供量化梯度。
4. **north 零碳可及性依赖新建技术集合**：water_source_hp=off 变体达 0 tCO₂（可再生占比
   92.5%），on 变体最低 111.7 tCO₂——排放最小点 LP 以 WSHP 置换部分生物质（6195→5519 MW），
   峰值日残留少量化石调度。存量 coal/gas 容量在零碳点**保留但停运**（existing_first 只要求
   容量下界，不要求出力）——"既有容量可闲置不可拆除"是存量转型档的脱碳路径。
5. **smallcity 决定性维度是 biomass_boiler**：关闭 biomass 后最低排放 124,743 tCO₂（+4 个
   数量级）、最低成本 +9~20%；coal_chp 开关几乎无影响（LP 成本最优点不建新煤）。
6. **south 决定性维度是 coal_chp**：关闭 coal 后成本最优点 +8.4%（3.37 vs 3.11 亿元）；
   air_source_hp 开关无影响（成本最优点零装机）——新建档"煤定成本、生物质定零碳"。

## 3. 全局前沿端点容量（关键点）

| 档 | 端点 | 成本 [亿元/年] | 排放 [tCO₂] | LCOH [CNY/MWh] | 装机构成 [MW] |
|---|---|---|---|---|---|
| north | 成本最优 | 8.82 | 413,089 | 384 | gas_boiler 778.8（新建为主）+ biomass 486.8 + 既有 coal 300 + ASHP 131 + electric 67.7 |
| north | 零碳 | 19.11 | 0 | 832 | biomass 6195.4 + 既有 coal 300/gas 200（闲置） |
| smallcity | 成本最优 | 2.58 | 23,076 | 402 | gas_boiler 222.6 + biomass 311.0 + coal 0.7 |
| smallcity | 近零碳 | 4.09 | 14.0 | 636 | biomass 1184.6 + 既有 gas 100（闲置）+ ASHP 11.3 |
| south | 成本最优 | 3.11 | 340,841 | 353 | coal_chp 397.2 + gas_boiler 255.8 |
| south | 零碳 | 3.53 | 0 | 401 | biomass 608.8 + gas_boiler 130.6（闲置）+ 可再生占比 82.3% |

## 4. 叙事点（赛题 L19）

"自动生成海量技术组合并筛选最优解集"全链路实测：**16 个离散技术组合（笛卡尔积自动枚举）
× 每变体 ε-约束 Pareto（n=15）→ 129 个全局非支配解**（64+28+37），三档全部 optimal。
离散层由网格枚举覆盖（含"存量不可退出"的显式拒绝实证），连续层由 LP 全局最优性保证，
聚合层由 `merge_pareto_frontiers` 跨变体非支配收敛——与旧 S9 xian 口径（42 组合 → 12 前沿）
一致的方法论，虚拟档提供无约束冲突的干净梯度：新建→存量转型的零碳化溢价 13.4% → 58.3% →
116.6%。

## 5. 可复现性

```bash
sbatch scripts/sbatch_exp_s9_screening.sbatch   # 数组 0-2 = north/smallcity/south
# 每单元：uv run python -m orchestration.experiments.screening_compare --scenario <tier> \
#   --variants '<网格 JSON>' --n-pareto 15 --op-timeout 1200
```

- 墙钟：north 1456s、smallcity 250s、south 1132s（SLURM cpu 分区，16 核/任务，~2-4s/次 LP）。
- 单测：`tests/test_scripts/test_screening_compare.py`（10 例：变体汇总/基准对比/零碳化阈值/
  错误隔离/维度校验）。
- 提交 sha：本报告随提交记录（运行期 meta.json git 字段：north/south = 0b87bcd、
  smallcity = 7faa3d3，dirty）。
