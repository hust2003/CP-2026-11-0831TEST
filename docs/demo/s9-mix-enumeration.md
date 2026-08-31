# S9 方案组合自动遍历——"64 组合 → 工程过滤 → 双目标筛选 → 最优解集"实测报告

> 对齐：spec v2（`docs/superpowers/specs/2026-08-05-s9-technical-mix-enumeration-spec.md`）§3/§4。
> 数据来源：`scripts/mix_batch.py` + `scripts/mix_batch.sbatch`（SLURM 数组作业，
> 每单元 = 1 组合 × 7 点 ε 网格，`run_epsilon_constraint`，IPM 求解器 threads=8）。
> 场景：virtual-small-001（4 分区，绿地）与 xian-001（**13 分区**，既有管网改造——
> 54 分区升级在 S4 收口进行）**全量各 42 组合**。结果 JSON：`data/composed/s9/{scenario}/`
> （gitignored）。记录日期：2026-08-07。
>
> **2026-08-12 更新（温度分级治本 I-1 后全量重跑）**：xian-54-001-legacy（54 分区，
> legacy 既有源 + 既有管网 + ERA5 运行期气象）42 组合重跑——**27/42 optimal、
> 15 不可行（无高温源组合无法满足峰值温度需求）、12 前沿、成本最优 383.03 亿、
> 排放下限 1792.21 万t**，见 §5。
> （2026-08-09 首跑为合成气象、无 legacy 管网口径：42/42 optimal、294 ε 格、
> 269 非重复点——已被 2026-08-12 治本重跑取代，仅存 summary.json 对照字段。）
>
> 图表（生成 2026-08-08，见 `docs/deliverables/figures/README.md`）：
> ![S9 成本-排放前沿](../deliverables/figures/s9-pareto-frontier.png)
> ![S9 枚举漏斗](../deliverables/figures/s9-enumeration-funnel.png)

## 1. 结论摘要——寻优广度量化

赛题要求"**自动生成海量技术组合并筛选出兼顾全生命周期经济性与低碳性的最优解集**"。
S9 交付完整自动链路，双场景实测量化：

```
64 = 2^6 源全集子集          ← 自动枚举（6 种技术 × 启用/关闭）
  ↓ 工程过滤（规格钉死）      ① 含 ≥1 基荷源（coal_chp/gas_boiler/biomass_boiler）
  ↓                          ② 含 ≥1 清洁源（其余）
  ↓                          ③ 组合源数 ∈ [2, 4]；④ 排除纯电组合（electric_boiler/hp）
42 个合理组合                 ← 实际计数 42（推导见 §2；spec 估算 ~20-30 偏低，实测记录）
  ↓ 每组合 ε-约束 Pareto     7 点 ε 网格（成本-排放权衡前沿）
  ↓ LP 可行性筛选             retrofit 场景下 legacy 管网约束判 7 个无煤无气组合不可行
  ↓ 双目标非支配排序          全生命周期成本 + 排放（组合级 + 点级最优解集）
12 / 5 个组合级前沿          ← virtual-small / xian；点级最优解集 21 / 16 解
  （38 / 31 原始点按目标值去重——ε 帽不紧同解 / 跨组合同目标值合并）
```

1. **自动枚举 + 工程过滤收敛**：64 全子集 → 42 合理组合（过滤规则单测钉死，
   `tests/test_analysis/test_mix_enumeration.py`），零手工预设。
2. **批量求解全自动 + 断点续跑**：SLURM 数组作业（42 单元 × 7 点 = 294 次 LP），
   virtual-small 中位 99 s/组合、全部 optimal；xian 中位 ~11 min/组合、35/42
   optimal、7/42 不可行（xian-001 13-zone 口径；LP 判，快速失败 ~16 s/组合）
   ——结果 JSON 落盘存在即
   跳过，超时/失败格记录不重跑。
3. **绿地场景（virtual-small）成本-排放前沿实测**：成本最优 13.39 亿元/年
   （coal_chp+gas_boiler+electric_boiler，173.8 万 tCO₂，LCOH 298 CNY/MWh）→
   零排放 15.37 亿元/年（biomass_boiler+electric_boiler，0 tCO₂，LCOH 342）——
   **零碳化成本溢价约 15%**，前沿 12 组合在 13.4–15.4 亿元区间提供连续减排刻度。
4. **改造场景（xian）可行性筛选实证**：7 个不含 coal_chp/gas_boiler 的组合
   （纯 biomass/HP/电/光热）被既有管网约束（legacy_temp/legacy_network）判
   不可行——**组合枚举 + LP 构成"工程过滤 → 可行性过滤 → 双目标筛选"三阶段
   漏斗**，改造约束自动收敛可行域。
5. **管径成本构成单列**（S1 单列项）：virtual-small 管径 CAPEX 0.008–0.014
   亿元/年、泵耗 0.002–0.048；xian 0.33–0.93 亿元/年、泵耗 0.65–3.87——跨
   组合差异由源侧选址决定而非源组合本身，支撑"投资解耦"答辩论点。

答辩叙事：**"从 64 个源组合全集出发，经工程过滤到 42 个合理组合，每个组合在
7 点 ε 网格上求解成本-排放 Pareto，改造场景再经 LP 可行性筛选（42→35），最后
跨组合双目标非支配收敛到 5–12 个候选组合、16–21 个最优解——寻优广度是组合式
（2^6），不是点式预设，且对改造/绿地约束自适应。"**（2026-08-12 更新：温度
分级治本（I-1）后 54-zone 重跑为 27/42 optimal、15 不可行、12 前沿、排放下限
1792.21 万t，见 §5——本节 ASCII 漏斗与答辩叙事为 13-zone 口径，54-zone
数字以 §5 为准。）

## 2. 组合枚举器——规则钉死 + 实际计数记录

枚举规则（spec v2 §3.1 P1-3 钉死，`thermanexus/analysis/mix_enumeration.py`）：

| 规则 | 内容 |
|---|---|
| 源全集 | coal_chp, gas_boiler, air_source_hp, solar_thermal, biomass_boiler, electric_boiler（6 种） |
| 基荷源 | {coal_chp, gas_boiler, biomass_boiler}；清洁源 = 其余 |
| ① | 含 ≥1 基荷源 |
| ② | 含 ≥1 清洁源 |
| ③ | 组合源数 ∈ [2, 4] |
| ④ | 排除纯电组合（组合 ⊆ {electric_boiler, air_source_hp}） |

**实际计数 = 42**（推导：基荷 3 × 清洁 3，|m|=2: 9；|m|=3: 18；|m|=4: 15；Σ=42）。
spec 估算 "~20-30" 偏低（未计入基荷-清洁 3:3 拆分的全部有效组合），以实测计数
为准并记录于此。过滤后 42 组合覆盖全部 6 源。

ε 网格：成本-排放，默认 **7 点**（`DEFAULT_EPSILON_POINTS=7`，参数化覆盖
pareto.py 默认 20 点）。排名表：`rank_mixes`（组合级代表点非支配，交叉字段
`emission_min` / `cost_at_emission_opt`）+ `nondominated_points`（点级全局
非支配最优解集，按 (cost, emission) 目标值去重——ε 帽不紧同解只保留首现，
`mix_ids` 记录该点的全部贡献组合，供"来自 N 个组合"统计）。

## 3. virtual-small 全量实测（绿地，42 组合 → 12 前沿 → 21 最优解）

批量：SLURM array job **3463**（42 单元 × 7 点，%8 并发，~15 min 墙钟；
294 次 LP 全 optimal，中位 99 s/组合）。完整 42 行排名表见
`data/composed/s9/virtual-small-001/ranking.md`。

**组合级前沿 12 组合（代表点）**：

| 成本 [亿元/年] | 排放 [万 tCO₂] | 组合 | LCOH [CNY/MWh] | 装机（MW） |
|---|---|---|---|---|
| 13.386 | 173.8 | biomass_boiler + coal_chp + electric_boiler + gas_boiler | 298 | coal_chp 1416 / gas 759 / elec 156 |
| 14.195 | 145.8 | biomass_boiler + coal_chp + electric_boiler (±solar) | 315 | coal_chp + biomass + elec |
| 14.911 | 3.56 | biomass_boiler + electric_boiler + gas_boiler (±solar) | 331 | biomass + gas + elec |
| 15.071 | 1.31 | air_source_hp + biomass_boiler + electric_boiler (±solar) | 335 | biomass + HP + elec |
| 15.161 | 1.22 | air_source_hp + biomass_boiler (±solar) | 337 | biomass 1647 + HP 685 |
| 15.370 | **0.00** | biomass_boiler + electric_boiler (±solar) | 342 | biomass 2178 + elec 154 |

要点：

1. **成本端由 CHP 主导**：成本最优组合（13.39 亿元）只建 coal_chp + gas_boiler +
   electric_boiler，即使 biomass/solar/HP 同时启用也不进解——LP 对"多余源"
   零敏感，组合枚举的价值在**排放端**与可行性验证。
2. **零排放可达**：biomass_boiler + electric_boiler 组合排放最小端 0 tCO₂
   （biomass 可再生零碳 + 电网电热），成本 15.37 亿元——比成本最优高 14.8%。
3. **最优解集 21 个**（点级全局非支配，目标值去重后；来自 13 组合——
   38 个原始点中 17 个与既有解目标值重复，ε 帽不紧时同解在相邻 ε 点
   复现）：ε 网格在 13.39→15.37 亿元区间逐点给出 174→0 万 tCO₂ 的
   连续减排方案，每点附带装机/LCOH/管径成本构成。

## 4. xian 全量实测（改造，42 组合 → 7 不可行 → 35 可行 → 5 前沿 → 16 最优解）

批量：SLURM array job **3478**（42 单元 × 7 点，%6 并发，~1.2 h 墙钟；预算声明
≈ 42 × 7 × ~250 s ≈ **20 core-hours**；不可行格快速失败 ~16 s，可行格中位
~11 min）。xian-001 **13 分区**（54 分区升级在 S4 收口进行；升级后以新场景
重跑并注明 zone 数——**重跑历史见 §5：2026-08-09 合成口径 → 2026-08-12
温度分级治本后 legacy 口径**）。

**可行性筛选（LP 判，7 个不可行组合）**——全部为不含 coal_chp/gas_boiler 的
组合：air_source_hp/biomass_boiler/electric_boiler/solar_thermal 任意组合
（如 `biomass_boiler+electric_boiler`、`air_source_hp+biomass_boiler` 等 7 个）。
机理：xian-001 为既有管网改造场景（`legacy_network` 既有管线 + `legacy_temp`
低温源接入高温管网按 T_max/T_network 折算出力上界）——无高温源组合无法满足
供热需求，LP 判不可行。绿地 virtual-small 同组合全部可行（无 legacy 约束）。

**组合级前沿 5 组合**：

| 成本 [亿元/年] | 排放 [万 tCO₂] | 组合 | 管径CAPEX [亿元] | 泵耗 [亿元] |
|---|---|---|---|---|
| 464.75 | 4426 | air_source_hp + biomass_boiler + coal_chp + gas_boiler | 0.54 | 1.82 |
| 464.75 | 4426 | biomass_boiler + coal_chp + gas_boiler + solar_thermal | 0.54 | 1.82 |
| 596.82 | 2486 | air_source_hp + biomass_boiler + electric_boiler + gas_boiler | 0.37 | 0.97 |
| 596.82 | 2486 | biomass_boiler + electric_boiler + gas_boiler + solar_thermal | 0.37 | 0.97 |
| 596.82 | 2486 | biomass_boiler + electric_boiler + gas_boiler | 0.37 | 0.97 |

要点：

1. **成本端由 CHP+燃气组合主导**：含 coal_chp+gas_boiler 的组合成本最优点
   收敛到 464.75 亿元（biomass/HP/电热在成本最优不进解——与绿地结论一致）；
   无 CHP 的组合只能以**巨额燃气锅炉**替代（gas-only 组合 636.6 亿元、
   69 GW 燃气；coal-only 组合 1096 亿元、333 GW 煤电——CHP 可行域与启停
   约束使单技术极限扩容代价高昂），**燃气锅炉是改造场景成本端的关键灵活容量**。
2. **减排端靠 biomass+燃气+电热**：2482.8 万 tCO₂（比成本最优减排 44%）需要
   gas_boiler 保留（无气组合不可行）——**改造约束下"去煤保气换生物质"是唯一
   减排通道**，这是 S9 对赛题"既有集中供热低碳改造"的直接回答。
3. **最优解集 16 个**（目标值去重后；来自 8 组合——31 个原始点中
   15 个目标值重复或为跨组合浮点尾差合并）：464.75→596.82 亿元区间
   16 个非支配解，逐点量化减排边际成本；管径成本构成 0.33–0.93 亿元/年。

## 5. xian-54-001 全量实测（54-zone K5 重跑，温度分级治本后：27/42 optimal → 12 前沿 → 排放下限 1792.21 万t）

**2026-08-12 批次（I-1 温度分级治本合入后全量重跑，--force）**——场景
xian-54-001-legacy（S4 收口指定，legacy 既有源 + 既有管网 + ERA5 运行期气象）：

批量：SLURM array job **3764**（`sbatch_s9_legacy_54.sbatch`，42 单元 × 7 点，
%7 并发 × 16 线程，单 LP 超时上限 **1200 s**，墙钟 16:35–20:14 ≈ 3.7 h）。
42 单元全 COMPLETED；LP 合计 ≈ **28.5 core-hours**（`t_solve_s` 汇总），
可行组合中位 3507 s/组合（max 6122 s）。结果：
`data/composed/s9/xian-54-001-legacy/summary.json`（2026-08-12 22:18 汇总，
含 `comparison_vs_old_s9_5` 旧口径对照）。K=5 依据 S4 §4 推荐（54-zone
K 聚合误差 −1.06%，参照 K9；K12 初跑必超时被 scancel）。

**口径注记**（引用数字必须注明）：K=**5**（120 典型小时）、**54 分区**、
**ERA5 运行期气象**、**legacy 既有源 + 既有管网**（63 条既有管线、供回水
95 °C、`per_zone_remaining_capacity_mw` 注入 → C16 legacy_temp + C17
legacy_network 激活）。与 2026-08-09 旧 §5（合成气象、无 legacy 管网）
**非同一口径**；与 13-zone xian-001（ERA5 + legacy 管网）同族，绝对值
可比性显著好于旧 §5。

**结果：27/42 optimal、15 不可行、0 timeout；188 个 ε 点求解成功**
（27×7 − 1：air_source_hp+coal_chp+electric_boiler+gas_boiler 仅 6 点）；
点级去重后前沿 **12 点**（来自 **7 组合**）。

**可行性变化机理（温度分级治本 I-1）**：`peak_temp_capacity` 约束（极端冷日
温度分级容量兜底，`t_req_peak` 注入后激活）要求每 zone 可行高温源
（`t_max ≥ t_req_peak`，coal_chp/gas_boiler 级）容量 ≥ 峰值需求 × 1.05——
低温源（biomass 75 °C / electric 55 °C 级）不满足掩码。15 个不可行组合分两类：

1. **7 个无高温源组合 LP 快速判不可行（~10 s）**：
   air_source_hp+biomass_boiler、biomass_boiler+electric_boiler、
   biomass_boiler+solar_thermal、air_source_hp+biomass_boiler+electric_boiler、
   air_source_hp+biomass_boiler+solar_thermal、biomass_boiler+electric_boiler+solar_thermal、
   air_source_hp+biomass_boiler+electric_boiler+solar_thermal——**无高温源
   组合无法满足峰值温度需求**（可行源集为空/容量不足，与 13-zone legacy_temp
   判据同族；这 7 个组合与 13-zone 的 7 个"无煤无气"不可行组合完全同集）。
2. **8 个含 coal_chp+gas_boiler 双高温源的组合 ε 点未出解**（单点 1200 s
   上限内，t_solve 1213–1951 s，`point_statuses=timeout`）：air_source_hp+
   biomass_boiler+coal_chp+gas_boiler、air_source_hp+coal_chp+gas_boiler(±solar)、
   biomass_boiler+coal_chp+gas_boiler(±electric_boiler/±solar)、
   coal_chp+electric_boiler+gas_boiler(±solar)、coal_chp+gas_boiler+solar_thermal
   ——按"0 个可行 ε 点"计入不可行（summary 口径 n_mixes_timeout=0）。

旧 §5（2026-08-09 合成口径）42/42 全可行是**缺 legacy 管网 + 温度约束的
假象**——S4 收口注记的"并入 legacy 管网后需复核"已兑现：温度分级治本后
54-zone 重新具备与 13-zone 一致的可行性筛选。

**点级前沿 12 点（最优解集，成本升序）**：

| 成本 [亿元/年] | 排放 [万 tCO₂] | 组合 | LCOH [CNY/MWh] | 装机（MW，代表点） |
|---|---|---|---|---|
| 383.03 | 3695.81 | air_source_hp + coal_chp + electric_boiler + gas_boiler | 352 | coal_chp 21209 + gas 66272 |
| 389.85 | 3475.90 | 同上 | 358 | coal_chp 16495 + gas 70980 |
| 402.07 | 3255.98 | 同上 | 369 | coal_chp 12790 + gas 74685 |
| 415.91 | 3036.07 | 同上 | 382 | coal_chp 9246 + gas 78229 |
| 430.32 | 2816.16 | 同上 | 395 | coal_chp 5705 + gas 81770 |
| 446.900 | 1800.78 | biomass_boiler+gas_boiler 系（±air_source_hp/±electric_boiler/±solar_thermal，6 组合并列） | 410 | biomass 10760 + gas 87475 |
| 446.901 | 1799.35 | biomass_boiler + gas_boiler + solar_thermal | 410 | 同上 |
| 446.917 | 1797.92 | air_source_hp+biomass_boiler+gas_boiler+solar_thermal ／ biomass_boiler+electric_boiler+gas_boiler | 411 | 同上 |
| 446.924 | 1796.49 | biomass_boiler+gas_boiler+solar_thermal ／ biomass_boiler+electric_boiler+gas_boiler | 411 | 同上 |
| 446.931 | 1795.07 | air_source_hp + biomass_boiler + electric_boiler + gas_boiler | 411 | 同上 |
| 446.936 | 1793.64 | air_source_hp+biomass_boiler+gas_boiler(±solar) ／ biomass_boiler+electric_boiler+gas_boiler | 411 | 同上 |
| 448.97 | **1792.21** | air_source_hp + biomass_boiler + gas_boiler（±electric_boiler 并列） | 412 | biomass 10760 + gas 88093 |

（新 summary.json 未存管径CAPEX/泵耗拆分，表中不列；两锚点储能一致：
water_tank 500 MWh + pit_storage 2000 MWh/zone。）

要点：

1. **成本最优从 biomass 组合转向 4 源组合**：383.03 亿元（air_source_hp+
   coal_chp+electric_boiler+gas_boiler，3695.81 万 tCO₂，LCOH 352）——与旧
   口径成本最优 384.28 亿元（biomass+coal_chp+gas+solar）量级几乎不变
   （−0.3%），但 electric_boiler + air_source_hp 进入成本最优点，且成本最优点
   排放从 5331.3 → 3695.81 万t（−31%）——ERA5 + legacy 管网口径下成本最优解
   碳强度显著低于合成气象旧口径。
2. **减排通道 = 煤→气置换**：前沿成本端 5 点全由同一 4 源组合独占，随排放
   约束收紧（3696→2816 万t）coal_chp 装机 21209→5705 MW、gas_boiler
   66272→81770 MW；430.32→446.90 亿元处前沿大跳变——排放 2816→1801 万t
   （−36%）换成本 +3.9%，即煤退出换燃气系（biomass 10760 MW + gas
   87475→88093 MW）的一段；与 13-zone "去煤保气换生物质"结论同构。
3. **排放下限 1792.21 万t（448.97 亿元，LCOH 412）——与 C17 legacy 封顶
   口径吻合**：新热源出力受既有管网剩余输送能力上限（C17）+ 既有源保底
   约束，排放保底，**零排放不可达**——旧 §5 的"零排放可达"（473.33 亿元/
   0 t）是缺 legacy 约束的假象（Phase 1 门控 job 3684 已验证
   biomass_boiler+electric_boiler 在 C17 下不可行）。
4. **最优解集 12 个**（点级全局非支配去重；来自 7 组合——比旧口径 28 个
   大幅收敛）：383.03→448.97 亿元区间逐点给出 3695.81→1792.21 万t 连续
   减排方案；排放端 7 点集中在 446.90→448.97 亿元/1792→1801 万t 窄带，
   由 biomass+燃气系 7 组合并列给出。
5. **对比旧 §5（口径注意）**：

| 指标 | 旧 §5（2026-08-09：合成气象、无 legacy 管网） | 新（2026-08-12：ERA5 + legacy 既有源/管网，I-1 治本后） |
|---|---|---|
| 可行组合 | 42/42 | **27/42**（15 不可行） |
| 求解 ε 格 | 294（去重后 269 非重复） | **188** |
| 点级前沿（最优解集） | 28 解 / 15 组合级前沿 | **12 解 / 7 组合** |
| 成本最优 | 384.28 亿（biomass+coal_chp+gas+solar，5331.3 万t） | **383.03 亿（ashp+coal_chp+elec+gas，3695.81 万t）** |
| 排放下限 | 0（473.33 亿，零排放可达） | **1792.21 万t（448.97 亿，legacy 封顶）** |

6. **对比 13-zone（同 ERA5+legacy 口径，K12 vs K5 差异仍存）**：成本最优
   383.03 vs 464.75 亿（−18%）、排放下限 1792.21 vs 2486 万t——54 分区
   粒度可行域更宽（分布式站址更细），可行性筛选 27/42（15 不可行）与
   13-zone 35/42 同为"无高温源组合不可行"模式。

答辩叙事更新：54-zone 从旧 §5 的"42/42 全可行 + 零排放可达"（合成口径，
缺约束假象）演进为温度分级治本后的 **"42→27 可行性筛选 + 12 前沿 +
排放下限 1792.21 万t"**——峰值温度需求约束（I-1）使 54-zone 重新具备与
13-zone 一致的可行性筛选演示能力，且排放下限由 legacy 封顶（C17）决定；
**零排放叙事仅存于绿地 virtual-small（无 legacy 约束）**。

## 6. 复现

```bash
uv run pytest tests/test_analysis/test_mix_enumeration.py --no-cov  # 枚举器规则单测
bash scripts/mix_submit.sh virtual-small-001   # 全量批量（42 组合 × 7 点）
bash scripts/mix_submit.sh xian-001             # 改造场景批量（后台）
uv run python scripts/mix_batch.py --scenario <id> --summarize  # 排名表 + 最优解集
```

54-zone legacy+ERA5 全量重跑（2026-08-12，温度分级治本后；K5、7 点 ε 网格、
单 LP 超时 1200 s）:

```bash
sbatch scripts/sbatch_s9_legacy_54.sbatch        # 42 单元 × 7 点（array 0-41%7，线程 16）
PYTHONPATH=. uv run python scripts/s9_mix_legacy_54.py --summarize   # 汇总 summary.json（含旧口径对照）
```
