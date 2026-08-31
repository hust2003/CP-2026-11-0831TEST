# NN 训练实装：TFT + ResMLP 从 stub 到生产级

> 版本 1.1 · 2026-07-21 · Sprint 4 核心功能
> 状态：设计定稿 — 待实施
> 负责人：TBD
> 前置设计：`2026-07-06-gap-closure-nn-training-forecast-design.md`（推导 25/26）

## 1. 背景与范围

### 1.1 当前状态

`thermanexus/control/forecast.py::train_tft()` 和 `thermanexus/control/train.py::train_mpc_policy()` 均为 stub——生成常数 ONNX 模型，标注 `Sprint 4: replace with real training`。NN-MPC 模式不可用，仅 LP 模式运行。

### 1.2 本设计范围

**P0（本次实施）**：将两个 stub 替换为生产级训练代码，并同步更新推理类。

| 模型 | 文件 | 修改内容 |
|------|------|---------|
| TFT 负荷预测 | `thermanexus/control/forecast.py` | `LoadForecasterTFT` 推理类适配新模型格式 + `train_tft()` 真训练（pytorch-forecasting TFT + PF Trainer + ONNX 导出） |
| ResMLP 策略网络 | `thermanexus/control/train.py` | `MPCPolicy` 推理类适配新模型格式 + `train_mpc_policy()` 真训练（纯 PyTorch ResMLP + 自定义训练循环 + ONNX 导出） |

**关键约束**：无 ONNX 导出降级策略——PF TFT 必须成功导出，若算子不兼容则在导出层解决。

**P1（后续实施，不在本次范围）**：见 §6 节。

### 1.3 与前置设计的关系

本设计继承 `2026-07-06-gap-closure-nn-training-forecast-design.md` 的超参规格和架构决策（§3.4/3.6），但在实现路径上有两点偏差：

| 项 | 前置设计 | 本设计 | 理由 |
|---|---------|--------|------|
| TFT 实现 | 手写 Temporal Fusion Transformer | **pytorch-forecasting 库** | 生产级 Trainer 开箱即用（early stopping、lr scheduler、checkpoint），减少自写代码量 |
| 数据策略 | 直接 LP 生成 | **两阶段渐进**（先合成数据跑通 → LP 适配器后续接入） | LP 管线可能有未发现 bug，先用合成数据隔离训练代码问题 |

超参规格（hidden_dim、attention_heads、batch_size、lr schedule 等）**与前置设计完全一致**，确保与推导 25/26 对齐。

## 2. 架构概览

```
┌──────────────────────────────────────────────────────────┐
│                  调用方 (API / 脚本)                       │
│  train_tft(config, model_input, "models/load_forecast.onnx") │
│  train_mpc_policy(config, n_samples, "models/mpc_policy.onnx") │
└─────────────┬──────────────────────────┬─────────────────┘
              │                          │
              ▼                          ▼
┌───────────────────────┐  ┌────────────────────────────────┐
│  forecast.py           │  │  train.py                       │
│  (LoadForecasterTFT    │  │  (MPCPolicy 推理类              │
│   推理类, 适配新模型)   │  │   适配新模型)                   │
│  + train_tft() 真训练  │  │  + train_mpc_policy() 真训练     │
│  + _SyntheticDemandData│  │  + _SyntheticMPCData            │
│  + _SyntheticDemandData│  │  + _ResMLPModel                 │
│  + _build_tft_dataset  │  │  + _TrainingLoop (通用)          │
│  + _export_tft_onnx    │  │  + _export_resmlp_onnx          │
│  + _load_training_cfg()│  │                                 │
└──────────┬────────────┘  └──────────────┬─────────────────┘
           │                              │
           ▼                              ▼
┌───────────────────────┐  ┌────────────────────────────────┐
│ pytorch-forecasting    │  │ 纯 PyTorch                      │
│ TemporalFusionTransformer│ │ _ResMLPModel                    │
│ + QuantileLoss         │  │  (5 residual blocks, LN, GELU)  │
│ + PF Trainer           │  │ + AdamW + CosineAnnealing       │
│   (early stopping,     │  │ + EarlyStopping                 │
│    lr scheduler,       │  │ + CheckpointManager             │
│    gradient clipping)  │  │ + Epoch logging                 │
└───────────────────────┘  └────────────────────────────────┘
           │                              │
           └──────────┬───────────────────┘
                      ▼
         ┌────────────────────────────┐
         │ data/config/training.yaml   │
         │ (TFT + ResMLP 超参, seed)   │
         └────────────────────────────┘
```

**核心约束**：
- **推理类需适配**：`LoadForecasterTFT` 和 `MPCPolicy` 必须与新训练模型的 ONNX 输出格式对齐（当前合成模型为常数输出，新模型为真实推理，输出解析逻辑需更新）
- 训练代码保持在现有文件中，通过 `_` 前缀私有函数组织
- 不新增文件（超参走 YAML 而非新 Python 模块）

## 3. TFT 训练设计

### 3.1 数据流

```
data/config/training.yaml ──→ _load_training_cfg() ──→ cfg: dict
                                                         │
合成数据 / LP 输出 ──→ _SyntheticDemandData ──→ pd.DataFrame ──→ _build_tft_dataset()
                                                                    │
                                                      TimeSeriesDataSet (PF)
                                                                    │
                                                      DataLoader (PF)
                                                                    │
┌───────────────────────────────────────────────────────────────────┐
│ TFT Model (pytorch-forecasting)                                    │
│   hidden_dim=256, attention_heads=4, lstm_layers=4, dropout=0.1   │
│   loss = QuantileLoss([0.1, 0.5, 0.9])                            │
│   input: [batch, 72, 6]                                           │
│     (load, temp, hour_sin, hour_cos, weekday, holiday)            │
│   output: [batch, 48, 3] (P10, P50, P90)                          │
└───────────────────────────────────────────────────────────────────┘
           │
           ▼
PF Trainer.fit()
  ├── AdamW (lr=1e-3, weight_decay=1e-4)
  ├── CosineAnnealingLR (T_max=epochs, eta_min=1e-5)
  ├── EarlyStopping (patience=50, monitor=val_loss)
  └── GradientClipping (clip_value=1.0)
           │
           ▼
_export_tft_onnx()  →  models/load_forecast.onnx (fp16)
```

### 3.2 合成数据生成 (`_SyntheticDemandData`)

阶段 1 用正弦+噪声模拟单 zone 负荷（与推导 26 §3.1 对齐，但简化为单 zone）：

```python
def _SyntheticDemandData(n_timesteps=3648, cfg_synthetic: dict) -> pd.DataFrame:
    """生成合成供热负荷时序。

    日周期 + 年周期 + 高斯噪声，模拟 120 天供热季。
    输出 DataFrame 列: time_idx, load_MW, temp_C, hour_sin, hour_cos, weekday, holiday
    """
    rng = np.random.default_rng(cfg_synthetic.get("seed", 42))
    t = np.arange(n_timesteps)
    base = cfg_synthetic["base_load"]
    daily_amp = cfg_synthetic["daily_amplitude"]
    yearly_amp = cfg_synthetic["yearly_amplitude"]
    noise_std = cfg_synthetic["noise_std"]

    # 负荷 = 基准 + 日周期 + 年周期 + 噪声
    load = (
        base
        + daily_amp * np.sin(2 * np.pi * t / 24)
        + yearly_amp * np.sin(2 * np.pi * t / 8760 - np.pi / 2)
        + rng.normal(0, noise_std, n_timesteps)
    )
    # 室外温度 = 年周期 + 噪声
    temp = (
        5.0
        + 15.0 * np.sin(2 * np.pi * t / 8760 - np.pi / 2)
        + rng.normal(0, 2.0, n_timesteps)
    )
    # 时间特征
    hour = t % 24
    hour_sin = np.sin(2 * np.pi * hour / 24)
    hour_cos = np.cos(2 * np.pi * hour / 24)
    weekday = (t // 24) % 7
    holiday = (weekday >= 5).astype(float)  # 周末视为假日

    return pd.DataFrame({
        "time_idx": t,
        "load_MW": load,
        "temp_C": temp,
        "hour_sin": hour_sin,
        "hour_cos": hour_cos,
        "weekday": weekday,
        "holiday": holiday,
        "group_id": "zone_0",  # PF 需要 group_id 列
    })
```

### 3.3 数据适配层 (`_build_tft_dataset`)

```python
def _build_tft_dataset(
    df: pd.DataFrame,
    cfg: dict,
) -> TimeSeriesDataSet:
    """将 raw DataFrame 转为 pytorch-forecasting TimeSeriesDataSet。

    后续接 LP 数据时，只需替换 df 的构造逻辑，此函数接口不变。
    """
    from pytorch_forecasting import TimeSeriesDataSet

    return TimeSeriesDataSet(
        df,
        time_idx="time_idx",
        target="load_MW",
        group_ids=["group_id"],
        min_encoder_length=cfg["past_window"] // 2,
        max_encoder_length=cfg["past_window"],
        min_prediction_length=cfg["forecast_horizon"],
        max_prediction_length=cfg["forecast_horizon"],
        time_varying_known_reals=["hour_sin", "hour_cos", "weekday", "holiday"],
        time_varying_unknown_reals=["load_MW", "temp_C"],
        target_normalizer="auto",
    )
```

### 3.4 ONNX 导出 (`_export_tft_onnx`)

pytorch-forecasting TFT 的 `forward()` 接收字典 `x = {"encoder_cont": ..., "decoder_cont": ...}`，与推理类期望的扁平 `[1, 72, 6]` 张量格式不同。

**解决方案**：包装 `ONNXForwardWrapper`：

```python
class _TFTOnnxWrapper(nn.Module):
    """将 PF TFT 包装为接受扁平张量的 ONNX 兼容模型。"""

    def __init__(self, tft_model: TemporalFusionTransformer):
        super().__init__()
        self.tft = tft_model

    def forward(self, encoder_cont: torch.Tensor) -> torch.Tensor:
        # encoder_cont: [1, 72, 6]
        # 构造 decoder_cont: [1, 48, 6]（用最后已知时间特征外推）
        decoder_cont = encoder_cont[:, -48:, :].detach()
        x = {
            "encoder_cont": encoder_cont,
            "decoder_cont": decoder_cont,
        }
        prediction = self.tft(x)  # [1, 48, 3]
        return prediction
```

导出参数：

```python
torch.onnx.export(
    wrapper,
    dummy_input,  # torch.randn(1, 72, 6)
    output_path,
    input_names=["input"],
    output_names=["output"],
    dynamic_axes={"input": {0: "batch"}, "output": {0: "batch"}},
    opset_version=17,
)
```

导出成功后用 float16 量化（fp16），减小模型尺寸 ~50%。

### 3.5 训练主函数 (`train_tft`)

替换现有 stub 后的签名不变：

```python
def train_tft(
    config: Config,
    model_input: ModelInput,
    output_path: str,
    epochs: int = 200,
) -> None:
    """Offline training of the TFT load forecasting model.

    两阶段策略：
    - 阶段 1（本次）：合成数据 + 训练 → ONNX
    - 阶段 2（后续）：LP 完美调度 + 噪声 → 替换 _SyntheticDemandData

    Parameters
    ----------
    config : Config
        Top-level configuration（保留参数，用于阶段 2 推断维度）。
    model_input : ModelInput
        Full-season data（阶段 2 使用，阶段 1 忽略）。
    output_path : str
        ONNX 导出路径。
    epochs : int
        训练轮数，覆盖 YAML 默认值。
    """
```

内部流程：加载 YAML 配置 → 生成合成数据 → 构建 TimeSeriesDataSet → 构造 TFT 模型 → PF Trainer.fit() → ONNX 导出。

## 4. ResMLP 训练设计

### 4.1 数据流

```
data/config/training.yaml ──→ _load_training_cfg() ──→ cfg: dict
                                                         │
合成数据 ──→ _SyntheticMPCData ──→ (state, action) TensorDataset
                                                 │
┌────────────────────────────────────────────────┐
│ _ResMLPModel (纯 PyTorch)                       │
│   5 residual blocks, hidden_dim=512, LN, GELU  │
│   input: [batch, state_dim≈80]                 │
│   output: [batch, action_dim≈32]               │
└────────────────────────────────────────────────┘
           │
           ▼
_TrainingLoop.fit()
  ├── AdamW (lr=1e-3, weight_decay=1e-4)
  ├── CosineAnnealingLR
  ├── EarlyStopping (patience=20)
  ├── GradientClipping (max_norm=1.0)
  ├── CheckpointManager (save best)
  └── Epoch logging
           │
           ▼
_export_resmlp_onnx()  →  models/mpc_policy.onnx (fp16)
```

### 4.2 模型结构 (`_ResMLPModel`)

```python
class _ResMLPModel(nn.Module):
    """ResMLP 策略网络 — 状态 → 调度。

    5 个残差块，hidden_dim=512，LayerNorm，GELU（约 1.3M 参数）。
    """

    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 512,
                 n_blocks: int = 5, dropout: float = 0.1):
        super().__init__()
        self.input_proj = nn.Linear(state_dim, hidden_dim)
        self.blocks = nn.Sequential(*[
            _ResMLPBlock(hidden_dim, dropout) for _ in range(n_blocks)
        ])
        self.output_proj = nn.Linear(hidden_dim, action_dim)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.input_proj(x)
        h = self.blocks(h)
        return self.output_proj(h)


class _ResMLPBlock(nn.Module):
    """单个残差块：LayerNorm → Linear → GELU → Dropout → 残差。"""

    def __init__(self, dim: int, dropout: float):
        super().__init__()
        self.norm = nn.LayerNorm(dim)
        self.fc1 = nn.Linear(dim, dim * 4)
        self.act = nn.GELU()
        self.drop = nn.Dropout(dropout)
        self.fc2 = nn.Linear(dim * 4, dim)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.norm(x)
        h = self.fc1(h)
        h = self.act(h)
        h = self.drop(h)
        h = self.fc2(h)
        return x + h  # 残差连接
```

### 4.3 损失函数

```python
def _resmlp_loss(
    pred: torch.Tensor,
    target: torch.Tensor,
    lambda_bal: float = 1.0,
    lambda_soc: float = 0.5,
) -> torch.Tensor:
    """MSE + 增广拉格朗日约束违反惩罚。

    与推导 26 §3.6 一致：
    - λ_bal=1.0: 供需平衡约束
    - λ_soc=0.5: 储热 SOC 约束
    """
    mse = F.mse_loss(pred, target)
    # 约束违反惩罚（简化版：非负约束 + L2 正则）
    neg_violation = torch.relu(-pred).pow(2).mean()
    return mse + lambda_bal * neg_violation
```

### 4.4 通用训练循环 (`_TrainingLoop`)

生产级功能封装为可复用类：

```python
class _TrainingLoop:
    """通用生产级训练循环。

    功能：
    - Early Stopping (patience, monitor val_loss)
    - CosineAnnealingLR scheduler
    - Gradient Clipping (clip_grad_norm_)
    - Checkpoint Manager (save best model state_dict)
    - Epoch logging (train/val loss + lr)
    - Reproducibility (seed 控制)
    """

    def __init__(
        self,
        model: nn.Module,
        optimizer: optim.Optimizer,
        loss_fn: Callable,
        cfg: dict,
        device: str = "cpu",
    ): ...

    def fit(
        self,
        train_loader: DataLoader,
        val_loader: DataLoader,
        epochs: int,
        output_path: str,
    ) -> dict[str, list[float]]:
        """训练 + 验证 + checkpoint + early stopping。

        Returns
        -------
        history : dict
            {"train_loss": [...], "val_loss": [...], "lr": [...]}
        """
```

### 4.5 合成 MPC 数据 (`_SyntheticMPCData`)

阶段 1 用随机状态 + 随机动作：

```python
def _SyntheticMPCData(
    n_samples: int,
    state_dim: int,
    action_dim: int,
    seed: int = 42,
) -> TensorDataset:
    """合成 (state, action) 对。

    阶段 1 用随机数据验证训练链路；
    阶段 2 替换为 MPC LP rollout 生成的真实 (state, optimal_action)。
    """
    rng = np.random.default_rng(seed)
    states = rng.standard_normal((n_samples, state_dim)).astype(np.float32)
    actions = rng.uniform(0, 50, (n_samples, action_dim)).astype(np.float32)
    return TensorDataset(torch.from_numpy(states), torch.from_numpy(actions))
```

### 4.6 ONNX 导出 (`_export_resmlp_onnx`)

ResMLP 结构简单，ONNX 导出无兼容性问题：

```python
def _export_resmlp_onnx(
    model: nn.Module,
    state_dim: int,
    output_path: str,
) -> None:
    model.eval()
    dummy = torch.randn(1, state_dim)
    torch.onnx.export(
        model,
        dummy,
        output_path,
        input_names=["input"],
        output_names=["output"],
        dynamic_axes={"input": {0: "batch"}, "output": {0: "batch"}},
        opset_version=17,
    )
    # fp16 量化
    ...
```

### 4.7 训练主函数 (`train_mpc_policy`)

替换现有 stub 后的签名不变：

```python
def train_mpc_policy(
    config: Config,
    n_samples: int = 10_000,
    output_path: str = "models/mpc_policy.onnx",
    epochs: int = 500,
) -> None:
    """Offline training of the ResMLP MPC policy network.

    两阶段策略：
    - 阶段 1（本次）：合成数据 + 训练 → ONNX
    - 阶段 2（后续）：MPC LP rollout → 替换 _SyntheticMPCData
    """
```

## 5. 推理类适配

训练模型替换后，ONNX 输出从常数变为真实推理值，推理类需相应适配。

### 5.1 `LoadForecasterTFT` 适配

**当前问题**：现有推理类硬编码了 `n_sources=8`、`n_zones=4` 等常量，且输出解析假设固定 shape。新训练模型的输出维度由训练数据决定。

**适配要点**：

| 项 | 当前 | 适配后 |
|---|------|--------|
| 输出 shape | 固定 `[1, 48, 3]` | 保持不变（forecast_horizon=48, quantiles=3） |
| 分位数解析 | `forecast[:, 0]` → P10 | 不变 |
| 输入预处理 | 手动 stack 6 特征 | 不变（ONNX 输入格式 `[1, 72, 6]` 由 `_TFTOnnxWrapper` 保证） |
| 归一化 | 无 | 若训练时用了 `target_normalizer="auto"`，推理时需读取 ONNX metadata 中的 mean/std 做反归一化 |

**新增**：从 ONNX metadata 读取归一化参数（`encoder_mean`, `encoder_std`），推理输出做反归一化。

### 5.2 `MPCPolicy` 适配

**当前问题**：现有推理类从 ONNX `custom_metadata_map` 读取 `source_ids` 和 `zone_ids`，但合成模型无此 metadata。新训练模型需写入正确的 metadata。

**适配要点**：

| 项 | 当前 | 适配后 |
|---|------|--------|
| source/zone IDs | 从 ONNX metadata 读取，fallback 到 `src_0..7` / `zone_0..3` | 训练时写入真实 IDs 到 ONNX metadata |
| 输出维度 | `n_sources × n_zones` | 训练时由 Config 推断，写入 ONNX |
| 非负截断 | `max(action[idx], 0.0)` | 保留（物理约束） |
| 动作解析 | 按 source×zone 顺序展开 | 不变 |

**新增**：`_export_resmlp_onnx()` 导出时将 `source_ids`、`zone_ids`、`state_dim`、`action_dim` 写入 ONNX `custom_metadata_map`。

## 6. 超参配置

### 5.1 YAML 结构 (`data/config/training.yaml`)

```yaml
# 训练超参 — TFT + ResMLP 分段管理。
# 修改后立即生效，无需重启。
# 与推导 25/26 超参规格对齐。

seed: 42

tft:
  # ── 架构（推导 26 §3.4） ──
  hidden_dim: 256
  attention_heads: 4
  lstm_layers: 4
  dropout: 0.1
  # ── 数据窗口 ──
  past_window: 72
  forecast_horizon: 48
  quantiles: [0.1, 0.5, 0.9]
  # ── 优化（推导 26 §7） ──
  learning_rate: 0.001
  weight_decay: 0.0001          # 1e-4，与前置设计一致
  batch_size: 256               # 与前置设计一致
  max_epochs: 500               # 与前置设计一致
  # ── 训练控制 ──
  early_stopping_patience: 50   # 与前置设计一致
  gradient_clip_val: 1.0
  # ── 合成数据参数（阶段 1） ──
  synthetic:
    n_timesteps: 3648           # 完整供热季
    base_load: 50.0
    daily_amplitude: 30.0
    yearly_amplitude: 10.0
    noise_std: 5.0

resmlp:
  # ── 架构（推导 26 §3.6） ──
  hidden_dim: 512
  n_residual_blocks: 5
  dropout: 0.1
  # ── 维度（阶段 1 兜底值，阶段 2 由 Config 推断） ──
  state_dim: 80
  action_dim: 32
  # ── 优化 ──
  learning_rate: 0.001
  weight_decay: 0.0001
  batch_size: 128
  max_epochs: 500
  # ── 训练控制 ──
  early_stopping_patience: 20
  gradient_clip_val: 1.0
  # ── 约束惩罚系数（推导 26 §3.6） ──
  lambda_balance: 1.0
  lambda_soc: 0.5
  # ── 合成数据参数（阶段 1） ──
  synthetic:
    n_samples: 10000            # 与推导 26 一致
    state_dim: 80
    action_dim: 32
```

### 5.2 配置加载

```python
def _load_training_cfg(path: str = "data/config/training.yaml") -> dict:
    """加载 YAML 训练配置。"""
    import yaml
    with open(path) as f:
        return yaml.safe_load(f)
```

`yaml` 已在项目依赖中（`pyyaml>=6.0`），无需新增依赖。

## 7. 后续实施（P1，不在本次范围）

以下功能在 `2026-07-06-gap-closure-nn-training-forecast-design.md` 中已设计，但不在本次 Sprint 4 实施：

| 功能 | 依赖 | 优先级 |
|------|------|--------|
| LP 数据适配器（替换合成数据） | LP 管线稳定 | P1 |
| 时序交叉验证 (`control/cv.py`) | 训练代码就位后 | P1 |
| TFT Attention 归因提取 (`control/attribution.py`) | ONNX 导出稳定后 | P1 |
| 长期需求增长预测 | contracts 字段 + 数据适配 | P1 |
| 数据缺失预处理 (`data/quality.py`) | 真实数据接入后 | P2 |
| 超参搜索（Optuna/Ray Tune） | 训练链路稳定后 | P2 |

## 8. 依赖变更

```toml
# pyproject.toml — dependencies 新增
"torch>=2.4",
"pytorch-forecasting>=1.1.0",
```

其余（`onnx`、`onnxruntime`、`pyyaml`、`numpy`、`pandas`）已在现有依赖中。

## 9. 测试策略

| 测试 | 文件 | 内容 | 耗时目标 |
|------|------|------|---------|
| 配置加载 | `tests/test_training_config.py` | YAML 加载、字段完整性、默认值回退 | <1s |
| TFT smoke | `tests/test_train_tft.py` | 合成数据 + 2 epoch + loss 下降 + ONNX 导出 + `LoadForecasterTFT` 推理 | <30s |
| ResMLP smoke | `tests/test_train_resmlp.py` | 合成数据 + 2 epoch + loss 下降 + ONNX 导出 + `MPCPolicy` 推理 | <30s |
| 端到端链路 | 扩展已有测试 | 训练 → ONNX → 推理 → MPC 集成 | <60s |

所有测试用小数据（2 epoch，小 batch），CI 友好。

## 10. 验证标准

**完成定义**（Definition of Done）：

1. `train_tft()` 用合成数据训练后 loss 单调下降
2. 导出的 `load_forecast.onnx` 能被现有 `LoadForecasterTFT` 类正常加载和推理
3. `train_mpc_policy()` 用合成数据训练后 loss 单调下降
4. 导出的 `mpc_policy.onnx` 能被现有 `MPCPolicy` 类正常加载和推理
5. 训练后的模型替换合成模型后，MPC 完整控制链路（NN mode）跑通
6. `ruff check` + `mypy --strict` + `pytest --cov-fail-under=80` 全通过

## 11. 风险与缓解

| 风险 | 概率 | 缓解 |
|------|------|------|
| pytorch-forecasting TFT ONNX 算子不兼容 | 中 | 在 `_TFTOnnxWrapper` 导出层解决（opset 调整 / 算子替换），无降级路径 |
| PF API 与项目 Python 3.14 不兼容 | 低 | 先 `uv sync` 试装 |
| 训练时间过长（PF Trainer 默认配置） | 中 | 超参 YAML 可调 batch_size/epochs；SLURM 提交大训练 |
| 合成数据与真实数据分布差异大 | 高（预期内） | 阶段 2 LP 适配器解决，本次只验证链路 |
| 推理类反归一化与训练归一化不一致 | 中 | 训练时将 mean/std 写入 ONNX metadata，推理类读取同一 metadata |
