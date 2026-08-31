# S1 优化核心网络表示重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 optimization 的区对抽象 `x_transfer(T,Z,Z)` 重构为显式管段流 `q±(T,P)` + 峰值变量 `w_p` + SOS2 造价表 + 压降泵耗，反馈环降级验证层（D57 / S1 spec v2）。

**Architecture:** 数学规格全部在 docs/superpowers/specs/2026-08-05-s1-pipe-flow-optimization-spec.md（v2，含审阅修正：loss 单扣、泵耗 /ρ、SOS2 显式 SOSConstraint、运行 LP 全管恒硬、越界线性外延）。本 plan 的任务分解/测试工件/验证路径。**implementer 必须同时读 spec v2 与 plan**（spec 是数学权威，plan 是任务与测试）。

**Tech Stack:** Python 3.14 / Pyomo / HiGHS（SOS2 后 MIP）/ pytest / ruff / mypy --strict

**执行环境:** git worktree（baseRef=head，含本地全部 commits）+ SDD 双审；每任务 TDD 红→绿→commit（heredoc `git commit -F -`，Co-Authored-By）；`uv run pytest <文件> -q --no-header --no-cov`（子集必须 --no-cov，否则 cov 阈值误报）。

---

### Task 1: contracts/pipe_physics.py 单源化基座

**Files:**
- Create: `contracts/pipe_physics.py`（纯 stdlib math，零 import 其他 contracts 子模块）
- Test: `tests/test_pipe_physics.py`

数学规格：spec v2 §3.3 造价表 + S2 spec v2 §3.1（单源化模块契约）。公式迁移自
`forge/pipe_diameter.py`（**forge 文件不改**——S2 才收敛引用；一致性由同锚点测试锁）。

- [ ] **Step 1: Write the failing test**（锚点与 forge/pipe_diameter.py 现有测试锚点同源：
  backlog #4 验证过的 1MW→DN125、10MW→DN300、43.3MW→DN500、100MW→DN700）

```python
import math
import pytest
from contracts.pipe_physics import (
    DN_MM, CP_J_PER_KG_K, RHO_KG_PER_M3, K_MM,
    pipe_cost_cny_per_m, specific_friction_pa_per_m,
    diameter_for_flow_mm, vel_cap_mw,
)

@pytest.mark.parametrize("w_mw,expected_dn", [
    (1.0, 125), (10.0, 300), (43.3, 500), (100.0, 700),
])
def test_diameter_for_flow_matches_forge_anchors(w_mw, expected_dn):
    # 与 forge/pipe_diameter.py 同锚点（v=3.5 上限域用直径公式自证）
    d = diameter_for_flow_mm(w_mw, v_max=3.5)
    assert DN_MM[-1] >= d >= DN_MM[0]
    # 最小满足档位
    chosen = next(x for x in DN_MM if x >= d)
    assert chosen == expected_dn

def test_pipe_cost_linear_in_d():
    assert pipe_cost_cny_per_m(300) == 600 + 2.0 * 300
    assert pipe_cost_cny_per_m(1000) == 600 + 2.0 * 1000

def test_specific_friction_positive_and_decreasing_with_d():
    q = 500.0  # kg/s
    r300 = specific_friction_pa_per_m(q, 0.3)
    r600 = specific_friction_pa_per_m(q, 0.6)
    assert r300 > r600 > 0
    assert r300 > 30 and r300 < 300  # 经济比摩阻域量级

def test_vel_cap_mw_formula():
    # vel_cap = rho·A·v·cp·dT/1e6，与 _network.py 同结构（常量取本模块）
    cap = vel_cap_mw(0.7, v=3.0, delta_t=30.0)  # DN700
    assert cap > 100.0  # 量级：DN700@3m/s/ΔT30 ~ 大几百 MW 域
```

- [ ] **Step 2: Run test to verify it fails** — `uv run pytest tests/test_pipe_physics.py -q --no-header --no-cov` → FAIL（ModuleNotFoundError）
- [ ] **Step 3: Implement `contracts/pipe_physics.py`** — 从 forge/pipe_diameter.py 迁移：`DN_MM = [100,...,1600]`（18 档）、CP=4186、RHO=975、GAMMA=0.4e-6、K_MM=0.5、`pipe_cost_cny_per_m(d)=600+2.0*d`、`specific_friction_pa_per_m(q, d_m, rho=RHO, cp=CP, k_mm=K_MM)`（式 4-2/4-12：v=q/(rho·πd²/4)，Re=vd/gamma，λ=0.11(K/d+68/Re)^0.25，R=λ/d·ρv²/2）、`diameter_for_flow_mm(w_mw, v_max, rho=RHO, cp=CP, delta_t=30.0)`（d=sqrt(4·w·1e6/(π·ρ·v·cp·ΔT))）、`vel_cap_mw(d_m, v, rho=RHO, cp=CP, delta_t=30.0)`。NumPy docstring，ruff/mypy --strict 干净。
- [ ] **Step 4: Run test to verify it passes** — 全绿；若锚点断言偏离（v_max 3.5 域 vs forge 的容量反解），调整锚点期望值并记录（实现期注释）
- [ ] **Step 5: Commit** — `feat(contracts): single-source pipe physics constants and formulas (S1 T1)`

---

### Task 2: 变量层重构 + 全消费者同步（模型可构建）

**Files:**
- Modify: `thermanexus/optimization/_base_model.py`（变量层：删 x_transfer/x_transfer_delivered，
  增 q⁺/q⁻(T,P)、w_p；m.P 集合索引化；pipe_length/pipe_heat_loss_coef/loss_p per-pipe）
- Modify: `thermanexus/optimization/constraints/_thermal_balance.py`（C2 重写为节点流平衡）
- Modify: `thermanexus/optimization/constraints/_cascade.py`（C14 transfers_in 按管）
- Modify: `thermanexus/optimization/constraints/_substation.py`（C18 净入流）
- Modify: `thermanexus/optimization/constraints/_network.py`（C4 移除——registry 中摘除）
- Modify: `thermanexus/optimization/constraints/_registry.py`（C4 移除 + _pipe_flow 注册占位）
- Confirm: `_legacy_network.py`（C17 **零改动**，spec v2 P1-7）
- Test: `tests/test_optimization/test_pipe_flow.py`（新）+ 现有 test_thermal_balance/test_cascade/test_substation 重写

数学规格：spec v2 §3.1/§3.2（节点平衡公式含单扣 loss 与 substation_loss 因子；C14 毛流量；
C18 扣损净入）。**本任务目标 = 模型可构建、C2 守恒成立**；峰值/管容约束在 Task 3。

- [ ] **Step 1: Write the failing test**（先重写 C2 测试钉守恒——沿 8/4 逐约束族教训）

```python
# tests/test_optimization/test_pipe_flow.py（复用现有 optimization 测试 fixture 构建模型）
def test_node_balance_conservation(model):  # 2-zone 1-pipe fixture
    # Σ_z balance = Σ_i x_out − Σ_p loss_p − Σdemand（spec v2 P0-1 守恒断言）
    # 取 x_transfer 解集替换为 q± 后手工验证：
    #   q⁺>0 时：dst 节点 +（q⁺−loss），src 节点 −q⁺−loss（单扣在 src）
    #   零流量时：src 节点 −loss 恒存在
    ...

def test_loss_single_charged_not_double(model):
    # 零流量时每管恰好扣 1·loss（非 2·loss）——spec v2 P0-1 回归钉死
    ...

def test_substation_loss_factor_applied_to_inflow(model):
    # 到达端管流折减 (1−sl_z)，出发端不折——spec v2 P1-5
    ...

def test_single_zone_degrades_to_c2(model):  # 无管段
    # P 空 → 节点平衡退化为原 C2（无管项）——spec v2 §3.4
    ...
```

- [ ] **Step 2: Run test to verify it fails** — 现有 x_transfer 接口下 FAIL（符号不存在）
- [ ] **Step 3: Implement 变量层 + 约束平移** — 按 spec v2 §3.1/§3.2 精确实现：
  - `_base_model.py`：`m.x_transfer/x_transfer_delivered` 删除；`q_plus/m.q_minus = Var(T, P)`、
    `w_p = Var(P)`；P 索引化连带：pipe_length/pipe_heat_loss_coef 按 P；loss_p 常量按 P
  - `_thermal_balance.py`：节点平衡（spec 公式逐项）+ 守恒结构
  - `_cascade.py`：`transfers_in[t,z] = Σ_{p: dst=z} q⁺ + Σ_{p: src=z} q⁻`（毛）
  - `_substation.py`：`x_transfer_delivered` → 扣损净入流（同节点平衡口径）
  - `_network.py`/`_registry.py`：C4 摘除（**注意 registry 中 C4 若被其他约束依赖先核对**）
- [ ] **Step 4: Run tests to verify they pass** — test_pipe_flow + 重写后的 C2/C14/C18 测试全绿；
  现有直接引用 x_transfer 的测试在此任务同步更新（编译器红 → 全绿）
- [ ] **Step 5: Commit** — `refactor(optimization): explicit pipe flow q± replaces zone-pair x_transfer (S1 T2)`

---

### Task 3: 峰值/管容约束（_pipe_flow.py 工厂）

**Files:**
- Create: `thermanexus/optimization/constraints/_pipe_flow.py`（注册 "pipe_flow"）
- Modify: `thermanexus/optimization/constraints/_registry.py`（注册）
- Modify: `thermanexus/optimization/investment.py` / `operation.py`（约束集加入 "pipe_flow"）
- Test: `tests/test_optimization/test_peak_capacity.py`（新）

数学规格：spec v2 §3.2 峰值/管容（w_p ≥ q⁺+q⁻；投资 LP：P_old 硬 vel_cap、P_new 软；
运行 LP：**全管恒硬**；P_old v_max 双指标分段）。

- [ ] **Step 1: Write the failing test**

```python
def test_peak_variable_binds_flow(model):
    # w_p ≥ q⁺+q⁻ 恒成立；成本单调 → w_p = max_t(q⁺+q⁻)（解后断言）
    ...

def test_existing_pipe_hard_capacity_violation_infeasible(model):
    # P_old vel_cap 硬约束：超容流量 → infeasible（spec v2 P1-4 投资 LP）
    # 用 is_existing=True fixture（4 城回归场景 pipes 全部 False——必须显式钉住）
    ...

def test_operation_lp_all_pipes_hard(model):
    # 运行 LP 全管（含 P_new）恒硬 vel_cap——spec v2 P1-4
    ...

def test_dual_index_velocity_for_dn_below_400(model):
    # P_old：DN<400 → R≤300 反解 v 上限（~2.5 @DN150），非统一 3.5——spec v2 P2-14
    ...
```

- [ ] **Step 2: Run to verify failure** — FAIL（无 pipe_flow 工厂）
- [ ] **Step 3: Implement `_pipe_flow.py`** — w_p ≥ q⁺+q⁻ 行；P_old 硬 vel_cap 行
  （vel_cap 用 contracts/pipe_physics.vel_cap_mw，v 按双指标分段）；运行 LP 全管硬——
  通过约束注册差异（investment 传 P_old 硬/P_new 软；operation 全硬）
- [ ] **Step 4: Run to verify pass** — 全绿
- [ ] **Step 5: Commit** — `feat(optimization): peak flow variable w_p and pipe capacity constraints (S1 T3)`

---

### Task 4: 目标新增——正则 + SOS2 双列表 + 泵耗

**Files:**
- Modify: `thermanexus/optimization/objectives.py`（正则 w_reg、SOS2 造价/泵耗双列表、越界策略）
- Modify: `thermanexus/optimization/constraints/_piecewise.py` 或新 `_pipe_cost.py` 工厂
  （SOS2 表构造：PiecewiseLinear1D + **pyo.SOSConstraint 显式邻接**）
- Modify: `thermanexus/optimization/constraints/_electric_balance.py`（C11 泵耗段移除——
  泵耗并入目标；电力平衡其余保留）
- Test: `tests/test_optimization/test_pipe_cost_objective.py` + `test_pump_cost.py`（新）

数学规格：spec v2 §3.3（正则 w_reg=1e-3 不乘 _operating_scale；双列表 pump_k 含 /ρ；
量级锚点 DN600→~257kW；越界线性外延；SOS2 MIP 声明；CRF 管寿命 30 年参数化；
emission 目标纯排放）。C11 保留电力平衡其余（spec v2 P2-16：泵耗走 cost 目标显式项，
存量管也含）。

- [ ] **Step 1: Write the failing tests**

```python
def test_pump_anchor_dn600():
    # 量级锚点（spec v2 P0-2）：w=161.5MW、ΔT=40、η=0.72、H_equiv=3504、price=650
    # → 年泵耗 ~5.85e5 CNY（含 /ρ；缺 /ρ 会 ~250MW 泵耗 > 输送热量 1.5 倍——回归钉死）
    ...

def test_counterflow_regularization_penalizes_split(model):
    # 同净流下 q⁺>0∧q⁻>0 拆分成本 > 单向（w_reg 任意正值严格排序）——spec v2 §3.3 论证
    ...

def test_sos2_table_breakpoints_dual_index(model):
    # 断点 (w_k, capex_k, pump_k) 双列；DN≥400→v=3.5、DN<400→R≤300 校核档位
    ...

def test_oversize_linear_extension_not_infeasible(model):
    # w_p 超末档 → 末档线性外延（可行不 infeasible）；w_p<首档 → 首档——spec v2 P1-6
    ...

def test_emission_objective_has_no_pipe_terms(model):
    # emission 目标纯排放（无正则/造价/泵耗）——spec v2 §3.3
    ...
```

- [ ] **Step 2: Run to verify failure** — FAIL（目标项不存在）
- [ ] **Step 3: Implement** — 正则项；SOS2 双列表（**验证 HiGHS SOS2 支持路径**：
  若 `pyo.SOSConstraint` 与 HiGHS 有接口问题，回退 `PiecewiseLinear1D` 的等价实现并
  在代码注释声明求解类型）；泵耗闭式 `pump[t] = Σ_p (q⁺+q⁻)·ΔP_p/(ρ·cp·ΔT·η_pump)`
  （ΔP_p 由造价表同 w_p 段输出；投资→运行内存传递）；C11 泵耗段移除
- [ ] **Step 4: Run to verify pass** — 全绿（MIP 求解声明验证：模型构建含 SOS2 后可解）
- [ ] **Step 5: Commit** — `feat(optimization): pipe CAPEX + pump cost SOS2 dual-table in objective (S1 T4)`

---

### Task 5: OptimizeResult 单列字段 + 契约同步

**Files:**
- Modify: `thermanexus/optimization/solver.py`（SolveResult 增 `pipe_capex_CNY`/`pump_cost_CNY`）
- Modify: `thermanexus/api/schemas.py`（响应单列，alias_generator 保持）
- Modify: `frontend/types/scenario.ts`（同步字段）+ 消费组件（如 ComparePanel 或结果面板）
- Test: `tests/test_optimization/test_solve_result.py` 或现有 solver 测试扩展

数学规格：spec v2 §5 验收 2（P2-19：单列可解释报告载体）。

- [ ] **Step 1: Write failing test** — 断言 SolveResult 有单列字段且从 SOS2 解提取
- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — SolveResult 字段 + 求解后从 w_p 解计算
  （capex=Σ表值、pump=Σ表值）+ schemas + frontend/types 同步
- [ ] **Step 4: Run to verify pass** — Python + `cd frontend && npx tsc --noEmit`
- [ ] **Step 5: Commit** — `feat(optimization): report pipe capex/pump cost as separate result fields (S1 T5)`

---

### Task 6: 反馈环降级（solver + hydraulic + 多管 key）

**Files:**
- Modify: `thermanexus/optimization/solver.py`（删 solve_with_hydraulic_feedback 迭代、
  _hydraulic_penalty 罚项、add_velocity_soft_constraint 调用）
- Modify: `thermanexus/api/routes/hydraulic.py`（一次后验：q± 净流 → Hardy-Cross → 红绿 +
  压降/泵耗报告；**/hydraulic/stream 改单帧 NDJSON**）
- Modify: `thermanexus/physics/network.py`（HydraulicInput.flows_mw 键 (from,to) → 逐管索引 P）
- Modify: `thermanexus/api/schemas.py`（hydraulic 响应结构）
- Modify: `frontend/lib/api.ts` + `frontend/components/network/TopologyPanel.tsx`（动画改静态渲染）
- Test: 重写 `tests/test_optimization/test_solver_hydraulic.py` + `tests/test_api_hydraulic.py`（或现有同名）

数学规格：spec v2 §3.5（stream 单帧、多管逐管 key、动画降级）。

- [ ] **Step 1: Write failing tests** — 一次校核输出红绿 + 报告；stream 单帧；多管同 from/to
  逐管校核不冲突
- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — solver 罚项/迭代删除；hydraulic 一次后验（复用 physics 的
  check_hydraulic_feasibility，输入改为逐管净流）；stream 单帧 NDJSON；前端静态渲染
- [ ] **Step 4: Run to verify pass** — pytest + tsc + jest（frontend）
- [ ] **Step 5: Commit** — `refactor(api): hydraulic feedback demoted to one-shot validation (S1 T6)`

---

### Task 7: 测试清理 + 4 城回归

**Files:**
- Modify: 所有引用 x_transfer/反馈环的遗留测试（tests/ 全库 grep `x_transfer|hydraulic_feedback|slack_velocity` 清理）
- Verify: 4 城旧场景 JSON 直接跑（零字段变更）——`/optimize` 或 scripts 最小路径

数学规格：spec v2 §4 测试矩阵 + §5 验收 1/3/4。

- [ ] **Step 1: grep 清理** — `grep -rn "x_transfer\|slack_velocity\|hydraulic_feedback" tests/` 全绿后无残留
- [ ] **Step 2: 4 城回归** — virtual-small + xian（+chengdu/wuhan 可跑性）LP 可行、w_p 有限、
  守恒断言过
- [ ] **Step 3: 全量回归** — `uv run pytest -q --no-header`（cov ≥80%）+ ruff + mypy --strict + tsc
- [ ] **Step 4: Commit** — `test(optimization): clean x_transfer era tests, 4-city regression (S1 T7)`

---

### Task 8: 验收记录

**Files:**
- Create: `docs/demo/s1-network-restructure-baseline.md`（或 data/derived/README 维护记录）

数学规格：spec v2 §5 验收 5（基线 341.8s、D57 重评估锚：objective vs 436.4 亿 >5% 须复核说明）。

- [ ] **Step 1: 记录基线** — xian 投资 LP 求解时间（341.8s 旧基线对照）+ objective 值 +
  目标值偏差 vs 436.4 亿（>5% 出复核说明）+ 成本构成（管径 CAPEX/泵耗占比）
- [ ] **Step 2: Commit** — `docs(demo): S1 network restructure baseline record (S1 T8)`

---

## Self-Review 记录（2026-08-05）

- **Spec 覆盖**：spec v2 §3.1（Task 2）、§3.2 节点平衡（T2）/峰值管容（T3）/C4 移除（T2）/
  C14/C17/C18（T2）、§3.3 正则/SOS2/泵耗/越界/CRF（T4）、§3.4 兼容（T2 单 zone + T7 4 城）、
  §3.5 反馈环（T6）、§5 验收 1-4（T2-T7）、验收 5（T8）——全覆盖
- **占位扫描**：无 TBD；"实现期注释/调整锚点期望"是明确的实现决策点非占位
- **类型一致性**：`vel_cap_mw(d_m, v, ...)`、`specific_friction_pa_per_m(q, d_m, ...)`、
  `diameter_for_flow_mm(w_mw, v_max, ...)` 跨 Task 1/3/4 签名一致；SOS2 表 (w_k, capex_k,
  pump_k) 双列跨 T4/T5 一致
