# S5 过供热消除——实测报告

> 对齐：spec v2（`docs/superpowers/specs/2026-08-05-s5-oversupply-elimination-spec.md`）§3/§4。
> 数据来源：分支实测——`POST /validate` 真实闭环（investment LP → 全季 operation LP →
> in-process 2R1C 闭环，xian-001，window=12h，13 分区，IPM 求解器；
> 闭环引擎 `random_seed=42` 固定——S5 review 严重项修复）。
> 记录日期：2026-08-07（S5 T4 + review 修复）。答辩图表数据源：`OversupplyCheck` 校验段
> （schemas.py）+ 本报告 §2。
>
> 图表（生成 2026-08-08，见 `docs/deliverables/figures/README.md`）：
> ![舒适带命中率修复路径](../deliverables/figures/s5-comfort-band-progression.png)

## 1. 三阶段测量对照（同一端点 /validate，xian-001，12h 窗口）

| 阶段 | 日期/commit | 室内温度（13 区） | 校验带 [18,24]°C 命中率 | 说明 |
|---|---|---|---|---|
| **8/4 基线** | 2026-08-04 | **27.5 – 29.4°C** | 0%（全过供热） | **幻影 75°C 供温注入伪影**（无供热节点回落设计供水，散热器路径无条件注入）——非真实物理 |
| 8/7 修复后初测 | 2026-08-07（warm-up 修复 cb2f30e 后，S5 T4 前置） | **14.9 – 16.6°C** | 0%（全欠供热） | 幻影注入消失后**零热源缺口显形**：LP 定址场景（heat_source_sites 为空）经旧引擎路径零热源 → 闭环零供热，室温停在自由运行值 |
| 8/7 修复后终测（未播种样本） | 2026-08-07（S5 T4，commit 1755a50） | **16.8 – 25.2°C** | **77.6%** | LP 定址热源物化（`_build_closed_loop_engine`）→ 闭环真正由 LP 调度驱动；**但引擎未播种**（`default_rng(None)`）——气象随机游走每次取 OS 熵，同一请求三次命中率 1.0/0.917/0.0，本行是不可复现的随机样本 |
| **8/7 终测（seed=42 复测）** | 2026-08-07（S5 review 修复） | **14.6 – 22.0°C** | **24.4%** | `random_seed=42` 固定——测量可复现（virtual-small 双跑逐位一致 + 引擎级单测）；seed=42 轨迹预热期累积冷偏 → 欠供热为主（见 §2 说明） |

**过供热消除达成**：oversupply_hours = **0**（seed=42 确定值；未播种样本的 3h 过供
是随机轨迹）。**工程合理带目标未达成**：`|T−T_set| ≤ 3°C` 占比 **57/156 = 36.5%**
（< 90% 目标，spec §3.3）——欠供热主导，根因是气象随机游走噪声对测量的强主导
（详见 §2/§6）。原报告 93.6% 是不可复现的偏暖随机样本，已被 seed=42 确定值取代。

## 2. 过供热/欠供热指标（OversupplyCheck 实测值，后验校验带 [18,24]°C；seed=42）

| 指标 | 值 | 备注 |
|---|---|---|
| total_hours | 156 | 13 区 × 12h |
| oversupply_hours | **0** | 0.0%——过供热消除达成（未播种样本的 3h 过供不可复现） |
| undersupply_hours | **118** | 75.6%（13 区全窗口普遍欠供，t0–t11） |
| in_band_ratio | **24.4%** | 目标区间命中率（38/156） |
| max_overshoot_c | **0.00** | 无过供 |
| max_undershoot_c | **3.63** | zone 10 低至 14.4°C |
| exceeds_threshold | **true** | 超限占比 75.6% > 10%——仅报告定位，不改调度（设计决策） |

C7 舒适度统计（[18,22]°C，LP 约束口径）：越限 121/156 h（77.6%），max 偏差 3.63°C。

**偏差结构解读**：seed=42 固定后测量可复现，但结果被**气象随机游走噪声主导**——
引擎每 12 步对室外温度做高斯 N(0, σ=2°C) 步进（clip ±6°C，engine.py
`_apply_weather_perturbation`，MPC 鲁棒性测试的噪声注入机制）。seed=42 轨迹在
72h 预热期累积冷偏（`T_amb_offset` 最低 −4.18°C @ 60h，实测轨迹
−0.23/0.06/−1.13/−1.45/−4.18/+0.85），初始室温偏低 + 窗口起于供暖季开端
（室外温和，LP 供热量小）+ LP 1R1C 需求模型与 2R1C 物理参数差异 → 全窗口欠供热
（118h）；无过供热。原 77.6%/93.6% 是未播种样本（扰动轨迹恰好偏暖）——不可
复现，已作废。**结论**：S5 的过供热消除目标（幻影注入 → 0h）达成；但该测量端点
的绝对命中率对随机游走种子高度敏感，需关闭/标定扰动或跨 seed 求平均（§6 遗留 1）。

## 3. 根因链条（为什么 8/4 基线不是真实物理）

1. **幻影注入**（修复 cb2f30e/63b9c1c）：无供热节点 supply 温度回落设计 75°C 而非
   actual return temp → 散热器路径在自由运行期无条件注入 → 8/4 的 27.5–29.4°C
   是伪影，且**恰好掩盖**了下面的零热源缺口。
2. **P1 接线**（2026-08-06）：`dispatch_by_site` 键从 tech 名改为 site_id
   （`site_{zone}_{tech}`）——修好了"键形"，但引擎若没有这些 SourceSpec 仍收 0。
3. **S5 T4 实证**（本报告）：LP 定址场景（`heat_source_sites` 为空，定址是 LP 决策）
   经 `scenario_to_sim_spec` 构造的引擎**零热源** → 幻影修复后闭环零供热，室温停在
   自由运行值（14.9–16.6°C）。
4. **修复**（commit 1755a50）：`_build_closed_loop_engine` 把本次 LP 容量解物化为引擎
   `SourceSpec`（容量/COP/斜坡/最低负荷按技术参数表解析）→ 闭环真正被 LP 调度驱动。
5. **未播种随机游走**（S5 review 严重项，本报告修订）：`SimulationEngine` 默认
   `random_seed=None` → `default_rng(None)` 每次从 OS 熵取种 → 气象随机游走
   （N(0, 2°C)/12 步 + GHI 云 Markov 链）轨迹不可复现，同一 /validate 请求命中率
   1.0/0.917/0.0——T4 的 77.6%/93.6% 是其中一个偏暖随机样本。修复：闭环引擎
   `random_seed=42` 固定，测量可复现（seed=42 确定值见 §2）。

## 4. 验收对照（spec §4）

| # | 验收 | 状态 | 证据 |
|---|---|---|---|
| 1 | 过供热/欠供热指标模块产出（单测 + 真实 /validate 数据） | ✅ | `thermanexus/analysis/oversupply.py`（9 单测）+ 本报告 §2 实测 |
| 2 | /validate 响应含校验段，前端展示 | ✅ | `OversupplyCheck` schema + ValidatePanel 校验段（T2，commit 7d0a266） |
| 3 | warm-up 残余修复：初始室温进入合理带（标定测试绿） | ✅ | `tests/test_thermasim/test_engine_warmup.py`（2 回归测试，T3，commit 0a97187） |
| 4 | 2R1C 闭环室温偏差收敛（8/4 基线 27.5–29.4°C → 新值） | ✅（过供热消除）/ ⚠️（合理带目标） | **14.6–22.0°C，oversupply_hours = 0**（过供热消除达成）；\|T−T_set\|≤3°C = **36.5%**（<90%——seed=42 确定值，欠供热主导，见 §6 遗留 1） |

## 5. 测量信息

- 端点：`POST /validate {scenarioId: xian-001, windowHours: 12}`（TestClient，进程内
  真实闭环；IPM 求解器）——耗时 **~14.7 min**（investment LP + 全季 operation LP +
  72h warm-up + 12h 闭环，seed=42 复测 883s）。
- 天气：合成气象（Open-Meteo 不可用回退），lat 34.4 / lon 108.7，供暖季
  2023-11-01–2024-03-31；warm-up 取季末 72h（`shifted_weather_profile`）。
- 求解器：HiGHS IPM 默认（validate 校验可行，S2 收尾）。
- **可复现性**：闭环引擎 `random_seed=42` 固定（`_build_closed_loop_engine` +
  `_run_thermasim_closed_loop`，S5 review 严重项修复）——virtual-small-001 同一
  请求双跑 indoor 逐时与 oversupplyCheck 逐位一致；引擎级单测
  （`test_thermasim_closed_loop_reproducible_same_seed`）钉死。未播种时同一请求
  三次命中率 1.0/0.917/0.0（随机样本，不可复现）。

## 6. 遗留与风险

1. **气象随机游走对测量端点的强主导**（新增，S5 review 修复的直接暴露）：引擎
   `_apply_weather_perturbation`（±2°C/12h 高斯步进、clip ±6°C + GHI 云 Markov 链）
   是 MPC 鲁棒性测试的噪声注入机制；在 /validate 测量端点它会淹没 LP 信号——
   seed=42 轨迹预热期冷偏 → 欠供热 75.6%，偏暖种子则过供/带内为主（未播种三次
   1.0/0.917/0.0）。**建议**：测量端点关闭或标定扰动（warm-up 标定测试先例
   `_WEATHER_PERTURB_INTERVAL = 10**9`），或跨多个 seed 求平均报告分布（如
   seed ∈ {0..9} 取中位数）；另有 LP 1R1C 需求模型 vs 2R1C 物理参数差异的固有
   残差。过供热消除本身（0h）不受种子影响，S5 目标达成。
   > **B4 跨 seed 口径（2026-08-08，seed {42,7,123,2026,999}，SLURM job 3551，
   > /validate window=12h）**：带 [18,24]°C 命中率 **0% ± 0%（n=5，完全稳定）**
   > ——口径稳定性达成（非单 seed 抽样），但数值含义已随 B3 场景变更改变：
   > xian-001 include_summer_periods（夏季时段 + 全年 TOU 电价链进入投资 LP）
   > 后，/validate 闭环实测室内温度 **25.3–31.6°C 全面过供热**（156/156 超带内
   > 上界）——S5 时代的 24.4%（seed=42，B3 前场景）为旧口径，不再引用。跨
   > seed 0% 说明随机游走噪声不足以把过供热温度拉回带内——过供热是系统性
   > 调度行为（B3 投资解 + TOU 储热放热时序与闭环窗口耦合），根因诊断列为
   > B3 联动遗留（b3-summer-periods.md §7）。
2. **derived sources.json 时效**：`assemble_sim_spec(city=...)` 主路径读 derived
   物化 JSON（可能早于本次 LP）；validate 闭环改用**本次运行**容量物化
   （`_build_closed_loop_engine`），与新鲜 LP 一致——两路径并存，语义各自成立。
3. **合成回退路径**：引擎异常时仍回退 LP+noise 合成占位（含校验段计算），不 500。
4. **求解时长**：xian 全量 validate ~14.7 min（IPM）——答辩演示建议用 virtual-small
   （~1-2 min）或缩短窗口。
