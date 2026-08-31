# 通用 LP 模型鲁棒性修复 — 设计文档

> Generated: 2026-07-30
> Status: Draft
> Context: 评估发现 4 个问题，影响 LP 在三种 city_type 下的正确性

## Architecture

四个修复相互独立，可增量实施。依赖关系：供热曲线参数化（Fix 1）是其他修复的前提——southern_new 场景在 Fix 1 之前无法通过 LP。

```mermaid
graph LR
    Fix1[#1 供热曲线] --> Fix2[#2 热泵 grade]
    Fix1 --> Fix3[#3 cluster_weights]
    Fix2 -. "暂缓" .-> Fix4[#4 NN 训练]
    Fix3 -. "暂缓" .-> Fix4
```

Fix 1-3 在当前 main 上独立实现。Fix 4（虚线）排在竞赛包之后。

---

## Fix 1: 供热曲线参数化

### 动机

`feasible[t,i]` 矩阵中硬编码了北方散热器曲线（30°C @ 20°C → 95°C @ -15°C），southern_new 用地暖的热泵被标记为不可行 → LP 假性 infeasible。

### 改动

**`contracts/scenario.py`** — `NetworkParams` 新增字段：

```python
class HeatingCurve(BaseModel):
    """单线段的室外温度→供水温度映射（GB 50736）。"""
    T_amb_low: float    # 室外最低设计温度
    T_sup_high: float   # 对应供水温度
    T_amb_high: float   # 停止供暖温度
    T_sup_low: float    # 对应供水温度

class NetworkParams(BaseModel):
    # ... 已有字段 ...
    emission_type: Literal["radiator", "floor_heating", "fan_coil"] = "radiator"
    heating_curve: HeatingCurve | None = None  # 可选覆盖
```

**默认值表**：

| emission_type | T_amb_low | T_sup_high | T_amb_high | T_sup_low | 来源 |
|--------------|-----------|-----------|-----------|----------|------|
| radiator | -15 | 95 | 20 | 30 | GB 50736 传统散热器 |
| floor_heating | -15 | 55 | 20 | 15 | GB 50736 地暖/辐射 |
| fan_coil | -15 | 60 | 20 | 10 | 风机盘管设计手册 |

**`thermanexus/optimization/_base_model.py`**：

- 新增 `_get_heating_curve(config) → HeatingCurve` 工具函数
- `_build_temp_params()` 中创建 `feasible[t,i]` 时使用 emission_type 对应的曲线参数
- 约 **20 行**新增

### 验证

```python
# emission_type=radiator, ambient=-10 → supply=85°C, feasible
# emission_type=floor_heating, ambient=5 → supply=25°C, feasible for HP (55°C > 25°C)
```

---

## Fix 2: 热泵 grade 命名约定优先于技术目录

### 动机

`_source_grade()` 中命名模式匹配无条件返回 `"low"`（55°C），技术目录的 `grade: "medium"` 无法覆盖。现代高温热泵（>70°C）无法建模。

### 改动

**`thermanexus/optimization/_base_model.py`** — `_source_grade()` 函数反转判断顺序：

```python
def _source_grade(i: str, config: Config) -> str:
    # 1. 技术目录优先——允许用户覆盖
    if config.techno_economic and i in config.techno_economic.sources:
        cat_grade = config.techno_economic.sources[i].grade
        if cat_grade is not None:
            return cat_grade
    # 2. 回退到命名约定推断
    name = i.lower()
    if "coal" in name or "gas" in name:
        return "high"
    if "air_source" in name or "ashp" in name:
        return "low"
    if "water_source" in name or "wshp" in name:
        return "low"
    # ...
    return "medium"
```

### 风险

改变现有场景行为。具体场景：

| 现有场景 | 技术目录 `grade` | 当前行为（命名优先） | 修复后（目录优先） |
|---------|-----------------|-------------------|-------------------|
| `air_source_hp` | 未设置（None） | `low` → 55°C | `low` → 55°C（相同，回退到命名） |
| `air_source_hp` | `"medium"` | `low` → 55°C（忽略目录） | `medium` → 75°C（变化） |

实际风险场景：需要确认现有场景 JSON 中是否有热泵的热源设置了 `grade: "medium"`。如果没有，零行为变化。

```bash
# 验证：全量回归，检查 grade 依赖相关的约束是否仍通过
uv run pytest tests/ -k "heat_source or base_model or supply_temp" -v
```

应在 Fix 1-3 全部应用后运行完整测试套件。

---

## Fix 3: `cluster_weights` 注入

### 动机

`_seasonal_storage.py` 在 `INVESTMENT_CONSTRAINTS` 列表中但从未激活——`_build_base_model()` 不创建 `cluster_weights` Param，`hasattr` 守卫导致静默跳过。投资 LP 可能高估季节性储热投资（SOC 递推不激活）。

### 改动

**`contracts/model_input.py`** — `ModelInput` 新增可选字段：

```python
@dataclass
class ModelInput:
    # ... 已有字段 ...
    cluster_weights: list[float] | None = None  # 按 timestep 展开，长度=n_timesteps
```

**`thermanexus/data/pipeline.py`** — `assemble_model_input()` 中展开并透传：

```python
def assemble_model_input(config, weather, demand_dict, cluster_result):
    # ... 已有逻辑 ...
    # cluster_result.weights = [w0, w1, ..., w(K-1)] (每典型日)
    # 展开为每 timestep 对应其所属典型日的权重
    weights_expanded = None
    if cluster_result:
        weights_expanded = []
        for day_idx in cluster_result.medoid_indices:
            for _ in range(24):
                weights_expanded.append(cluster_result.weights[day_idx])
    return ModelInput(
        demand=demand_mat,
        # ... 其他已有字段 ...
        cluster_weights=weights_expanded,
    )
```

**`thermanexus/optimization/_base_model.py`** — `_build_base_model()` 中注入：

```python
if model_input.cluster_weights is not None:
    # len(cluster_weights) == n_timesteps == len(m.T)
    init = {t: model_input.cluster_weights[t] for t in m.T}
    m.cluster_weights = pyo.Param(m.T, initialize=init)
```

### 验证

投资 LP 含季节性储热 → 求解后 `hasattr(model, "cluster_weights")` 为 True → SOC 跨典型日递推激活 → 储热容量不倾向于无穷大。

---

## Fix 4: NN 训练数据 city_type 感知

### 动机

`train_mpc_policy()` 和 `train_tft()` 使用合成随机数据，不读取 `city_type`。三个 city_type 的 NN 学到同一套分布，无场景特化效果。

### 改动

**1. LP rollout 数据生成** — 新增 `thermanexus/control/synthesis.py`：

```python
def generate_lp_training_data(
    scenario: ScenarioModel,
    n_episodes: int = 200,
    noise_std: float = 0.05,
) -> Iterator[dict]:
    """运行 LP 调度并 record (state, action) 轨迹——用于 NN 训练数据。

    对于每个 episode:
    1. 加载场景 → 投资 LP → 运行 LP（带噪声注入）
    2. 遍历每个 timestep，提取 state/action 对
    3. yield 供训练管线消费
    """
```

state 向量构成：

| 维度 | 来源 | 形状 |
|------|------|------|
| T_out[t:t+H] | 天气预报窗口 | (H,) |
| demand[t:t+H, z] | 各 zone 需求 | (H × Z) |
| T_indoor[t-1, z] | 室内温度历史 | (Z,) |
| SoC[t-1, s] | 储热荷电状态 | (S,) |
| dispatch[t-1, i] | 各热源出力 | (I,) |

action = LP 当前时刻的 `x_out[t, i, z]` 与 `x_charge[t, s, z]`。

**2. 训练入口改造** — `train.py`：

```python
def train_mpc_policy(
    scenario_path: str,
    city_type: CityType,
    n_samples: int = 200,
    output_path: str = "models/",
    epochs: int = 1,
) -> str:
    onnx_path = f"{output_path}/mpc_policy_{city_type.value}.onnx"
    # ...
```

**3. 推理路由** — `control/mpc.py`：

```python
_MODEL_CACHE: dict[str, ort.InferenceSession] = {}

def _model_path_for(scenario: ScenarioModel) -> str:
    ct = scenario.meta.city_type.value
    return f"models/mpc_policy_{ct}.onnx"

def predict(scenario: ScenarioModel, state: np.ndarray) -> dict:
    path = _model_path_for(scenario)
    if path not in _MODEL_CACHE:
        _MODEL_CACHE[path] = ort.InferenceSession(path)
    session = _MODEL_CACHE[path]
    raw = session.run(None, {"input": state[None, :]})[0]
    # ...
```

### 优先级

排在竞赛差异化包（9-step plan）完成之后。当前合成数据已足够演示 NN 加速效果（latency < 15ms vs LP < 0.5s），city_type 路由只是将"NN 有用"升级为"NN 在不同场景下都接近最优"。

---

## 实现顺序

```
Fix 1 → Fix 2 → Fix 3 → [competition package 9 steps] → Fix 4
```

Fix 1-3 可在当前 main 上依次实现和测试（不依赖 competition package 的新约束）。每个 Fix 独立 commit。

## 文件清单

| 文件 | Fix | 改动 |
|------|-----|------|
| `contracts/scenario.py` | #1 | `NetworkParams`: +`emission_type`, `heating_curve` |
| `thermanexus/optimization/_base_model.py` | #1, #2 | 供热曲线查表 + `_source_grade` 顺序反转 |
| `contracts/model_input.py` | #3 | +`cluster_weights` 可选字段 |
| `thermanexus/data/pipeline.py` | #3 | 透传 `cluster_weights` |
| `thermanexus/optimization/_base_model.py` | #3 | +`cluster_weights` Param 注入 |
| `thermanexus/control/synthesis.py` | #4 | 新增 LP rollout 数据生成 |
| `thermanexus/control/train.py` | #4 | `city_type` 参数 + 数据来源切换 |
| `thermanexus/control/forecast.py` | #4 | `city_type` 参数 |
| `thermanexus/control/mpc.py` | #4 | `_model_path_for()` 路由 |

## 验证

```bash
# Fix 1-3 全量回归
uv run pytest tests/ -x -q --cov=thermanexus --cov-report=term-missing

# Fix 4 训练 + 推理（需先有 LP rollout 数据）
uv run python -c "
from thermanexus.control.train import train_mpc_policy
p = train_mpc_policy('config/default.json', 'northern_large', n_samples=10, epochs=1)
print('Model saved to', p)
"
```

## 未完成项（未来扩展）

1. 供热曲线由单线段扩展为多段（Tout-Tsup 折线），已有设计的 HeatingCurve 结构可扩展
2. cluster_weights 在 operation LP 中也可注入（当前仅投资 LP），当前无此需求
3. NN 数据生成的噪声注入策略（当前固定 5%），可改为场景自适应
