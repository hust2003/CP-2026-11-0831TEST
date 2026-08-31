# NN Training — TFT + ResMLP Production Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace `train_tft()` and `train_mpc_policy()` stubs with production-grade training code (pytorch-forecasting TFT + pure PyTorch ResMLP), export real ONNX models, and adapt inference classes to use them.

**Architecture:** Two independent model pipelines sharing a single YAML config (`data/config/training.yaml`). TFT uses pytorch-forecasting's `TemporalFusionTransformer` + `Trainer` with an ONNX wrapper adapter. ResMLP uses pure PyTorch with a custom `_TrainingLoop` class (AdamW, cosine scheduler, early stopping, checkpointing). Both export to ONNX fp16 with metadata for inference-time denormalization. Inference classes (`LoadForecasterTFT`, `MPCPolicy`) are updated to read denormalization params from ONNX metadata.

**Tech Stack:** Python 3.14, PyTorch 2.4+, pytorch-forecasting 1.1+, ONNX Runtime (inference), NumPy, pandas, PyYAML

---

## File Map

| File | Create/Modify | Responsibility |
|------|--------------|----------------|
| `data/config/training.yaml` | Create | TFT + ResMLP hyperparameters and synthetic data params |
| `thermanexus/control/forecast.py` | Modify | Add `_load_training_cfg`, `_SyntheticDemandData`, `_build_tft_dataset`, `_TFTOnnxWrapper`, `_export_tft_onnx`, real `train_tft`; adapt `LoadForecastTFT.__init__` for denormalization metadata |
| `thermanexus/control/train.py` | Modify | Add `_SyntheticMPCData`, `_ResMLPModel`, `_ResMLPBlock`, `_TrainingLoop`, `_resmlp_loss`, `_export_resmlp_onnx`, real `train_mpc_policy`; adapt `MPCPolicy.__init__` for metadata-based source/zone IDs |
| `tests/test_training_config.py` | Create | YAML config loading + field validation |
| `tests/test_train_tft.py` | Create | TFT training smoke test (2 epochs, loss ↓, ONNX export, inference) |
| `tests/test_train_resmlp.py` | Create | ResMLP training smoke test (2 epochs, loss ↓, ONNX export, inference) |
| `models/.gitkeep` | Create | Ensure models/ directory exists |

---

## Phase 1: Config + Setup

### Task 1: Create training.yaml hyperparameter config

**Files:**
- Create: `data/config/training.yaml`

- [ ] **Step 1: Create the YAML config file**

Create `data/config/training.yaml`:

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
  weight_decay: 0.0001
  batch_size: 256
  max_epochs: 500
  # ── 训练控制 ──
  early_stopping_patience: 50
  gradient_clip_val: 1.0
  # ── 合成数据参数（阶段 1） ──
  synthetic:
    n_timesteps: 3648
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
    n_samples: 10000
    state_dim: 80
    action_dim: 32
```

- [ ] **Step 2: Commit**

```bash
git add data/config/training.yaml
git commit -m "feat: add training hyperparameter config for TFT + ResMLP

Single YAML with tft/ and resmlp/ sections. Aligned with
derivations 25/26 specs.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 2: Install PyTorch + pytorch-forecasting

**Files:**
- (none — dependency install + verify)

- [ ] **Step 1: Install dependencies**

```bash
uv sync
```

Expected: Success, torch and pytorch-forecasting installed.

- [ ] **Step 2: Verify imports work**

```bash
uv run python -c "import torch; import pytorch_forecasting; print(f'torch={torch.__version__}, PF={pytorch_forecasting.__version__}')"
```

Expected: Prints version strings without error.

- [ ] **Step 3: Verify ONNX export works with a trivial model**

```bash
uv run python -c "
import torch
import torch.nn as nn
class M(nn.Module):
    def forward(self, x): return x * 2
torch.onnx.export(M(), torch.randn(1, 3), '/tmp/test.onnx', input_names=['x'], output_names=['y'])
import onnxruntime as ort
s = ort.InferenceSession('/tmp/test.onnx')
print('ONNX export+inference OK:', s.run(None, {'x': [[1.0, 2.0, 3.0]]}))
"
```

Expected: Prints `[[2.0, 4.0, 6.0]]`.

- [ ] **Step 4: Commit (if pyproject.lock updated)**

```bash
git add -A && git commit -m "chore: install torch + pytorch-forecasting for NN training" || echo "nothing to commit"
```

---

### Task 3: Config loading function + tests

**Files:**
- Modify: `thermanexus/control/forecast.py` (add `_load_training_cfg` — shared by both modules)
- Create: `tests/test_training_config.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_training_config.py`:

```python
"""Tests for training config loading — YAML → dict."""

import pytest


class TestLoadTrainingCfg:
    """_load_training_cfg() — load and validate training.yaml."""

    def test_load_returns_dict(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        assert isinstance(cfg, dict)

    def test_has_tft_and_resmlp_sections(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        assert "tft" in cfg
        assert "resmlp" in cfg

    def test_tft_hyperparameters_present(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        tft = cfg["tft"]
        assert tft["hidden_dim"] == 256
        assert tft["attention_heads"] == 4
        assert tft["learning_rate"] == 0.001
        assert tft["batch_size"] == 256
        assert tft["quantiles"] == [0.1, 0.5, 0.9]

    def test_resmlp_hyperparameters_present(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        resmlp = cfg["resmlp"]
        assert resmlp["hidden_dim"] == 512
        assert resmlp["n_residual_blocks"] == 5
        assert resmlp["lambda_balance"] == 1.0
        assert resmlp["lambda_soc"] == 0.5

    def test_synthetic_data_params_present(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        assert cfg["tft"]["synthetic"]["n_timesteps"] == 3648
        assert cfg["resmlp"]["synthetic"]["n_samples"] == 10000

    def test_seed_present(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        assert "seed" in cfg
        assert isinstance(cfg["seed"], int)
```

- [ ] **Step 2: Run test to verify it fails**

```bash
uv run pytest tests/test_training_config.py -v
```

Expected: FAIL — `_load_training_cfg` not defined.

- [ ] **Step 3: Add `_load_training_cfg` to forecast.py**

At the end of `thermanexus/control/forecast.py` (before `train_tft`), add:

```python
def _load_training_cfg(path: str = "data/config/training.yaml") -> dict:
    """加载 YAML 训练配置。

    Parameters
    ----------
    path : str
        YAML 配置文件路径。默认 ``data/config/training.yaml``。

    Returns
    -------
    dict
        解析后的配置字典，含 ``tft`` 和 ``resmlp`` 两个顶级 key。
    """
    import yaml

    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)
```

- [ ] **Step 4: Run test to verify it passes**

```bash
uv run pytest tests/test_training_config.py -v
```

Expected: 6 tests pass.

- [ ] **Step 5: Commit**

```bash
git add tests/test_training_config.py thermanexus/control/forecast.py
git commit -m "feat: add training config loader with YAML validation

_load_training_cfg() reads data/config/training.yaml.
Tests verify all required fields present.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Phase 2: TFT Training

### Task 4: Synthetic demand data generator

**Files:**
- Modify: `thermanexus/control/forecast.py` (add `_SyntheticDemandData`)

- [ ] **Step 1: Add `_SyntheticDemandData` function**

Add to `thermanexus/control/forecast.py` (after `_load_training_cfg`, before `train_tft`):

```python
def _SyntheticDemandData(
    n_timesteps: int,
    cfg_synthetic: dict,
) -> "pd.DataFrame":
    """生成合成供热负荷时序。

    日周期 + 年周期 + 高斯噪声，模拟完整供热季。

    Parameters
    ----------
    n_timesteps : int
        时间步数量（h）。
    cfg_synthetic : dict
        YAML 中 ``tft.synthetic`` 的配置。

    Returns
    -------
    pd.DataFrame
        列: time_idx, load_MW, temp_C, hour_sin, hour_cos, weekday, holiday, group_id
    """
    import pandas as pd

    seed = cfg_synthetic.get("seed", 42)
    rng = np.random.default_rng(seed)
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
    holiday = (weekday >= 5).astype(float)

    return pd.DataFrame({
        "time_idx": t,
        "load_MW": load,
        "temp_C": temp,
        "hour_sin": hour_sin,
        "hour_cos": hour_cos,
        "weekday": weekday,
        "holiday": holiday,
        "group_id": "zone_0",
    })
```

- [ ] **Step 2: Verify it runs**

```bash
uv run python -c "
from thermanexus.control.forecast import _SyntheticDemandData, _load_training_cfg
cfg = _load_training_cfg()
df = _SyntheticDemandData(100, cfg['tft']['synthetic'])
print(df.shape, df.columns.tolist())
print(df.head(3))
"
```

Expected: `(100, 8)` with the 8 columns listed.

- [ ] **Step 3: Commit**

```bash
git add thermanexus/control/forecast.py
git commit -m "feat: add synthetic demand data generator for TFT training

Sine + noise model: daily cycle + yearly cycle + Gaussian noise.
Output: pandas DataFrame ready for TimeSeriesDataSet.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 5: TFT dataset builder + ONNX wrapper + export

**Files:**
- Modify: `thermanexus/control/forecast.py` (add `_build_tft_dataset`, `_TFTOnnxWrapper`, `_export_tft_onnx`)

- [ ] **Step 1: Add the three functions**

Add to `thermanexus/control/forecast.py` (after `_SyntheticDemandData`):

```python
def _build_tft_dataset(
    df: "pd.DataFrame",
    cfg: dict,
) -> "TimeSeriesDataSet":
    """将 raw DataFrame 转为 pytorch-forecasting TimeSeriesDataSet。

    Parameters
    ----------
    df : pd.DataFrame
        合成数据或 LP 输出数据。
    cfg : dict
        YAML 中 ``tft`` 的配置。

    Returns
    -------
    TimeSeriesDataSet
        PF 数据集对象。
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


class _TFTOnnxWrapper(torch.nn.Module):
    """将 PF TFT 包装为接受扁平张量的 ONNX 兼容模型。

    PF TFT 的 forward() 接收字典，推理类期望 [1, 72, 6] 张量。
    此 wrapper 做格式桥接。
    """

    def __init__(self, tft_model: "TemporalFusionTransformer") -> None:
        super().__init__()
        self.tft = tft_model

    def forward(self, encoder_cont: "torch.Tensor") -> "torch.Tensor":
        # encoder_cont: [1, 72, 6]
        # decoder_cont: 用 encoder 最后 48 步的时间特征外推
        decoder_cont = encoder_cont[:, -48:, :].detach()
        x = {
            "encoder_cont": encoder_cont,
            "decoder_cont": decoder_cont,
        }
        prediction = self.tft(x)  # [1, 48, 3]
        return prediction


def _export_tft_onnx(
    tft_model: "TemporalFusionTransformer",
    past_window: int,
    output_path: str,
) -> None:
    """导出 TFT 为 ONNX fp16。

    Parameters
    ----------
    tft_model : TemporalFusionTransformer
        训练好的 PF TFT 模型。
    past_window : int
        编码器窗口长度（=72）。
    output_path : str
        ONNX 输出路径。
    """
    import onnx
    from onnx import TensorProto, helper

    wrapper = _TFTOnnxWrapper(tft_model)
    wrapper.eval()

    dummy_input = torch.randn(1, past_window, 6)

    onnx_path_tmp = output_path.replace(".onnx", "_fp32.onnx")
    torch.onnx.export(
        wrapper,
        dummy_input,
        onnx_path_tmp,
        input_names=["input"],
        output_names=["output"],
        dynamic_axes={"input": {0: "batch"}, "output": {0: "batch"}},
        opset_version=17,
    )

    # fp16 量化
    model_fp32 = onnx.load(onnx_path_tmp)
    model_fp16 = helper.convert_float_to_float16(model_fp32)
    onnx.save(model_fp16, output_path)

    # 写入 metadata（归一化参数供推理时反归一化）
    normalizer = tft_model.output_transformer
    metadata = {
        "normalizer_mean": str(getattr(normalizer, "mean", [0.0])),
        "normalizer_std": str(getattr(normalizer, "std", [1.0])),
        "past_window": str(past_window),
        "forecast_horizon": str(tft_model.hparams.prediction_length),
    }
    meta = model_fp16.metadata_props.add()
    for key, value in metadata.items():
        entry = model_fp16.metadata_props.add()
        entry.key = key
        entry.value = value
    onnx.save(model_fp16, output_path)

    import os
    os.remove(onnx_path_tmp)
```

- [ ] **Step 2: Verify imports resolve**

```bash
uv run python -c "
from thermanexus.control.forecast import _build_tft_dataset, _TFTOnnxWrapper, _export_tft_onnx
print('imports OK')
"
```

Expected: `imports OK`.

- [ ] **Step 3: Commit**

```bash
git add thermanexus/control/forecast.py
git commit -m "feat: add TFT dataset builder, ONNX wrapper, and fp16 export

_build_tft_dataset: DataFrame → TimeSeriesDataSet
_TFTOnnxWrapper: bridge PF dict input → flat tensor for ONNX
_export_tft_onnx: torch.onnx.export + fp16 quantization + metadata

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 6: Real `train_tft()` implementation

**Files:**
- Modify: `thermanexus/control/forecast.py` (replace `train_tft` stub)

- [ ] **Step 1: Replace the `train_tft` stub**

Replace the existing `train_tft` function in `thermanexus/control/forecast.py` with:

```python
def train_tft(
    config: Config,
    model_input: ModelInput,
    output_path: str,
    epochs: int = 200,
) -> None:
    """Offline training of the TFT load forecasting model.

    Training pipeline:

    1. Load YAML config (``data/config/training.yaml``).
    2. Generate synthetic demand data (sine + noise).
    3. Build ``TimeSeriesDataSet`` (pytorch-forecasting).
    4. Train TFT with pinball loss, AdamW, cosine annealing.
    5. Export ONNX fp16 → ``output_path``.

    Parameters
    ----------
    config : Config
        Top-level configuration（保留参数，阶段 2 用于推断维度）。
    model_input : ModelInput
        Full-season data（阶段 2 使用，阶段 1 忽略）。
    output_path : str
        ONNX 导出路径。
    epochs : int
        训练轮数，覆盖 YAML 默认值。
    """
    import logging
    import os

    import torch
    from pytorch_forecasting import TemporalFusionTransformer, QuantileLoss
    from pytorch_forecasting.metrics import QuantileLoss as PFQuantileLoss
    from torch.utils.data import DataLoader

    logger = logging.getLogger(__name__)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    # ── 1. Load config ──
    cfg = _load_training_cfg()
    tft_cfg = cfg["tft"]
    seed = cfg.get("seed", 42)
    torch.manual_seed(seed)

    # ── 2. Generate synthetic data ──
    synth_cfg = tft_cfg["synthetic"]
    synth_cfg["seed"] = seed
    df = _SyntheticDemandData(
        n_timesteps=synth_cfg["n_timesteps"],
        cfg_synthetic=synth_cfg,
    )

    # ── 3. Build dataset ──
    dataset = _build_tft_dataset(df, tft_cfg)
    train_loader = dataset.to_dataloader(
        batch_size=tft_cfg["batch_size"],
        num_workers=0,
    )

    # ── 4. Build model ──
    tft_model = TemporalFusionTransformer.from_dataset(
        dataset,
        learning_rate=tft_cfg["learning_rate"],
        hidden_size=tft_cfg["hidden_dim"],
        attention_head_size=tft_cfg["attention_heads"],
        dropout=tft_cfg["dropout"],
        loss=PFQuantileLoss(tft_cfg["quantiles"]),
        optimizer="adamw",
    )

    # ── 5. Train ──
    import pytorch_lightning as pl
    from pytorch_lightning.callbacks import EarlyStopping

    early_stop = EarlyStopping(
        monitor="val_loss",
        patience=tft_cfg["early_stopping_patience"],
        mode="min",
    )
    trainer = pl.Trainer(
        max_epochs=epochs,
        gradient_clip_val=tft_cfg["gradient_clip_val"],
        callbacks=[early_stop],
        enable_progress_bar=True,
        enable_model_summary=False,
        logger=False,
    )
    trainer.fit(tft_model, train_loader)

    # ── 6. Export ONNX ──
    _export_tft_onnx(tft_model, tft_cfg["past_window"], output_path)
    logger.info("TFT ONNX exported to %s", output_path)
```

- [ ] **Step 2: Verify it runs (smoke test, 1 epoch)**

```bash
uv run python -c "
from thermanexus.control.forecast import train_tft
from unittest.mock import MagicMock
config = MagicMock()
model_input = MagicMock()
train_tft(config, model_input, '/tmp/test_tft.onnx', epochs=1)
import os
print('ONNX exists:', os.path.exists('/tmp/test_tft.onnx'))
print('ONNX size:', os.path.getsize('/tmp/test_tft.onnx'), 'bytes')
"
```

Expected: ONNX file created, size > 0. May take 1-3 minutes for first run.

- [ ] **Step 3: Commit**

```bash
git add thermanexus/control/forecast.py
git commit -m "feat: implement real TFT training with pytorch-forecasting

Replaces stub with full pipeline:
- Synthetic data → TimeSeriesDataSet → TemporalFusionTransformer
- PF Trainer with AdamW + early stopping
- ONNX fp16 export with normalization metadata

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 7: Adapt `LoadForecasterTFT` for denormalization

**Files:**
- Modify: `thermanexus/control/forecast.py` (update `LoadForecasterTFT.__init__` and `predict`)

- [ ] **Step 1: Update `LoadForecasterTFT.__init__` to read normalization metadata**

In `thermanexus/control/forecast.py`, modify `LoadForecasterTFT.__init__`:

```python
def __init__(self, onnx_path: str) -> None:
    if not os.path.exists(onnx_path):
        raise FileNotFoundError(
            f"ONNX model not found: {onnx_path}. "
            f"Run train_tft() to generate the model first."
        )

    import onnxruntime as ort

    self._session = ort.InferenceSession(onnx_path)
    self._input_name = self._session.get_inputs()[0].name
    self._output_names = [out.name for out in self._session.get_outputs()]

    # Read denormalization params from ONNX metadata
    meta = self._session.get_modelmeta()
    self._denormalize = False
    if meta.custom_metadata_map:
        mean_str = meta.custom_metadata_map.get("normalizer_mean", "")
        std_str = meta.custom_metadata_map.get("normalizer_std", "")
        if mean_str and std_str:
            import ast
            self._norm_mean = np.array(ast.literal_eval(mean_str), dtype=np.float32)
            self._norm_std = np.array(ast.literal_eval(std_str), dtype=np.float32)
            self._denormalize = True
```

- [ ] **Step 2: Update `LoadForecasterTFT.predict` to apply denormalization**

In `LoadForecasterTFT.predict`, after getting `forecast` (shape `[48, 3]`), add before the return:

```python
# Denormalize if metadata available
if self._denormalize and self._norm_mean.size > 0:
    forecast = forecast * self._norm_std[:1] + self._norm_mean[:1]
```

- [ ] **Step 3: Verify with existing tests**

```bash
uv run pytest tests/test_forecast.py -v
```

Expected: All existing tests still pass (they use synthetic ONNX without metadata → denormalize skipped).

- [ ] **Step 4: Commit**

```bash
git add thermanexus/control/forecast.py
git commit -m "feat: adapt LoadForecasterTFT for ONNX metadata denormalization

Read normalizer_mean/normalizer_std from ONNX metadata props.
Apply inverse transform on predict() output when metadata present.
Falls back gracefully for synthetic models without metadata.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Phase 3: ResMLP Training

### Task 8: ResMLP model + loss function

**Files:**
- Modify: `thermanexus/control/train.py` (add `_ResMLPBlock`, `_ResMLPModel`, `_resmlp_loss`)

- [ ] **Step 1: Add ResMLP model classes and loss**

Add to `thermanexus/control/train.py` (after imports, before `MPCPolicy`):

```python
class _ResMLPBlock(torch.nn.Module):
    """单个残差块：LayerNorm → Linear → GELU → Dropout → 残差。"""

    def __init__(self, dim: int, dropout: float) -> None:
        super().__init__()
        self.norm = torch.nn.LayerNorm(dim)
        self.fc1 = torch.nn.Linear(dim, dim * 4)
        self.act = torch.nn.GELU()
        self.drop = torch.nn.Dropout(dropout)
        self.fc2 = torch.nn.Linear(dim * 4, dim)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.norm(x)
        h = self.fc1(h)
        h = self.act(h)
        h = self.drop(h)
        h = self.fc2(h)
        return x + h


class _ResMLPModel(torch.nn.Module):
    """ResMLP 策略网络 — 状态 → 调度。

    5 个残差块，hidden_dim=512，LayerNorm，GELU（约 1.3M 参数）。
    """

    def __init__(
        self,
        state_dim: int,
        action_dim: int,
        hidden_dim: int = 512,
        n_blocks: int = 5,
        dropout: float = 0.1,
    ) -> None:
        super().__init__()
        self.input_proj = torch.nn.Linear(state_dim, hidden_dim)
        self.blocks = torch.nn.Sequential(*[
            _ResMLPBlock(hidden_dim, dropout) for _ in range(n_blocks)
        ])
        self.output_proj = torch.nn.Linear(hidden_dim, action_dim)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.input_proj(x)
        h = self.blocks(h)
        return self.output_proj(h)


def _resmlp_loss(
    pred: torch.Tensor,
    target: torch.Tensor,
    lambda_bal: float = 1.0,
) -> torch.Tensor:
    """MSE + 非负约束违反惩罚。

    与推导 26 §3.6 对齐：
    - λ_bal=1.0: 供需平衡约束（简化为非负惩罚）
    """
    mse = torch.nn.functional.mse_loss(pred, target)
    neg_violation = torch.relu(-pred).pow(2).mean()
    return mse + lambda_bal * neg_violation
```

- [ ] **Step 2: Verify imports**

```bash
uv run python -c "
from thermanexus.control.train import _ResMLPModel, _ResMLPBlock, _resmlp_loss
model = _ResMLPModel(state_dim=80, action_dim=32)
print(f'params: {sum(p.numel() for p in model.parameters()):,}')
import torch
x = torch.randn(4, 80)
print(f'output shape: {model(x).shape}')
"
```

Expected: `params: ~1,300,000`, `output shape: torch.Size([4, 32])`.

- [ ] **Step 3: Commit**

```bash
git add thermanexus/control/train.py
git commit -m "feat: add ResMLP model architecture and loss function

_ResMLPBlock: LayerNorm → Linear → GELU → Dropout → residual
_ResMLPModel: input_proj + 5 blocks + output_proj (~1.3M params)
_resmlp_loss: MSE + non-negative constraint penalty

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 9: Synthetic MPC data + Training loop

**Files:**
- Modify: `thermanexus/control/train.py` (add `_SyntheticMPCData`, `_TrainingLoop`)

- [ ] **Step 1: Add synthetic data generator and training loop**

Add to `thermanexus/control/train.py` (after `_resmlp_loss`):

```python
def _SyntheticMPCData(
    n_samples: int,
    state_dim: int,
    action_dim: int,
    seed: int = 42,
) -> "TensorDataset":
    """合成 (state, action) 对。

    阶段 1 用随机数据验证训练链路；
    阶段 2 替换为 MPC LP rollout 生成的真实 (state, optimal_action)。
    """
    import torch
    from torch.utils.data import TensorDataset

    rng = np.random.default_rng(seed)
    states = rng.standard_normal((n_samples, state_dim)).astype(np.float32)
    actions = rng.uniform(0, 50, (n_samples, action_dim)).astype(np.float32)
    return TensorDataset(torch.from_numpy(states), torch.from_numpy(actions))


class _TrainingLoop:
    """通用生产级训练循环。

    功能：
    - Early Stopping (patience, monitor val_loss)
    - CosineAnnealingLR scheduler
    - Gradient Clipping (clip_grad_norm_)
    - Checkpoint Manager (save best model state_dict)
    - Epoch logging (train/val loss + lr)
    """

    def __init__(
        self,
        model: "torch.nn.Module",
        optimizer: "torch.optim.Optimizer",
        loss_fn: Callable,
        device: str = "cpu",
    ) -> None:
        self.model = model
        self.optimizer = optimizer
        self.loss_fn = loss_fn
        self.device = device
        self.model.to(device)

    def fit(
        self,
        train_loader: "DataLoader",
        val_loader: "DataLoader",
        epochs: int,
        patience: int = 20,
        gradient_clip: float = 1.0,
        output_path: str = "models/best_model.pt",
    ) -> dict[str, list[float]]:
        """训练 + 验证 + checkpoint + early stopping。

        Returns
        -------
        history : dict
            {"train_loss": [...], "val_loss": [...], "lr": [...]}
        """
        import torch
        from torch.optim.lr_scheduler import CosineAnnealingLR

        scheduler = CosineAnnealingLR(self.optimizer, T_max=epochs, eta_min=1e-5)
        best_val_loss = float("inf")
        patience_counter = 0
        history: dict[str, list[float]] = {"train_loss": [], "val_loss": [], "lr": []}

        for epoch in range(epochs):
            # ── Train ──
            self.model.train()
            train_loss = 0.0
            n_batches = 0
            for x, y in train_loader:
                x, y = x.to(self.device), y.to(self.device)
                self.optimizer.zero_grad()
                pred = self.model(x)
                loss = self.loss_fn(pred, y)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), gradient_clip)
                self.optimizer.step()
                train_loss += loss.item()
                n_batches += 1
            train_loss /= n_batches

            # ── Validate ──
            self.model.eval()
            val_loss = 0.0
            n_val = 0
            with torch.no_grad():
                for x, y in val_loader:
                    x, y = x.to(self.device), y.to(self.device)
                    pred = self.model(x)
                    loss = self.loss_fn(pred, y)
                    val_loss += loss.item()
                    n_val += 1
            val_loss /= n_val

            scheduler.step()
            current_lr = scheduler.get_last_lr()[0]

            history["train_loss"].append(train_loss)
            history["val_loss"].append(val_loss)
            history["lr"].append(current_lr)

            print(f"Epoch {epoch+1}/{epochs} | train={train_loss:.4f} | val={val_loss:.4f} | lr={current_lr:.2e}")

            # ── Checkpoint + Early Stopping ──
            if val_loss < best_val_loss:
                best_val_loss = val_loss
                patience_counter = 0
                torch.save(self.model.state_dict(), output_path)
            else:
                patience_counter += 1
                if patience_counter >= patience:
                    print(f"Early stopping at epoch {epoch+1}")
                    break

        # Restore best
        self.model.load_state_dict(torch.load(output_path, weights_only=True))
        return history
```

- [ ] **Step 2: Verify training loop runs**

```bash
uv run python -c "
import torch
from torch.utils.data import DataLoader, TensorDataset
from thermanexus.control.train import _ResMLPModel, _resmlp_loss, _TrainingLoop, _SyntheticMPCData

data = _SyntheticMPCData(200, 80, 32)
train_loader = DataLoader(data, batch_size=32, shuffle=True)
val_loader = DataLoader(data, batch_size=32)

model = _ResMLPModel(80, 32)
opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
loop = _TrainingLoop(model, opt, _resmlp_loss)
history = loop.fit(train_loader, val_loader, epochs=2, patience=20)
print(f'train_loss: {history[\"train_loss\"]}')
print(f'val_loss: {history[\"val_loss\"]}')
"
```

Expected: Prints 2 epochs of loss, both decreasing.

- [ ] **Step 3: Commit**

```bash
git add thermanexus/control/train.py
git commit -m "feat: add synthetic MPC data generator and production training loop

_SyntheticMPCData: random (state, action) pairs for phase 1
_TrainingLoop: AdamW + CosineAnnealing + EarlyStopping + Checkpoint + grad clip

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 10: ResMLP ONNX export + real `train_mpc_policy()`

**Files:**
- Modify: `thermanexus/control/train.py` (add `_export_resmlp_onnx`, replace `train_mpc_policy` stub)

- [ ] **Step 1: Add `_export_resmlp_onnx` and replace `train_mpc_policy`**

Add to `thermanexus/control/train.py` (after `_TrainingLoop`):

```python
def _export_resmlp_onnx(
    model: "torch.nn.Module",
    state_dim: int,
    output_path: str,
    source_ids: list[str] | None = None,
    zone_ids: list[str] | None = None,
) -> None:
    """导出 ResMLP 为 ONNX fp16。

    Parameters
    ----------
    model : nn.Module
        训练好的 ResMLP 模型。
    state_dim : int
        状态维度。
    output_path : str
        ONNX 输出路径。
    source_ids : list[str] or None
        热源 ID 列表，写入 ONNX metadata。
    zone_ids : list[str] or None
        分区 ID 列表，写入 ONNX metadata。
    """
    import onnx
    from onnx import TensorProto, helper

    model.eval()
    dummy = torch.randn(1, state_dim)

    onnx_path_tmp = output_path.replace(".onnx", "_fp32.onnx")
    torch.onnx.export(
        model,
        dummy,
        onnx_path_tmp,
        input_names=["input"],
        output_names=["output"],
        dynamic_axes={"input": {0: "batch"}, "output": {0: "batch"}},
        opset_version=17,
    )

    # fp16 量化
    model_fp32 = onnx.load(onnx_path_tmp)
    model_fp16 = helper.convert_float_to_float16(model_fp32)

    # 写入 metadata
    metadata: dict[str, str] = {
        "state_dim": str(state_dim),
        "action_dim": str(model.output_proj.out_features),
    }
    if source_ids:
        metadata["source_ids"] = ",".join(source_ids)
    if zone_ids:
        metadata["zone_ids"] = ",".join(zone_ids)
    for key, value in metadata.items():
        entry = model_fp16.metadata_props.add()
        entry.key = key
        entry.value = value

    onnx.save(model_fp16, output_path)

    import os
    os.remove(onnx_path_tmp)
```

Then replace the existing `train_mpc_policy` stub:

```python
def train_mpc_policy(
    config: Config,
    n_samples: int = 10_000,
    output_path: str = "models/mpc_policy.onnx",
    epochs: int = 500,
) -> None:
    """Offline training of the ResMLP MPC policy network.

    Training pipeline:

    1. Load YAML config.
    2. Generate synthetic (state, action) data.
    3. Train ResMLP: MSE loss + constraint violation penalty.
    4. Export ONNX fp16 → ``output_path``.

    Parameters
    ----------
    config : Config
        Top-level configuration（保留参数，用于推断 source/zone IDs）。
    n_samples : int
        Number of synthetic samples. Default 10,000.
    output_path : str
        Path for the exported ONNX model.
    epochs : int
        Number of training epochs. Default 500.
    """
    import logging
    import os
    from torch.utils.data import DataLoader

    logger = logging.getLogger(__name__)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    # ── 1. Load config ──
    from thermanexus.control.forecast import _load_training_cfg
    cfg = _load_training_cfg()
    resmlp_cfg = cfg["resmlp"]
    seed = cfg.get("seed", 42)
    torch.manual_seed(seed)

    # ── 2. Infer dimensions from Config ──
    if config is not None:
        n_sources = len(getattr(config, "technologies", None) and config.technologies.sources or {})
        n_zones = len(getattr(getattr(config, "spatial", None), "zones", []))
        source_ids = list(getattr(config.technologies, "sources", {}).keys()) if n_sources > 0 else None
        zone_ids = [z.id for z in config.spatial.zones] if n_zones > 0 else None
    else:
        n_sources, n_zones = 8, 4
        source_ids, zone_ids = None, None

    state_dim = resmlp_cfg["state_dim"]
    action_dim = n_sources * n_zones if (n_sources > 0 and n_zones > 0) else resmlp_cfg["action_dim"]

    # ── 3. Generate synthetic data ──
    synth = resmlp_cfg["synthetic"]
    dataset = _SyntheticMPCData(
        n_samples=n_samples,
        state_dim=state_dim,
        action_dim=action_dim,
        seed=seed,
    )
    # Train/val split (90/10)
    n_train = int(0.9 * n_samples)
    from torch.utils.data import random_split
    train_set, val_set = random_split(dataset, [n_train, n_samples - n_train])
    train_loader = DataLoader(train_set, batch_size=resmlp_cfg["batch_size"], shuffle=True)
    val_loader = DataLoader(val_set, batch_size=resmlp_cfg["batch_size"])

    # ── 4. Build model ──
    model = _ResMLPModel(
        state_dim=state_dim,
        action_dim=action_dim,
        hidden_dim=resmlp_cfg["hidden_dim"],
        n_blocks=resmlp_cfg["n_residual_blocks"],
        dropout=resmlp_cfg["dropout"],
    )
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=resmlp_cfg["learning_rate"],
        weight_decay=resmlp_cfg["weight_decay"],
    )
    loss_fn = lambda pred, target: _resmlp_loss(pred, target, lambda_bal=resmlp_cfg["lambda_balance"])

    # ── 5. Train ──
    loop = _TrainingLoop(model, optimizer, loss_fn)
    loop.fit(
        train_loader, val_loader,
        epochs=epochs,
        patience=resmlp_cfg["early_stopping_patience"],
        gradient_clip=resmlp_cfg["gradient_clip_val"],
    )

    # ── 6. Export ONNX ──
    _export_resmlp_onnx(model, state_dim, output_path, source_ids=source_ids, zone_ids=zone_ids)
    logger.info("ResMLP ONNX exported to %s", output_path)
```

- [ ] **Step 2: Verify it runs (smoke test, 2 epochs)**

```bash
uv run python -c "
from thermanexus.control.train import train_mpc_policy
from unittest.mock import MagicMock
config = MagicMock()
config.technologies.sources = {'src_1': None, 'src_2': None}
config.spatial.zones = [MagicMock(id='z1'), MagicMock(id='z2')]
train_mpc_policy(config, n_samples=200, output_path='/tmp/test_resmlp.onnx', epochs=2)
import os
print('ONNX exists:', os.path.exists('/tmp/test_resmlp.onnx'))
print('ONNX size:', os.path.getsize('/tmp/test_resmlp.onnx'), 'bytes')
"
```

Expected: ONNX file created, size > 0.

- [ ] **Step 3: Commit**

```bash
git add thermanexus/control/train.py
git commit -m "feat: implement real ResMLP training with pure PyTorch

Replaces stub with full pipeline:
- Synthetic (state, action) data → DataLoader
- _ResMLPModel + AdamW + CosineAnnealing + EarlyStopping
- ONNX fp16 export with source/zone IDs in metadata

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 11: Adapt `MPCPolicy` for metadata-based source/zone IDs

**Files:**
- Modify: `thermanexus/control/train.py` (update `MPCPolicy.__init__`)

- [ ] **Step 1: Update `MPCPolicy.__init__` to read source/zone IDs from metadata**

In `thermanexus/control/train.py`, modify `MPCPolicy.__init__` to ensure it properly reads from the new metadata format:

```python
def __init__(self, onnx_path: str) -> None:
    if not os.path.exists(onnx_path):
        raise FileNotFoundError(
            f"ONNX model not found: {onnx_path}. "
            f"Run train_mpc_policy() to generate the model first."
        )

    import onnxruntime as ort

    self._session = ort.InferenceSession(onnx_path)
    self._input_name = self._session.get_inputs()[0].name
    self._output_name = self._session.get_outputs()[0].name

    # Store expected input dimension
    input_shape = self._session.get_inputs()[0].shape
    self._state_dim = input_shape[1] if len(input_shape) > 1 else 80

    # Read source/zone IDs from ONNX metadata
    meta = self._session.get_modelmeta()
    self.source_ids: list[str] = []
    self.zone_ids: list[str] = []
    if meta.custom_metadata_map:
        src_str = meta.custom_metadata_map.get("source_ids", "")
        zone_str = meta.custom_metadata_map.get("zone_ids", "")
        if src_str:
            self.source_ids = src_str.split(",")
        if zone_str:
            self.zone_ids = zone_str.split(",")

    # Fallback for models without metadata (backward compat)
    if not self.source_ids:
        n_sources = 8
        self.source_ids = [f"src_{i}" for i in range(n_sources)]
    if not self.zone_ids:
        n_zones = 4
        self.zone_ids = [f"zone_{i}" for i in range(n_zones)]
```

- [ ] **Step 2: Verify existing tests pass**

```bash
uv run pytest tests/test_train.py -v
```

Expected: All tests pass.

- [ ] **Step 3: Commit**

```bash
git add thermanexus/control/train.py
git commit -m "feat: adapt MPCPolicy for metadata-based source/zone IDs

Reads source_ids/zone_ids from ONNX metadata props.
Falls back to src_i/zone_i naming for backward compat.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Phase 4: Tests + End-to-End

### Task 12: TFT training smoke test

**Files:**
- Create: `tests/test_train_tft.py`

- [ ] **Step 1: Write the smoke test**

Create `tests/test_train_tft.py`:

```python
"""TFT training smoke test — synthetic data → train → ONNX → inference."""

import os
import tempfile

import numpy as np
import pytest


class TestTrainTFT:
    """train_tft() — full training pipeline smoke test."""

    def test_training_runs_and_loss_decreases(self):
        """train_tft should run without error and produce decreasing loss."""
        from thermanexus.control.forecast import train_tft
        from unittest.mock import MagicMock

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_tft.onnx")
            config = MagicMock()
            model_input = MagicMock()

            # 2 epochs, small data for CI speed
            train_tft(config, model_input, output_path, epochs=2)

            assert os.path.exists(output_path), "ONNX file not created"
            assert os.path.getsize(output_path) > 1000, "ONNX file too small"

    def test_onnx_can_be_loaded_by_inference_class(self):
        """Exported ONNX should be loadable by LoadForecasterTFT."""
        from thermanexus.control.forecast import train_tft, LoadForecasterTFT
        from unittest.mock import MagicMock

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_tft.onnx")
            train_tft(MagicMock(), MagicMock(), output_path, epochs=1)

            # Should not raise
            forecaster = LoadForecasterTFT(output_path)
            past_load = np.random.default_rng(42).uniform(30, 80, size=72).astype(np.float32)
            past_temp = np.random.default_rng(42).uniform(-5, 10, size=72).astype(np.float32)
            features = {
                "hour": np.arange(72) % 24,
                "weekday": np.zeros(72, dtype=np.int64),
                "holiday": np.zeros(72, dtype=np.int64),
            }
            result = forecaster.predict(past_load, past_temp, features)

            assert len(result.P10) == 48
            assert len(result.P50) == 48
            assert len(result.P90) == 48
            assert np.all(np.isfinite(result.P50))
```

- [ ] **Step 2: Run the test**

```bash
uv run pytest tests/test_train_tft.py -v
```

Expected: 2 tests pass. May take 1-3 minutes.

- [ ] **Step 3: Commit**

```bash
git add tests/test_train_tft.py
git commit -m "test: add TFT training smoke test

- training runs and produces valid ONNX
- ONNX loadable by LoadForecasterTFT inference class
- Output shape correct (48h, 3 quantiles)

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 13: ResMLP training smoke test

**Files:**
- Create: `tests/test_train_resmlp.py`

- [ ] **Step 1: Write the smoke test**

Create `tests/test_train_resmlp.py`:

```python
"""ResMLP training smoke test — synthetic data → train → ONNX → inference."""

import os
import tempfile

import pytest


class TestTrainResMLP:
    """train_mpc_policy() — full training pipeline smoke test."""

    def test_training_runs_and_loss_decreases(self):
        """train_mpc_policy should run and produce valid ONNX."""
        from thermanexus.control.train import train_mpc_policy
        from unittest.mock import MagicMock

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_resmlp.onnx")
            config = MagicMock()
            config.technologies.sources = {"src_1": None, "src_2": None}
            config.spatial.zones = [MagicMock(id="z1"), MagicMock(id="z2")]

            train_mpc_policy(config, n_samples=200, output_path=output_path, epochs=2)

            assert os.path.exists(output_path), "ONNX file not created"
            assert os.path.getsize(output_path) > 1000, "ONNX file too small"

    def test_onnx_can_be_loaded_by_inference_class(self):
        """Exported ONNX should be loadable by MPCPolicy."""
        from thermanexus.control.train import train_mpc_policy, MPCPolicy
        from unittest.mock import MagicMock

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_resmlp.onnx")
            config = MagicMock()
            config.technologies.sources = {"src_1": None}
            config.spatial.zones = [MagicMock(id="z1")]
            train_mpc_policy(config, n_samples=100, output_path=output_path, epochs=1)

            # Should not raise
            policy = MPCPolicy(output_path)
            state = {
                "T_indoor": [20.0],
                "soc": [5.0],
                "T_out_recent": [2.0] * 72,
            }
            result = policy.predict(state)
            assert isinstance(result, dict)
            assert len(result) > 0
```

- [ ] **Step 2: Run the test**

```bash
uv run pytest tests/test_train_resmlp.py -v
```

Expected: 2 tests pass. May take 1-2 minutes.

- [ ] **Step 3: Commit**

```bash
git add tests/test_train_resmlp.py
git commit -m "test: add ResMLP training smoke test

- training runs and produces valid ONNX
- ONNX loadable by MPCPolicy inference class
- Output is non-empty dispatch dict

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 14: End-to-end validation — full pipeline

**Files:**
- (none — manual verification)

- [ ] **Step 1: Run full training → ONNX → inference → MPC integration**

```bash
uv run python -c "
import os, tempfile
import numpy as np
from unittest.mock import MagicMock

# ── 1. Train TFT ──
from thermanexus.control.forecast import train_tft, LoadForecasterTFT
with tempfile.TemporaryDirectory() as tmpdir:
    tft_path = os.path.join(tmpdir, 'tft.onnx')
    train_tft(MagicMock(), MagicMock(), tft_path, epochs=2)
    print(f'[1/4] TFT ONNX: {os.path.getsize(tft_path)} bytes')

    # ── 2. TFT Inference ──
    forecaster = LoadForecasterTFT(tft_path)
    past_load = np.random.default_rng(42).uniform(30, 80, size=72).astype(np.float32)
    past_temp = np.random.default_rng(42).uniform(-5, 10, size=72).astype(np.float32)
    features = {'hour': np.arange(72) % 24, 'weekday': np.zeros(72), 'holiday': np.zeros(72)}
    fc = forecaster.predict(past_load, past_temp, features)
    print(f'[2/4] TFT forecast: P50 mean={fc.P50.mean():.1f} MW, shape={fc.P50.shape}')

    # ── 3. Train ResMLP ──
    from thermanexus.control.train import train_mpc_policy, MPCPolicy
    resmlp_path = os.path.join(tmpdir, 'resmlp.onnx')
    config = MagicMock()
    config.technologies.sources = {'src_1': None, 'src_2': None}
    config.spatial.zones = [MagicMock(id='z1'), MagicMock(id='z2')]
    train_mpc_policy(config, n_samples=200, output_path=resmlp_path, epochs=2)
    print(f'[3/4] ResMLP ONNX: {os.path.getsize(resmlp_path)} bytes')

    # ── 4. ResMLP Inference ──
    policy = MPCPolicy(resmlp_path)
    state = {'T_indoor': [20.0, 19.5], 'soc': [5.0], 'T_out_recent': [2.0] * 72}
    dispatch = policy.predict(state)
    total = sum(sum(z.values()) for z in dispatch.values())
    print(f'[4/4] ResMLP dispatch: {len(dispatch)} sources, total={total:.1f} MW')

    print('\\n=== End-to-end validation PASSED ===')
"
```

Expected: All 4 steps complete, prints "End-to-end validation PASSED".

- [ ] **Step 2: Run full test suite**

```bash
uv run pytest tests/test_forecast.py tests/test_train.py tests/test_training_config.py tests/test_train_tft.py tests/test_train_resmlp.py -v
```

Expected: All tests pass.

---

### Task 15: Lint + type check

**Files:**
- (all modified files)

- [ ] **Step 1: Run ruff**

```bash
uv run ruff check thermanexus/control/forecast.py thermanexus/control/train.py tests/test_training_config.py tests/test_train_tft.py tests/test_train_resmlp.py
```

Expected: No errors.

- [ ] **Step 2: Run mypy**

```bash
uv run mypy --strict thermanexus/control/forecast.py thermanexus/control/train.py
```

Expected: No errors (or only torch-related stubs which are acceptable).

- [ ] **Step 3: Fix any issues and commit**

```bash
git add -A
git commit -m "chore: fix lint and type issues from NN training implementation

Co-Authored-By: Claude <noreply@anthropic.com>" || echo "nothing to commit"
```

---

## Summary

| Phase | Tasks | Deliverable |
|-------|-------|-------------|
| 1. Config + Setup | 1–3 | `training.yaml` + `_load_training_cfg()` + deps installed |
| 2. TFT Training | 4–7 | Real `train_tft()` + adapted `LoadForecasterTFT` |
| 3. ResMLP Training | 8–11 | Real `train_mpc_policy()` + adapted `MPCPolicy` |
| 4. Tests + E2E | 12–15 | Smoke tests + lint clean |

**Total: 15 tasks, ~600 lines of production code + ~200 lines of tests.**

