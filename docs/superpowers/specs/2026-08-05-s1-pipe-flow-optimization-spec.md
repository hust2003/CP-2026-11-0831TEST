# S1 Spec — 优化核心网络表示重构：显式管段流（D57 实施）

> 日期: 2026-08-05 | 修订: 2026-08-05 v2（审阅 4 组全通过后修订：P0×2 公式修正、P1×7 语义钉死）
> 总设计: docs/superpowers/specs/2026-08-05-network-restructure-design.md | 决策: DECISIONS.md D57
> 执行: SDD + worktree 双审

## 1. 目标

替换 `x_transfer(T,Z,Z)` 区对抽象为**显式管段流 q±(T,P)**，实现：节点流平衡（Kirchhoff I）、
管径决策入目标（峰值变量 w_p + SOS2 造价表，连续隐式）、压降依赖泵耗、存量管固定 + 新建
并行管、水力反馈环降级为验证层。

## 2. 范围

**做**：`optimization/` 网络表示 + 目标重构、`api/routes/hydraulic.py` 降级、测试重写、4 城与
virtual-small 回归。
**不做**（后续 spec）：forge 造价表生成器封装（S2，本 spec 在模型层内置纯函数表生成）、
一级网语义分区（S3）、SLURM 标定（S4）、跨季节储热（S6）。

## 3. 数学规格

### 3.1 集合与变量

```
P = 管段索引集（= 场景 pipes 列表按序索引；同 from/to 多条目合法 = 多管，backlog #2 落地）
P_new ⊆ P（is_existing=False 的管段）、P_old ⊆ P（存量，管径固定）
对每 p: src(p), dst(p), length_m, diameter_mm(初始), is_existing, loss_p

新变量：
  q⁺_p,t, q⁻_p,t ∈ ℝ+     有向流 [MW]（q⁺: src→dst；q⁻: dst→src）
  w_p ∈ ℝ+                峰值总流量（设计工况）[MW]
删除：x_transfer(T,Z,Z), x_transfer_delivered(T,Z,Z)
保持：x_out, x_charge/x_discharge/x_soc, x_new, 温降等
```

索引键连带面（P2-20）：现以 (from,to) 键的 `m.P`/`pipe_length`/`pipe_heat_loss_coef`
（_base_model.py:153/550-567）全部改为 P 索引；消费者连带清单：C2（thermal_balance）、
C14（cascade）、C18（substation）、solver、hydraulic 路由、6 个测试文件。

### 3.2 约束族重定义

**节点流平衡（C2 泛化，Kirchhoff I）**——`constraints/_thermal_balance.py` 重写核心：

```
∀t, z:  Σ_{p: dst(p)=z} q⁺_p,t·(1−sl_z) − Σ_{p: src(p)=z} q⁺_p,t      ← q⁺ 到达 z 折换热站损，出发全额
      + Σ_{p: src(p)=z} q⁻_p,t·(1−sl_z) − Σ_{p: dst(p)=z} q⁻_p,t      ← q⁻ 对称
      − Σ_{p: src(p)=z} loss_p                                        ← 管损单扣（常数，扣 src 端）
      + Σ_i x_out[i,z] + Σ_s (x_dis−x_chg)[s,z] = demand[t,z]
```

- **管损单扣（P0-1 修正）**：loss_p 为每管常数，**只扣一端一次**（上式扣在 src 端；
  零流量时亦扣——与现状 C4 语义一致：现状 delivered=gross−loss 入端扣、出端不扣）。
  早期草案的双扣版本（两端各扣 loss）破坏能量守恒（Σ_z balance = Σ源 − **2**·Σloss − Σdemand），
  已废弃。全局守恒断言（测试）：`Σ_z balance = Σ_i x_out − Σ_p loss_p − Σdemand`。
- **sl_z = 换热站热损因子（P1-5 平移）**：现状 C2 入端 `inflow −= inflow·_substation_loss[z]`
  （_thermal_balance.py:59-60）——到达端管流折减 (1−sl_z)，出发端不折。
- `loss_p = U·L·(T_avg−T_ground)/1e6`，T_avg 沿用现状（C4 热损公式平移，_network.py:44-56）。

**峰值/管容**——新增工厂 `constraints/_pipe_flow.py`：

```
∀p, t:  w_p ≥ q⁺_p,t + q⁻_p,t
```

w_p 即设计管径的驱动变量（峰值定径），无需额外 vel_cap 约束——逐时流量不可能超峰值。
**容量约束作用域（P1-4 钉死）**：
- 投资 LP：P_old 硬约束 `q⁺+q⁻ ≤ vel_cap(p)`（按现状管径、v_max 按 §9.6 双指标分段，
  见 P2-14）；P_new 由 SOS2 表内生保证（w_p 单调成本 → 表容量 ≥ 逐时流）
- 运行 LP：**全管恒硬** vel_cap（P_new 按投资层定径回填后的管径；无投资解时按场景管径）
- P_old 的 v_max 双指标（P2-14）：DN≥400 → v≤3.5；DN<400 → R≤300 Pa/m 反解 v 上限
  （≈2.5 @DN150），不统一用 3.5

**C4 管损**：删除独立 C4 约束（语义并入节点平衡的入端扣损）。registry 中 C4 移除。

**C14 cascade**——`_cascade.py` 平移：

```
transfers_in[t,z] = Σ_{p: dst(p)=z} q⁺_p,t + Σ_{p: src(p)=z} q⁻_p,t   （毛流量，语义同现状）
```

**C17 legacy**——`_legacy_network.py`：**无管流引用（P1-7）**——仅 zone 级 `_legacy_capacity[z]`
约束（_legacy_network.py:40-47），**不受重构影响，不修改**。原 spec 的"变量替换"表述废弃。

**C18 substation**——`_substation.py`：`x_transfer_delivered` 引用 → 对应方向扣损净入流
（与节点平衡同口径），结构不变。

**C13 温降、C6 品位、C1/C5/C16 源约束**：不变。

**C11 电力平衡（P2-16）**：泵耗不再走 C11 折算，改在 **cost 目标显式泵耗成本项**（§3.3，
顺带解决存量管与无电网源场景下泵耗缺失）；C11 保留电力平衡其余部分。

### 3.3 目标新增（`objectives.py`）

**对向流互补正则**（纯 LP 实现对向流互斥，零 MILP）：

```
+ w_reg · Σ_p,t L_p·(q⁺_p,t + q⁻_p,t)      w_reg = 1e-3 CNY/(m·MW·h)，不乘 _operating_scale（P2-10）
```

论证（审阅确认）：对固定净流，正则成本 = L·(|净流| + 2·min(q⁺,q⁻))，min=0 时最小——
任意 w_reg>0 均严格排序对向流拆分；w_reg 只是失真控制参数（量级 ~0.03% 目标）。

**管径 CAPEX + 泵耗年成本（SOS2 双列表，投资 LP）**：

```
造价表生成（模型层纯函数 _pipe_cost_table(p)）：
  对每新建管 p，DN 档位表（18 档至 1600，与 S2 单源化模块同源）：
    w_k = 该档容量（双指标：DN≥400 → v=3.5；DN<400 → R≤300 Pa/m 反解，与 §9.6 一致）
    capex_k = pipe_cost_CNY_per_m(DN_k) × L_p     （600 + 2.0·D，S2 单源化模块）
    pump_k  = w_k/(cp·ΔT)·ΔP_k/ρ · H_equiv/η_pump · price_elec_avg   （P0-2 修正：含 /ρ）
              ΔP_k = R_k × L_p（R = λ/d·ρv²/2，λ=0.11(K/d+68/Re)^0.25，K=0.5mm，S2 单源化）
              H_equiv = 年等效满负荷小时（默认 8760×0.4=3504，参数化；"量级合理、S4 标定"，
              非严格上界——w_p 是典型日 max 可能低于全时序真峰值，P2-18）
              price_elec_avg = economic.electricity_price_CNY_per_MWh（P2-11）
  LP 项：+ Σ_{p∈P_new} [capex 年化 + pump]  ← SOS2(w_p) 双列，单变量分段
存量管（P_old）：无造价项；泵耗并入全局泵耗项（§3.3 运行口径，投资 LP 亦含存量管泵耗，
解决 P2-16 缺失）
```

**SOS2 实现（P1-1 修订，2026-08-06 实测驱动）**：`pyo.SOSConstraint` + HiGHS
（appsi_highs 与 legacy 均实测 `NotImplementedError`，Pyomo 6.10.1）→ 采用**增量 δ 公式
+ 排序二进制**（与 PiecewiseLinear1D 语义等价的 SOS2 精确重写：`w_p = w_0 + Σδ_k·Δw_k`、
排序链 `δ_{k+1} ≤ z_k ≤ δ_k`，断点插值精确；capex/pump 双列共享同一 δ 链）。
含管径表的模型为 **MIP（二进制分段变量，无连续整数变量）**——架构 D51-D54 的
"纯 LP + SOS2"口径以此形态落地；求解器 HiGSS 不变。

**求解路径（架构偏差，2026-08-06 明示知情）**：精确 SOS2 MIP 在 HiGHS 上不可行
（virtual-small 实测：根松弛 LP ~26s/节点 + 凹成本端点弦结构 gap ~14% 无法用割收紧，
600s 无法收敛；外延锚点凸包使根松弛下界更平）→ `solver.py` 以**定径不动点（SLP）**
替代：松弛 LP 定径 → 固定管径段 → 再优化，2-3 轮收敛（~41s vs 纯 LP 基线 ~20s，
符合 P2-8"上涨、S4 标定"预期）。收敛解**可行**（z 积分、容量绑定 w_p=峰值流、PWL
精确计费）但**仅本地最优**（全局最优性未证明；管成本占目标 ~0.4%，P2-9 的 5% 重评估
阈值不受影响）。D57 核心意图（管径权衡进 LP）满足：每管段选择在精确 PWL 成本上
按峰值流逐轮再优化。S4 若引入原生 SOS2 求解器（CBC/SCIP）可回退精确路径复核偏差。
`adaptive_piecewise.py` 是断点细化器（与本 18 档固定表无关），不引用。

**SOS2 表越界策略（P1-6 钉死）**：w_p 超末档 → **末档线性外延**（保持可行，报告标注
"超 DN1600 输送域"）；w_p < 首档 → 取首档断点。**不加硬上界**（硬上界在需求超容时
直接 infeasible——xian 历史 clamp 根因场景）。

**运行 LP 泵耗（C11 改造，P0-2 修正）**：

```
pump[t] = Σ_p (q⁺+q⁻)_p,t · ΔP_p / (ρ·cp·ΔT·η_pump)   [MW]（闭式，1e6 相消）
ΔP_p 常数：投资层 w_p 解出 → 定径 → ΔP=R·L 回填；/optimize 流程内投资→运行**内存传递**
（P2-15，不落盘）；独立运行 LP 用场景管径（forge 初始）
```

量级锚点（防回归测试）：DN600 @v=3.5、L=1km、ρ=975、cp=4186、ΔT=40、η=0.72、
price=650、H_equiv=3504h → w=161.5 MW、ṁ=964.5 kg/s、R=187 Pa/m、ΔP=1.87e5 Pa →
真实泵功 ~257 kW / 年 ~900 MWh / ~5.85e5 CNY（泵耗 ≈ 5× 管 CAPEX 年化——设计意图成立；
缺 /ρ 则 ~250 MW 泵耗 > 输送热量 1.5 倍，LP 被迫停网/恒选最大管径）。

**CRF 年化**：capex 年化用 `_crf(discount_rate, lifetime_years)`（objectives.py:108-111）；
管寿命**常量 30 年参数化**（PipeDef 无 lifetime 字段，P2-12）。

**emission 目标**：管网相关项（正则/造价/泵耗）只进 cost 目标；emission 目标保持纯排放
（同现状水力罚项守卫的语义平移）。Pareto 下 q± 无正则的退化解可接受（P2-20 注记）。

### 3.4 兼容性

- **场景 JSON 零字段变更**：造价表参数取自 S2 单源化物理常量模块（contracts/：cp/ρ/γ/K/
  v_max——**不在 network_params 中**，P1-物性常量）+ 现有 network_params（supply/return/
  ground temp）+ PipeDef（is_existing 已有）——4 城旧场景直接可跑
- **单 zone 场景**：P 空 → q±/w_p 空集，节点平衡退化为原 C2（无管项），SOS2 无实例——路径保通。
  泵耗行为变化声明（P2-17）：现状 C11 按 Σx_out 折算泵电（无管也收），新口径 Σ_p=0 → 泵耗归零
- **ModelInput 零变更**（pipes 经 config.spatial.network.pipes 直达模型，现状不变）

### 3.5 反馈环降级（`solver.py` + `api/routes/hydraulic.py`）

- `solver.py`：删除 `solve_with_hydraulic_feedback` 迭代环、`_hydraulic_penalty` 罚项
  （solver.py:126-137）、`add_velocity_soft_constraint` 调用；`solve()` 主路径不变
- `/hydraulic`：改为**一次后验**——读 q± 解 → Hardy-Cross → 红绿 + 压降/泵耗/流速报告
- **`/hydraulic/stream`（P1-2 钉死）**：改为**单帧 NDJSON**（无迭代帧）；前端动画
  （TopologyPanel/lib/api.ts:248）改为静态结果渲染（红绿 + 报告），同步前端小改
- **多管键冲突（P1-3）**：`physics/network.py::HydraulicInput.flows_mw` 与
  `check_hydraulic_feasibility` 现以 (from,to) 为 key——改为**逐管索引 P**（同 from/to
  多管可校核）；physics 层 HydraulicInput 同步调整

## 4. 测试策略（逐约束族钉语义，沿用 8/4 C14 教训）

| 测试文件 | 钉的语义 |
|---|---|
| 新增 test_pipe_flow.py | 节点流平衡守恒（**全局守恒断言** Σ_z = Σx_out − Σloss − Σdemand）、管损单扣、substation_loss 折减、单 zone 退化 |
| 新增 test_peak_capacity.py | w_p ≥ q± 恒成立、P_old 硬 vel_cap 违反 → infeasible、运行 LP 全管恒硬、**is_existing=True fixture 显式钉住**（4 城回归场景 pipes 全部 is_existing=False，P1-7） |
| 新增 test_pipe_cost_objective.py | SOS2 断点生成（双指标）、越界线性外延、CAPEX 单列、**泵耗量级锚点**（DN600 例 ~257 kW） |
| 新增 test_pump_cost.py | 投资层 w_p 泵耗单变量（含 /ρ）、运行层闭式线性、ΔP 内存传递 |
| 重写 test_thermal_balance / test_cascade / test_legacy_network / test_substation | C2/C14/C17（不变）/C18 平移语义 |
| 重写 test_solver_hydraulic / test_api_hydraulic | 反馈环删除、验证层一次校核、stream 单帧、多管逐管校核 |
| test_single_zone 兼容回归 | 无管段路径 + 泵耗归零行为声明 |
| 回归 | 4 城旧场景 JSON 直接跑（零字段变更）LP 可行 |

## 5. 验收标准

1. virtual-small + xian（旧场景 JSON）LP 求解可行，w_p 解出有限且 q± 守恒断言通过
2. 成本构成含单列管径 CAPEX + 泵耗项（**报告载体（P2-19）**：OptimizeResult 增
   `pipe_capex_CNY`/`pump_cost_CNY` 单列字段，schemas + frontend/types 同步）
3. 全量回归：pytest（含 cov 80%）/ ruff / mypy --strict / tsc 绿
4. `/hydraulic` 验证层一次校核输出红绿 + 压降/泵耗报告（stream 单帧）
5. 求解时间记录（**基线修正（P2-8）**：xian 投资 LP 现 341.8s/436.4 亿，非 35.5s；
   SOS2（MIP）后预期上涨——S4 SLURM 标定）；**D57 重评估锚（P2-9）**：重构后 objective
   vs 436.4 亿偏差 >5% 须出复核说明

## 6. 参考资料

- 总设计 2026-08-05-network-restructure-design.md §3.1/§4 批次 A；DECISIONS.md D57
- S2 spec（单源化模块契约）；HANDOFF §3.B3；backlog #1/#2/#3/#5
- 供热工程 §9（式 4-2/4-12、附录 9-1、双指标）
- 现状代码：_base_model.py:614-620（x_soc/x_transfer）、constraints/_network.py:38-118（C4+vel_cap）、
  _cascade.py:120-163（C14）、_thermal_balance.py:53-65（C2 含 substation_loss）、
  _legacy_network.py:40-47（C17 无管流引用）、_substation.py:33-47（C18）、
  physics/piecewise.py::PiecewiseLinear1D、_piecewise.py::piecewise_1d、solver.py:126-137/220-379
