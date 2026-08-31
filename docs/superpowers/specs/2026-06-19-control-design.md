# ThermaNexus control/ — 子系统设计规格

> 版本 1.0 · 2026-06-19 · MPC + 神经网络（TFT + ResMLP + ONNX 推理）
> 依赖：config/ + physics/ + optimization/ · 被依赖：API 层

## 1. 模块结构与依赖

```
control/
├── __init__.py       # 导出 public API
├── mpc.py            # 🔲 MPCController——滚动时域、LP/NN 双模式（~200 行）
├── forecast.py       # 🔲 LoadForecasterTFT——72h→48h 预测 + ONNX 导出 + 训练（~250 行）
├── train.py          # 🔲 MPCPolicy ResMLP——训练数据生成 + 训练 + ONNX 导出（~200 行）
└── projection.py     # 🔲 Projection LP——NN 输出投影至可行域（~40 行）
```

**依赖拓扑**：

```
config/ + physics/ + optimization/    ← 上游
         ↓
control/                              ← mpc.py 复用 _build_base_model() + ModelInput
         ↓
API 层 / scripts/
```

**架构规则**：
- control/ 不 import data/——训练数据由 `train.py` 内部生成（调 optimization/solver）或由调用方注入
- control/ 不 import forge/ 或 api/

## 2. mpc.py — MPC 闭环控制器

```python
class MPCController:
    """MPC 滚动时域控制器。

    LP mode（<_build_base_model() 复用 + re-build each step）:
      state + weather → build 48h LP → solve("cost") → 执行首小时 → 1R1C 模拟 → 下一周期

    NN mode（TFT + ResMLP + Projection LP）:
      state + weather → TFT 预测 48h → ResMLP 调度 1h → Projection LP → 执行首小时 → 下一周期
    """

    def __init__(
        self,
        config: Config,
        mode: Literal["lp", "nn"] = "lp",
        forecast_model_path: str | None = None,
        policy_model_path: str | None = None,
    ): ...

    def step(self, state: MPCState, t: int) -> MPCStepResult:
        """单步控制。纯函数——输入状态 → 输出调度 + 预测状态。"""

    def run_simulation(
        self, initial_state: MPCState, n_steps: int, weather: WeatherData,
    ) -> MPCLog:
        """完整闭环仿真。N 步滚动时域——内部调 step() + 物理状态更新。"""

    # Internal
    def _build_mpc_lp(self, state: MPCState) -> ConcreteModel:
        """_build_base_model() + ModelInput 48h 子切片 + 初始状态固定。"""

    def _update_building_state(self, dispatch, T_out, I_solar) -> dict:
        """1R1C 模拟室内温度响应。依赖 physics/building.py。"""


@dataclass
class MPCState:
    T_indoor: list[float]      # 每 zone 当前室内温度 [°C]
    soc: list[float]           # 每储热当前 SOC [MWh]
    T_out_recent: list[float]  # 过去 72h 室外温度（TFT 输入）


@dataclass
class MPCStepResult:
    dispatch: dict[str, dict[str, float]]  # {source_id: {zone_id: MW}}
    T_indoor_pred: list[float]
    soc_pred: list[float]
```

**关键设计**：
- LP mode：每步重建 Pyomo model（D31 + re-build——构建开销 <0.1s，总仿真 <30s）
- NN mode：若任一模型文件缺失 → 自动 fallback LP mode
- 分位数感知调度：P90 用于舒适约束（保守），P50 用于成本报告（Ni 2024）
- 状态更新通过 `physics/building.py` 的 `Building1R1C`——control/ 已允许依赖 physics/

## 3. forecast.py — TFT 负荷预测

```python
class LoadForecasterTFT:
    """Temporal Fusion Transformer。

    Architecture: 4 heads, 4 layers, hidden_dim=256, LSTM encoder hidden=256 (~5M params)
    Input:  past 72h load + T_out + time features (hour, weekday, holiday)
    Output: next 48h quantile forecast (P10, P50, P90)
    """

    def __init__(self, onnx_path: str):
        """加载 ONNX 模型 → ort.InferenceSession。"""
        ...

    def predict(
        self, past_load: np.ndarray, past_temp: np.ndarray, features: dict,
    ) -> QuantileForecast: ...


@dataclass
class QuantileForecast:
    P10: np.ndarray   # [48] — 下界
    P50: np.ndarray   # [48] — 中位
    P90: np.ndarray   # [48] — 上界


def train_tft(
    config: Config, input: ModelInput, output_path: str, epochs: int = 200,
) -> None:
    """离线训练 TFT。

    1. 运行 operation LP 全季 3624h → 完美调度（训练目标）
    2. 注入计量噪声（±2%）+ 温度扰动（±1°C）→ ~35K 增强样本
    3. 训练 TFT：pinball loss（分位数回归），AdamW
    4. 导出 ONNX fp16 → output_path (~12.5 MB)
    """
```

- 模型文件路径：`models/load_forecast.onnx`
- 训练数据：单场景全季 LP + 增强（先 A 方案——Sprint 4；B 方案多场景扩展留到后）

## 4. train.py — ResMLP 策略网络

```python
class MPCPolicy:
    """ResMLP MPC 策略网络。

    Architecture: 5 residual blocks, hidden_dim=512, LayerNorm, GELU (~1.3M params)
    Input:  48h load forecast + current SOC + T_in + time features (state dim ~80)
    Output: dispatch for 8 sources × Z zones + storage charge/discharge (action dim ~30)
    """

    def __init__(self, onnx_path: str): ...

    def predict(self, state: MPCState, forecast: QuantileForecast) -> dict:
        """状态 + 预测 → 调度动作 dict。"""


def train_mpc_policy(
    config: Config, n_samples: int = 10_000, output_path: str, epochs: int = 500,
) -> None:
    """离线训练 ResMLP。

    1. 运行 MPC LP ~10,000 次——随机初始 SOC (0–100%) + T_indoor (18–22°C) + 气象扰动
    2. 收集 (state, optimal_action) 对
    3. 训练 ResMLP：MSE + augmented Lagrangian 约束违反惩罚
    4. 导出 ONNX fp16 → output_path (~2.6 MB)
    """
```

- 模型文件路径：`models/mpc_policy.onnx`
- 训练数据：单场景 × 10K 随机初始状态（先 A 方案——Sprint 4）

## 5. projection.py — Projection LP

```python
def project_to_feasible(
    dispatch_raw: dict[str, dict[str, float]],   # {source: {zone: MW}}
    state: MPCState,
    config: Config,
    input: ModelInput,                            # 48h 子切片
) -> dict[str, dict[str, float]]:
    """将 NN 输出投影至可行域。

    构建微型 Pyomo LP（~100 var：紧邻 NN 输出的 slack 变量）：
    - 最小化 |dispatch − dispatch_raw|₂
    - s.t. C2 热平衡 + C3 储热动态 + C7 舒适约束
    - HiGHS 求解 <5ms

    独立函数——可被 mpc.py、train.py、benchmarks.py 复用。
    """
```

- 推导 17 已形式化——`dispatch_raw` 到 feasible dispatch 的投影存在且唯一
- 独立模块——不 import mpc.py 或 forecast.py（仅依赖 Pyomo + optimization/ 约束工厂）

## 6. ONNX 生命周期

- **训练**（离线, PyTorch）：`train_tft()` / `train_mpc_policy()` —— `control/train.py` + `control/forecast.py`
- **导出**：fp16, dynamic batch dim, 存入 `models/`
- **加载**：FastAPI `startup` 事件 → `ort.InferenceSession("models/load_forecast.onnx")` → `app.state`
- **推理**：`mpc.py` 通过构造函数注入 ONNX 路径 → 内部创建 `InferenceSession`。各模块管理自己的模型——无集中 ModelStore（2 个模型不值得新增抽象）

## 7. TDD 测试策略

| 模块 | 测试数（预估） | 关键断言 |
|------|--------------|---------|
| `mpc.py` | ~10 | `run_simulation()` T_in ∈ [18,22]°C 全程、LP mode 收敛、NN mode fallback 正确 |
| `forecast.py` | ~8 | `predict()` 输出长度 = 48、P10 ≤ P50 ≤ P90、ONNX 加载不崩溃 |
| `train.py` | ~6 | ONNX 可加载、输出 shape 匹配 `dispatch` 维数、MSE 随 epoch 递减 |
| `projection.py` | ~6 | 随机 dispatch_raw 投影后满足热平衡、|投影后 − 原始|₂ ≤ 预投影误差 |

**TDD 顺序**：
1. `projection.py`——零 control 内部依赖
2. `mpc.py` LP mode——依赖 _build_base_model()（optimization/ 需可用）
3. `forecast.py`——依赖 ONNX（需 dummy 模型或 mock）
4. `train.py`——依赖 mpc.py LP mode（生成训练数据）+ PyTorch

**覆盖率目标**：≥80%。

## 8. 关键决策记录

| # | 决策 | 选择 |
|---|------|------|
| 1 | MPC LP mode 模型复用 | 每步重建 ConcreteModel（构建 <0.1s + 求解 <0.5s） |
| 2 | MPC 闭环编排 | 在 mpc.py 内部——API 层只调 `run_simulation()` |
| 3 | TFT 训练数据 | 单场景全季 LP + 噪声增强（先 A，后 B） |
| 4 | ResMLP 训练数据 | 单场景 × 10K 随机初始状态（先 A） |
| 5 | Projection LP | 独立 `projection.py`——可被 mpc/train/benchmarks 复用 |
| 6 | ONNX 模型管理 | 各模块自行加载/推理——无集中 ModelStore |

## 9. 依赖的推导文档

| # | 推导 | 支撑的模块 |
|---|------|----------|
| 09 | MPC 递归可行性 | `mpc.py` |
| 17 | 投影 LP 可行性 | `projection.py` |
| 25 🔲 | TFT 架构选型 | `forecast.py` |
| 26 🔲 | ResMLP 策略网络 | `train.py` |
| 27 🔲 | 分位数感知 MPC | `mpc.py`（P90 舒适/P50 成本） |

---

*control/ 设计规格 · 版本 1.0 · 2026-06-19*
