# 网络表示重构总设计——显式管段流 + 管径决策入 LP + 粒度升级（D57）

> 日期: 2026-08-05 | 状态: 设计批准，待分解实施 | 决策依据: DECISIONS.md D57

## 1. 背景与动机

backlog #4（forge 管径选径）完成后网络建模讨论（2026-08-05）。现状 LP 管网为
`x_transfer(T,Z,Z)` 区对抽象，四个结构缺口（Explore 调查实证）：

1. **无管段身份**：x_transfer 按全区对索引，管段仅靠 `m.P` 集合过滤约束求和——无法按管施加
   容量/流速约束、无法表达同区对多管并行（backlog #2）
2. **无节点流平衡**：C2 是 zone 级能量平衡（net import = delivered_in − gross_out），无
   Kirchhoff I——流量可在任一可用管路上自由分配
3. **管容靠外部罚项**：solver 反馈环（罚基数 1e6，slack 按管）+ /hydraulic 迭代；主 /optimize
   路径甚至不触发；速度上限单一 3.0 m/s（未实现 §9.6 双指标）
4. **管道造价不在目标**："管道无限大"最优；`forge/pipe_cost.py`（土建 600 + 2.0·D CNY/m）已就绪
   零调用；C11 泵耗用固定扬程 50m（丢失管径 1/d⁵ 对泵耗的强非线性影响）

用户质疑 zone 粒度（13 zone vs 54 万栋建筑 / ~2000 换热站）——根因是区对抽象 O(T·Z²)
变量导致粒度瓶颈（LP 342s @13 zone），非分解本身。显式管段流 O(T·m) 线性于节点数，
**一级网节点 50-100 可行**（m ≈ 1.2-1.5n 环状网）。

## 2. 设计决策摘要（D57，详见 DECISIONS.md）

| 决策 | 选择 | 数学理由 |
|---|---|---|
| 网络表示 | 显式管段流 q±(T,P) + 节点流平衡 | Kirchhoff I 是管网物理本质；变量 O(T·m) 线性 |
| 管径表达 | 连续隐式：峰值变量 w_p + 1D SOS2 造价表 | 避开 d² 非线性（管容∝d² 二次、造价∝d 线性）；w_p 即管容约束 |
| 泵耗 | 压降依赖：Σ ṁ_p·ΔP_p/η，ΔP=R·L | 经济比摩阻 30-70 Pa/m 的数学根源（§9：年化造价+泵耗最小；ΔP∝1/d⁵、泵功∝ṁ³/d⁵） |
| 反馈环 | 降级为验证层（Hardy-Cross 一次后验红绿） | LP 线性近似无法完整表达 1/d⁵ 压降与环路流量分配（§10 水力工况）；物理守护保留 |
| 多管（#2） | 管段身份化后自然支持 | 可靠性/分流手段，大管单位输送成本低，由 LP 权衡 |
| 口径 | forge 段负荷 (Qa+Qb)/2 的角色被 w_p 取代 | xian 全 clamp DN1600 根因消解 |

## 3. 目标架构（五部分）

### 3.1 数学核心（optimization 重构）

```
变量（替换 x_transfer / x_transfer_delivered）：
  q⁺_p,t, q⁻_p,t ∈ R+    管段 p ∈ P 双向流 [MW]（有向弧对，纯 LP）
  w_p ∈ R+               每管峰值流量（设计工况，∑ 对向流）
  x_out, x_charge/discharge/soc, x_new 保持

约束：
  · 节点流平衡（C2 泛化，Kirchhoff I）：
      Σ_{p: dst=z} (q⁺+q⁻ 净入，按有向定义) + Σ_i x_out[i,z]
      + Σ_s (x_dis−x_chg)[s,z] = demand[t,z]
  · 峰值/管容：w_p ≥ q⁺_p,t + q⁻_p,t  ∀p,t          ← 设计管径按峰值定径，逐时不可能超
  · 对向流互补：目标正则项 w_reg · Σ_p,t L_p·(q⁺_p,t+q⁻_p,t)
      （w_reg 为小正权重 CNY/(m·MW)，正权重天然实现对向流互补，纯 LP，零 MILP——
      HANDOFF §3.B3 骨架；权重取值需灵敏度测试保证对向流趋零且不扭曲主目标，S1 定）
  · C4 管损方向化：q_delivered_p,t = q_p,t − loss·L·(T_avg−T_ground)/1e6（按管段）
  · C14 cascade：transfers_in[t,z] = Σ_{p: dst=z} q_p,t（毛流量，m.P 语义保留）
  · C17 legacy / C18 substation：x_transfer_delivered 引用替换为节点净入管流
  · C13 温降、C6 品位、其余约束族不变

目标新增（build_cost_objective）：
  · 管径 CAPEX：cost_p = SOS2(w_p → 造价表)
      造价表生成：d = sqrt(4w/(π·ρ·v_max·cp·ΔT))（按最大允许流速定径的最小管径）
      cost_CNY = pipe_cost_CNY_per_m(d) × L_p（forge/pipe_cost.py，可切换 DN 档位表）
      分段数 N_seg 参数化（SLURM 实验变量）
  · 泵耗：pump_power[t] = Σ_p ṁ_p,t·ΔP_p/(ρ·η_pump)   [MW]（**含 /ρ——泵功 = ṁ·ΔP/ρ，
      2026-08-05 S1 审阅修正；缺 /ρ 有 ~975 倍误差**）
      ṁ_p,t = (q⁺+q⁻)/cp·ΔT；ΔP_p = R_p·L_p（R_p 由 w_p 对应管径与 §9 公式 R=λ/d·ρv²/2，
      λ=0.11(K/d+68/Re)^0.25——与 forge/pipe_diameter.py 同源公式）
      泵耗为 w_p 的凸函数 → 一并入 SOS2 表（表输出 (w_p → CAPEX, ΔP) 双列）或近似常数比摩阻
      实现取舍在 S1 spec 定（推荐双列 SOS2 表）

反馈环存废：
  · solver.py 罚项机制（_hydraulic_penalty_base_CNY）删除或默认关闭
  · /hydraulic 路由降级为验证层：一次 Hardy-Cross 后验（physics/network.py 复用），
    输出红绿 + 压降/泵耗报告，不迭代不重定径
  · hydraulics 输入从 x_transfer 改为 q± 净流
```

### 3.2 数据契约（contracts / pipeline）

- `PipeDef` 保留（from/to/length/diameter 为初始管径，LP 内 w_p 重定径）；多管 = pipes 列表
  允许同 from/to 多条目（现结构已支持，q± 按列表索引即落地 #2）
- `NetworkConfig`：无需结构变更；`pipe_replacement_cost_CNY_per_m` 保留（利旧估价语义）
- `ModelInput`：无网络字段变更需求（pipes 经 config.spatial.network.pipes 直达模型，现状）
- 新增：SOS2 造价表参数（ρ/v_max/cp/ΔT 取场景 network_params + 常数）由 forge 或模型层生成
- pipeline 需求链（demand/peak_demand_mw/高低温切分）不动

### 3.3 forge 装配

- `pipe_cost.py` 接入：生成 SOS2 表（分段数参数化，输出 (w_p → CAPEX_CNY, ΔP_Pa)）
- `scenario_builder`：初始管径仍由经济比摩阻选径（backlog #4 产物保留，作 LP 初始值与
  前端展示）；4 城场景重生成（配合 S3 新分区）
- `forge/CLAUDE.md` 接口表更新

### 3.4 composer 一级网语义分区

- 分区输入增强：热源位置（现有 siting/标定产物）作为 OPTICS 种子锚点，分区边界对齐
  一级网干线拓扑（而非纯建筑密度）
- `_MAX_ZONES` 提升（50-100）+ `recommended_max_zones` 重校准（含热力站归属一致性）
- 分区质量诊断输出：zone 规模分布 / 热力站归属一致性 / 与热源距离分布
- 注意：xian 建筑数 54 万 → OPTICS 计算量与合并轮数上升（SLURM/高效实现取舍）

### 3.5 验证与验收

- `/hydraulic` 验证层 + 压降/泵耗报告（前端展示口径变化）
- **SLURM 标定实验**：zone 数 × SOS2 分段数网格（如 {20, 50, 100} × {3, 5, 9}），
  输出求解时间/目标值/聚合误差权衡曲线（答辩硬数据）
- 验收：4 城 LP 可行 + 成本构成可解释（管径 CAPEX 单列）+ 全量回归
  （pytest/ruff/mypy/tsc）+ virtual-small 与既有单城回归
- xian 目标值（436.4 亿，C14 后口径）重构后必然变化（管径 CAPEX 入目标）——
  **接受变化，要求可解释**（用户裁定）

## 4. 整体实施规划（master plan：全部缺口纳入）

赛题全量审计（2026-08-05）确认的缺口（按评分标准映射）全部纳入。五个批次，每 spec
独立走 brainstorm → spec → plan → SDD（worktree + 双审）：

### 批次 A：网络重构（主轴，D57）

| Spec | 内容 | 依赖 | 验收 |
|---|---|---|---|
| **S1 优化核心** | §3.1 数学核心 + §3.2 契约 | 无 | virtual-small/单城 LP 可行 + C 族/反馈环测试重写 + 全量 pytest |
| **S2 forge 装配** | §3.3 造价表生成 + 场景重生成 | S1 契约 | 场景 JSON 新结构 + forge 测试 |
| **S3 composer 分区** | §3.4 一级网语义分区 | 无（可先行） | 50-100 zone 分区 + 诊断报告 |
| **S4 SLURM 标定** | §3.5 实验 + 验收报告 | S1-3 | 权衡曲线 + 目标可解释报告 |

### 批次 B：荷——过供热消除（P0，独立可并行）

| Spec | 内容 | 依赖 | 验收 |
|---|---|---|---|
| **S5 室内温度/热模型参数** | `_H_INDOOR` 3.0 vs 8.0 冲突统一；thermasim warm-up 过热参数标定（8/4 实测 27.5-29.4°C 过供热、33.9-54.1°C warm-up）；室内温度约束校验 + 过供热/欠供热指标报告 | 无 | /validate 闭环室内温度进入舒适区间（如 18-24°C）+ 指标单列 |

### 批次 C：储——跨季节储热投资层建模（P0）

| Spec | 内容 | 依赖 | 验收 |
|---|---|---|---|
| **S6 储热容量决策入投资 LP** | 投资 LP 加储热容量变量（实证修正：投资/运行 LP 均有共享 x_soc，但容量为静态 Param（techno_economic capacity_MWh），无容量决策变量）+ 季节尺度表达（建模方式待 S6 brainstorm：典型日间跨季连续 vs 季节代表时段）+ 工业余热跨季充放叙事（场景一核心技术选项） | A 稳定后（同层改动，避免 optimization 双线冲突） | 投资层产出储热容量 + 场景一叙事完整 |

### 批次 D：广度与深度（P1 答辩加分，小 spec 可并行）

| Spec | 内容 | 依赖 | 验收 |
|---|---|---|---|
| **S7 风电源接入** | wind 源目录（高波动可再生叙事；solar_thermal 已有，风电缺） | A 稳定 | 场景可启用风电 + 出力曲线 |
| **S8 南方新建场景** | wuhan/chengdu-001 新建语义确认或新场景装配（southern-new-build-001 已删） | 场景重生成（S2 后） | 三场景全覆盖叙事成立 |
| **S9 方案组合自动遍历** | 源组合自动枚举（题目"海量技术组合"）+ 批量求解 | A 稳定（求解效率） | 组合枚举报告 |
| **S10 经济性深度分析** | 动态回收期/IRR（评分 3"投资回报"） | 成本构成（S1 后） | 分析报告模块 |
| **S11 系统能流图** | 前端 sankey/能流图（评分 3 明示；HeatmapChart 已有） | 结果结构（S1 后） | 前端页面 |

### 批次 E：交付（答辩）

| Spec | 内容 | 依赖 | 验收 |
|---|---|---|---|
| **S12 交付物** | 研究报告（≤1 万字）/PPT/仿真数据表 + demo-script 叙事更新（"两阶段红绿"→"LP 一次到位 + 仿真验证"） | A-D 收口 | 9/15 提交物齐备 |

### 执行顺序与并行窗口

```
S1 ──→ S2 ──→ S4 ──→ S12
      S3 ∥（独立先行）
B 批 S5 ∥（与 A 无依赖）
C 批 S6 ──（A 稳定后）
D 批 S7/S9/S10/S11 ∥（A 稳定后）；S8（S2 后）
```

### 时间线（9/15 提交，8/5 起 ~6 周）

- A 批（S1-S4）：2-3 周（S1 最大风险项，先行）
- B 批 S5：1 周（可并行）
- C 批 S6：1-2 周
- D 批（S7-S11）：2 周（多线并行）
- E 批 S12：1 周（收口）
- **风险**：A 批延期压缩 D/E 窗口——S1 启动即锁定契约，S2-S4 依赖其稳定

### 已知不在本规划（显式排除）

- SLURM cgroup 重启（运维阻塞，不挡本路）
- 前端小技术债（era 滑条/压力测试按钮/高程 0）——答辩前按需
- `_H_INDOOR` 之外的历史常量冲突（S5 一并扫）

## 5. 风险与重评估

1. **SOS2 求解规模**：分段数 × 管段数增长可能推高求解时间——SLURM 实验标定即为此；
   超预算回退：缩减分段数或固定管径+硬约束（D57 重评估条件 1）
2. **xian 目标值漂移**：>5% 时复核口径与基准（D57 重评估条件 2）
3. **分区粒度升级的 OPTICS 规模**：54 万建筑点计算量——composer 阶段用降采样/分批或 SLURM
4. **叙事变更**：demo-script "两阶段红绿自修正" → "LP 一次到位 + 仿真验证"（S4 验收时同步更新）
5. **C14/C17/C18 重定义回归面**：约束族语义变化波及全部 4 城 + 既有测试——S1 逐约束族
   写测试钉语义（沿用 8/4 教训：C14 缺口因漏 C1b 导致 infeasible）

## 6. 参考资料

- DECISIONS.md D57（本设计决策）、D51-D54（纯 LP + SOS2 架构约束）、D32（管段热惰性）
- HANDOFF.md §3.B3（q± 算法骨架）、data/derived/README.md backlog #1-5
- 供热工程 §8（多管制/环状网）、§9（经济比摩阻、式 4-2/4-12、附录 9-1）、§10（水力工况）
- docs/superpowers/specs/2026-06-19-optimization-design.md（x_transfer 规格意图 = per-pipe，实现偏差）
