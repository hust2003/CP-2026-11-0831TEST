# 超图三层分解 + 块坐标下降集成说明

## 概述

本文档说明 `thermanexus/optimization/` 下新增的三个模块如何与现有
`investment.py`（投资 LP）和 `operation.py`（运行 LP）集成，实现
"城市级-区域级-用户级"多尺度耦合优化。

## 新增模块

| 模块 | 文件 | 职责 |
|------|------|------|
| 超图三层分解 | `hypergraph.py` | 三层网络分解 + 耦合约束 |
| 块坐标下降 | `coupling.py` | BCD 交替优化 + ADMM 对偶更新 |
| 热启动 MLP | `warmstart_mlp.py` | MLP 预测初始解加速收敛 |

## 与现有模块的关系

### 依赖拓扑

```
investment.py (投资 LP)
    ↓ 提供容量解 x_new
operation.py (运行 LP)
    ↓ 提供调度解 x_out
hypergraph.py (超图三层分解)
    ↓ 构建三层子模型 + 耦合变量
coupling.py (块坐标下降)
    ↓ 交替优化 + 对偶更新
warmstart_mlp.py (热启动 MLP)
    ↓ 提供初始解预测
```

### 集成点

#### 1. 投资 LP → 城市级容量注入

投资 LP 的解（`x_new[i,z]`）注入城市级子问题的容量上限：

```python
from thermanexus.optimization import (
    build_investment_model, solve, extract_dispatch,
    build_hypergraph_model, solve_bcd, BCDConfig,
)

# 步骤 1: 投资 LP（现有流程）
inv_model = build_investment_model(config, model_input)
inv_result = solve(inv_model, objective="cost")
capacities = extract_dispatch(inv_model).capacities  # {source: {zone: MW}}

# 步骤 2: 构建超图模型
hg = build_hypergraph_model(config, model_input)

# 步骤 3: 注入投资 LP 容量到城市级
for i in hg.city_model.I:
    for z in hg.city_model.Z:
        cap = capacities.get(i, {}).get(z, 1e9)
        hg.city_model.x_capacity_city[i, z] = cap
```

#### 2. 运行 LP → 用户级约束校验

运行 LP 的全季调度解可用于校验用户级子问题的可行性：

```python
# 运行 LP（现有流程）
op_model = build_operation_model(config, model_input, capacities)
op_result = solve(op_model, objective="cost")

# 用户级热泵出力上限可从运行 LP 的解推导
# （运行 LP 的 x_out 包含热泵，可作为热泵容量参考）
```

#### 3. BCD → 全局最优性

BCD 的解为三层分解问题的可行解，其目标函数值提供全局问题的下界。
与两阶段分解（投资 LP → 运行 LP）的结果对比可评估分解间隙：

```python
# BCD 求解
bcd_config = BCDConfig(max_iter=50, tol_objective=1e-4, rho=1.0)
bcd_result = solve_bcd(config, model_input, bcd_config)

# 对比两阶段分解
gap = (bcd_result.objective - two_stage_objective) / two_stage_objective
print(f"Decomposition gap: {gap:.2%}")
```

## 典型使用流程

```python
from thermanexus.optimization import (
    build_hypergraph_model, solve_bcd, BCDConfig,
    train_warmstart_mlp, predict_initial_solution,
    apply_warmstart_to_hypergraph,
    extract_demand_features,
)

# 可选步骤 1: 训练热启动 MLP（离线）
mlp = train_warmstart_mlp(model_input, n_samples=50, epochs=100)

# 步骤 2: 构建超图模型
hg = build_hypergraph_model(config, model_input)

# 可选步骤 3: 应用热启动
prediction = predict_initial_solution(model_input, mlp=mlp)
if prediction:
    apply_warmstart_to_hypergraph(hg, prediction)

# 步骤 4: BCD 求解
bcd_config = BCDConfig(max_iter=50, verbose=True)
result = solve_bcd(config, model_input, bcd_config)

# 步骤 5: 提取结果
if result.status == "optimal":
    print(f"Converged in {len(result.iterations)} iterations")
    print(f"Total objective: {result.objective:.2f}")
    for it in result.iterations:
        print(f"  iter {it.iterative}: obj={it.objective:.2f}")
```

## 配置参数

在 `config.hypergraph` 下新增可配置参数：

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `primary_network_loss_pct` | 0.05 | 主干管网热损系数 |
| `secondary_network_loss_pct` | 0.03 | 二次管网热损系数 |
| `cross_zone_dispatch_cost` | 10.0 | 跨区调度成本 [CNY/MWh] |
| `exchange_operating_cost` | 5.0 | 换热站运行成本 [CNY/MWh] |
| `storage_operating_cost` | 1.0 | 储热运行成本 [CNY/MWh] |
| `demand_response_penalty` | 50.0 | 需求响应惩罚系数 |
| `heat_pump_cop` | 3.0 | 热泵性能系数 |

## 收敛性

BCD 收敛判据：

1. 目标函数相对变化 < `tol_objective`（默认 1e-4）
2. 耦合违反量 < `tol_coupling`（默认 1e-3 MW）
3. 最大迭代次数 < `max_iter`（默认 50）

实测小规模场景（2 zone × 24h × 2 sources）3-5 轮收敛。

## 向后兼容

新增模块完全向后兼容——不修改现有 `investment.py`、`operation.py`、
`solver.py` 的任何接口。现有调用路径零影响。

## 测试

```bash
uv run pytest tests/test_hypergraph.py tests/test_coupling.py tests/test_warmstart_mlp.py -v
```
