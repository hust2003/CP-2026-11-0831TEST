"""Lightweight quantile TCN training and ONNX inference.

The TCN is intentionally smaller than the repository's TFT model.  It uses a
72-hour measured history plus *known future covariates* (most importantly the
next 48 hours of outdoor temperature) and predicts P10/P50/P90 heat demand.
This makes it a useful deep-learning baseline rather than an artificially
weaker history-only comparator.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from thermanexus.control.forecast import QuantileForecast

if TYPE_CHECKING:
    from contracts import ModelInput

_HISTORY_LEN = 72
_PRED_LEN = 48
_QUANTILES = (0.1, 0.5, 0.9)
_HISTORY_CHANNELS = 7  # load, temp, hour_sin/cos, weekday, holiday, occupancy
_FUTURE_CHANNELS = 6  # temp, hour_sin/cos, weekday, holiday, occupancy


def _import_torch() -> Any:
    try:
        import torch
    except ImportError as exc:
        raise ImportError(
            "TCN training requires PyTorch (included in the main project dependencies)"
        ) from exc
    return torch


try:
    import torch
    from torch import nn
except ImportError:  # pragma: no cover - optional import guard
    torch = None
    nn = None


if nn is not None:

    class CausalConv1d(nn.Conv1d):
        """One-dimensional convolution padded only on the historical side."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs["padding"] = 0
            super().__init__(*args, **kwargs)
            self.left_padding = self.dilation[0] * (self.kernel_size[0] - 1)

        def forward(self, inputs: Any) -> Any:
            padded = torch.nn.functional.pad(inputs, (self.left_padding, 0))
            return super().forward(padded)

    class TemporalBlock(nn.Module):
        """Two causal dilated convolutions with a residual connection."""

        def __init__(
            self,
            in_channels: int,
            out_channels: int,
            *,
            kernel_size: int = 3,
            dilation: int = 1,
            dropout: float = 0.1,
        ) -> None:
            super().__init__()
            self.network = nn.Sequential(
                CausalConv1d(
                    in_channels,
                    out_channels,
                    kernel_size,
                    dilation=dilation,
                ),
                nn.GELU(),
                nn.Dropout(dropout),
                CausalConv1d(
                    out_channels,
                    out_channels,
                    kernel_size,
                    dilation=dilation,
                ),
                nn.GELU(),
                nn.Dropout(dropout),
            )
            self.residual = (
                nn.Identity()
                if in_channels == out_channels
                else nn.Conv1d(in_channels, out_channels, 1)
            )

        def forward(self, inputs: Any) -> Any:
            return self.network(inputs) + self.residual(inputs)


    class TCNQuantileModel(nn.Module):
        """Compact encoder + future-covariate TCN quantile forecaster.

        Parameters
        ----------
        history:
            Tensor ``[batch, 7, 72]`` containing measured load/temperature and
            calendar/occupancy covariates.
        future:
            Tensor ``[batch, 6, 48]`` containing known future temperature and
            calendar/occupancy covariates.
        """

        def __init__(
            self,
            *,
            history_channels: int = _HISTORY_CHANNELS,
            future_channels: int = _FUTURE_CHANNELS,
            channels: int = 64,
            pred_len: int = _PRED_LEN,
            dropout: float = 0.1,
        ) -> None:
            super().__init__()
            blocks: list[nn.Module] = []
            current_channels = history_channels
            # Two kernel-3 convolutions per block give a receptive field of
            # 1 + 4 * sum(dilations) = 125 h, covering the complete 72 h input.
            for dilation in (1, 2, 4, 8, 16):
                blocks.append(
                    TemporalBlock(
                        current_channels,
                        channels,
                        dilation=dilation,
                        dropout=dropout,
                    )
                )
                current_channels = channels
            self.encoder = nn.Sequential(*blocks)
            self.future_projection = nn.Sequential(
                nn.Conv1d(future_channels, channels, kernel_size=1),
                nn.GELU(),
            )
            self.head = nn.Sequential(
                nn.Conv1d(channels * 2, channels, kernel_size=1),
                nn.GELU(),
                nn.Dropout(dropout),
                nn.Conv1d(channels, 3, kernel_size=1),
            )
            self.pred_len = pred_len

        def forward(self, history: Any, future: Any) -> Any:
            encoded = self.encoder(history)
            context = encoded[:, :, -1:].expand(-1, -1, self.pred_len)
            future_encoded = self.future_projection(future)
            fused = torch.cat((context, future_encoded), dim=1)
            raw = self.head(fused).transpose(1, 2)
            median = torch.nn.functional.softplus(raw[..., 0])
            lower_gap = torch.nn.functional.softplus(raw[..., 1])
            upper_gap = torch.nn.functional.softplus(raw[..., 2])
            lower = torch.clamp(median - lower_gap, min=0.0)
            upper = median + upper_gap
            return torch.stack((lower, median, upper), dim=-1)  # [B, 48, 3]

else:

    class TemporalBlock:
        """Placeholder used when the optional PyTorch dependency is absent."""

        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            _import_torch()


    class TCNQuantileModel:
        """Placeholder used when the optional PyTorch dependency is absent."""

        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            _import_torch()


def pinball_loss(
    y_pred: Any,
    y_true: Any,
    quantiles: tuple[float, ...] = _QUANTILES,
) -> Any:
    """Return mean pinball loss across samples, horizons, and quantiles."""
    torch_module = _import_torch()
    if y_pred.ndim != 3 or y_pred.shape[-1] != len(quantiles):
        raise ValueError("y_pred must have shape [batch, horizon, len(quantiles)]")
    if y_true.shape != y_pred.shape[:2]:
        raise ValueError("y_true must have shape [batch, horizon]")
    quantile_tensor = torch_module.as_tensor(
        quantiles, dtype=y_pred.dtype, device=y_pred.device
    ).reshape(1, 1, -1)
    error = y_true.unsqueeze(-1) - y_pred
    return torch_module.maximum(
        quantile_tensor * error, (quantile_tensor - 1.0) * error
    ).mean()


def _validated_feature(
    features: dict[str, np.ndarray],
    name: str,
    length: int,
    default: np.ndarray,
) -> np.ndarray:
    value = np.asarray(features.get(name, default), dtype=float)
    if value.shape != (length,):
        raise ValueError(f"features[{name!r}] must have shape ({length},), got {value.shape}")
    if not np.all(np.isfinite(value)):
        raise ValueError(f"features[{name!r}] must contain only finite values")
    return value


def _validated_optional_vector(
    name: str,
    values: np.ndarray | None,
    length: int,
    default: float,
) -> np.ndarray:
    if values is None:
        return np.full(length, default, dtype=float)
    result = np.asarray(values, dtype=float)
    if result.shape != (length,):
        raise ValueError(f"{name} must have shape ({length},), got {result.shape}")
    if not np.all(np.isfinite(result)):
        raise ValueError(f"{name} must contain only finite values")
    return result


def _build_tcn_inputs(
    past_load: np.ndarray,
    past_temp: np.ndarray,
    features: dict[str, np.ndarray],
    normalization: np.ndarray,
    future_temp: np.ndarray | None = None,
    *,
    past_occupancy: np.ndarray | None = None,
    future_occupancy: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Create ONNX-ready history/future TCN tensors."""
    load = np.asarray(past_load, dtype=float)
    temp = np.asarray(past_temp, dtype=float)
    if load.shape != (_HISTORY_LEN,) or temp.shape != (_HISTORY_LEN,):
        raise ValueError("past_load and past_temp must both have shape (72,)")
    if not np.all(np.isfinite(load)) or not np.all(np.isfinite(temp)):
        raise ValueError("TCN history inputs must contain only finite values")

    normalization = np.asarray(normalization, dtype=float)
    if normalization.shape != (4,) or np.any(normalization[[1, 3]] <= 0.0):
        raise ValueError("normalization must contain [load_mean, load_std, temp_mean, temp_std]")
    load_mean, load_std, temp_mean, temp_std = normalization

    hour = _validated_feature(features, "hour", _HISTORY_LEN, np.arange(_HISTORY_LEN) % 24)
    weekday = _validated_feature(features, "weekday", _HISTORY_LEN, np.zeros(_HISTORY_LEN))
    holiday = _validated_feature(features, "holiday", _HISTORY_LEN, np.zeros(_HISTORY_LEN))
    past_occ = _validated_optional_vector("past_occupancy", past_occupancy, _HISTORY_LEN, 0.0)

    future_temp_arr = _validated_optional_vector(
        "future_temp", future_temp, _PRED_LEN, float(temp[-1])
    )
    default_future_hour = (float(hour[-1]) + np.arange(1, _PRED_LEN + 1)) % 24
    future_hour = _validated_feature(features, "future_hour", _PRED_LEN, default_future_hour)

    # Derive weekday from the last observed weekday and the hour wrap unless a
    # caller provides an explicit NWP/calendar horizon vector.
    hour_offsets = np.arange(1, _PRED_LEN + 1)
    day_increments = np.floor_divide((int(hour[-1]) % 24) + hour_offsets, 24)
    default_future_weekday = (float(weekday[-1]) + day_increments) % 7
    future_weekday = _validated_feature(
        features, "future_weekday", _PRED_LEN, default_future_weekday
    )
    future_holiday = _validated_feature(
        features,
        "future_holiday",
        _PRED_LEN,
        (future_weekday >= 5).astype(float),
    )
    future_occ = _validated_optional_vector(
        "future_occupancy", future_occupancy, _PRED_LEN, 0.0
    )

    history = np.stack(
        (
            (load - load_mean) / load_std,
            (temp - temp_mean) / temp_std,
            np.sin(2.0 * np.pi * hour / 24.0),
            np.cos(2.0 * np.pi * hour / 24.0),
            weekday / 6.0,
            holiday,
            past_occ,
        )
    )[None, :, :].astype(np.float32)
    future = np.stack(
        (
            (future_temp_arr - temp_mean) / temp_std,
            np.sin(2.0 * np.pi * future_hour / 24.0),
            np.cos(2.0 * np.pi * future_hour / 24.0),
            future_weekday / 6.0,
            future_holiday,
            future_occ,
        )
    )[None, :, :].astype(np.float32)
    return history, future


class LoadForecasterTCN:
    """Run an exported two-input TCN using ONNX Runtime without PyTorch."""

    def __init__(self, onnx_path: str) -> None:
        model_path = Path(onnx_path)
        if not model_path.is_file():
            raise FileNotFoundError(f"ONNX model not found: {onnx_path}")
        normalization_path = model_path.with_suffix(".normalization.npz")
        if normalization_path.is_file():
            with np.load(normalization_path) as values:
                self._normalization = np.asarray(values["values"], dtype=float)
        else:
            self._normalization = np.asarray([0.0, 1.0, 0.0, 1.0], dtype=float)
        if self._normalization.shape != (4,) or np.any(self._normalization[[1, 3]] <= 0.0):
            raise ValueError("Invalid TCN normalization metadata")

        import onnxruntime as ort

        self._session = ort.InferenceSession(str(model_path))
        input_names = [item.name for item in self._session.get_inputs()]
        if len(input_names) != 2:
            raise ValueError(
                "This TCN model must expose two ONNX inputs: history and future. "
                "Retrain it with train_tcn_forecaster()."
            )
        self._history_input_name = input_names[0]
        self._future_input_name = input_names[1]
        self._output_name = self._session.get_outputs()[0].name

    def predict(
        self,
        past_load: np.ndarray,
        past_temp: np.ndarray,
        features: dict[str, np.ndarray],
        future_temp: np.ndarray | None = None,
        *,
        past_occupancy: np.ndarray | None = None,
        future_occupancy: np.ndarray | None = None,
    ) -> QuantileForecast:
        history, future = _build_tcn_inputs(
            past_load,
            past_temp,
            features,
            self._normalization,
            future_temp,
            past_occupancy=past_occupancy,
            future_occupancy=future_occupancy,
        )
        output = np.asarray(
            self._session.run(
                [self._output_name],
                {
                    self._history_input_name: history,
                    self._future_input_name: future,
                },
            )[0][0],
            dtype=float,
        )
        if output.shape != (_PRED_LEN, 3) or not np.all(np.isfinite(output)):
            raise ValueError(f"TCN output must be finite with shape (48, 3), got {output.shape}")
        # Enforce a valid non-negative quantile forecast even if a small model
        # exhibits quantile crossing.
        output = np.clip(np.sort(output, axis=-1), 0.0, None)
        return QuantileForecast(P10=output[:, 0], P50=output[:, 1], P90=output[:, 2])


def _sample_split(
    n_timesteps: int,
    history_len: int,
    pred_len: int,
    train_ratio: float,
    validation_ratio: float,
) -> tuple[list[int], list[int], list[int], int]:
    """Return target-start indices with non-overlapping target periods.

    Windows that straddle a split boundary are deliberately dropped.  Validation
    history is still allowed to use observations from before its target period,
    which mirrors real forecasting deployment without leaking future targets.
    """
    train_cut = int(n_timesteps * train_ratio)
    val_cut = int(n_timesteps * (train_ratio + validation_ratio))
    train_starts: list[int] = []
    val_starts: list[int] = []
    test_starts: list[int] = []
    for target_start in range(history_len, n_timesteps - pred_len + 1):
        target_end = target_start + pred_len
        if target_end <= train_cut:
            train_starts.append(target_start)
        elif target_start >= train_cut and target_end <= val_cut:
            val_starts.append(target_start)
        elif target_start >= val_cut:
            test_starts.append(target_start)
    return train_starts, val_starts, test_starts, train_cut


def _make_training_arrays(
    load: np.ndarray,
    temp: np.ndarray,
    starts: list[int],
    normalization: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    history_data = np.empty((len(starts), _HISTORY_CHANNELS, _HISTORY_LEN), dtype=np.float32)
    future_data = np.empty((len(starts), _FUTURE_CHANNELS, _PRED_LEN), dtype=np.float32)
    targets = np.empty((len(starts), _PRED_LEN), dtype=np.float32)
    for row, target_start in enumerate(starts):
        history_start = target_start - _HISTORY_LEN
        history_hours = np.arange(history_start, target_start)
        future_hours_abs = np.arange(target_start, target_start + _PRED_LEN)
        history, future = _build_tcn_inputs(
            load[history_start:target_start],
            temp[history_start:target_start],
            {
                "hour": history_hours % 24,
                "weekday": (history_hours // 24) % 7,
                "holiday": ((history_hours // 24) % 7 >= 5).astype(float),
                "future_hour": future_hours_abs % 24,
                "future_weekday": (future_hours_abs // 24) % 7,
                "future_holiday": ((future_hours_abs // 24) % 7 >= 5).astype(float),
            },
            normalization,
            future_temp=temp[target_start : target_start + _PRED_LEN],
        )
        history_data[row] = history[0]
        future_data[row] = future[0]
        targets[row] = load[target_start : target_start + _PRED_LEN]
    return history_data, future_data, targets


def train_tcn_forecaster(
    model_input: ModelInput,
    output_path: str,
    *,
    history_len: int = _HISTORY_LEN,
    pred_len: int = _PRED_LEN,
    epochs: int = 100,
    batch_size: int = 64,
    learning_rate: float = 1e-3,
    weight_decay: float = 1e-4,
    scheduler: str = "plateau",
    scheduler_patience: int = 4,
    scheduler_factor: float = 0.5,
    min_learning_rate: float = 1e-6,
    train_ratio: float = 0.70,
    validation_ratio: float = 0.15,
    patience: int = 12,
    channels: int = 64,
    dropout: float = 0.1,
    random_state: int = 42,
    device: str = "auto",
    gpu_id: int = 0,
    num_workers: int = 0,
    mixed_precision: bool = True,
    progress_callback: Callable[[dict[str, float]], None] | None = None,
) -> dict[str, Any]:
    """Train the TCN with chronological train/validation/test splits.

    Normalization statistics are computed from the *training period only*.
    Validation drives early stopping; the returned accuracy metrics come from a
    held-out test period that is never used for fitting or calibration.
    """
    if history_len != _HISTORY_LEN or pred_len != _PRED_LEN:
        raise ValueError("This implementation requires history_len=72 and pred_len=48")
    if epochs < 1 or batch_size < 1 or learning_rate <= 0.0 or patience < 1:
        raise ValueError("epochs, batch_size, learning_rate, and patience must be positive")
    if weight_decay < 0.0 or scheduler not in {"none", "plateau", "cosine"}:
        raise ValueError(
            "weight_decay must be non-negative and scheduler must be none/plateau/cosine"
        )
    if scheduler_patience < 1 or not 0.0 < scheduler_factor < 1.0:
        raise ValueError("scheduler_patience must be positive and scheduler_factor in (0, 1)")
    if num_workers < 0 or gpu_id < 0:
        raise ValueError("num_workers and gpu_id must be non-negative")
    if not 0.0 < train_ratio < 1.0 or not 0.0 < validation_ratio < 1.0:
        raise ValueError("train_ratio and validation_ratio must lie between 0 and 1")
    if train_ratio + validation_ratio >= 1.0:
        raise ValueError("train_ratio + validation_ratio must be < 1")

    torch_module = _import_torch()
    if device == "auto":
        resolved_device = f"cuda:{gpu_id}" if torch_module.cuda.is_available() else "cpu"
    elif device == "cuda":
        if not torch_module.cuda.is_available():
            raise RuntimeError("CUDA was requested for TCN training but is not available")
        resolved_device = f"cuda:{gpu_id}"
    elif device == "cpu" or device.startswith("cuda:"):
        resolved_device = device
    else:
        raise ValueError("device must be 'auto', 'cpu', 'cuda', or 'cuda:<index>'")
    device_obj = torch_module.device(resolved_device)
    if device_obj.type == "cuda":
        torch_module.cuda.set_device(device_obj)
    random.seed(random_state)
    np.random.seed(random_state)
    torch_module.manual_seed(random_state)
    if torch_module.cuda.is_available():
        torch_module.cuda.manual_seed_all(random_state)

    load = np.asarray(model_input.demand, dtype=float).sum(axis=1)
    temp = np.asarray(model_input.T_ambient, dtype=float)
    if load.ndim != 1 or temp.shape != load.shape:
        raise ValueError("ModelInput demand and ambient temperature lengths must match")
    if not np.all(np.isfinite(load)) or not np.all(np.isfinite(temp)):
        raise ValueError("ModelInput demand and ambient temperature must be finite")

    train_starts, val_starts, test_starts, train_cut = _sample_split(
        load.size, history_len, pred_len, train_ratio, validation_ratio
    )
    if not train_starts or not val_starts or not test_starts:
        raise ValueError(
            "Not enough timesteps for non-overlapping TCN train/validation/test splits; "
            "provide a longer series or adjust split ratios"
        )

    # Crucially, statistics do not see validation/test observations.
    load_train = load[:train_cut]
    temp_train = temp[:train_cut]
    load_mean = float(np.mean(load_train))
    load_std = max(float(np.std(load_train)), 1e-6)
    temp_mean = float(np.mean(temp_train))
    temp_std = max(float(np.std(temp_train)), 1e-6)
    normalization = np.asarray([load_mean, load_std, temp_mean, temp_std], dtype=float)

    xh_train, xf_train, y_train = _make_training_arrays(load, temp, train_starts, normalization)
    xh_val, xf_val, y_val = _make_training_arrays(load, temp, val_starts, normalization)
    xh_test, xf_test, y_test = _make_training_arrays(load, temp, test_starts, normalization)

    dataset = torch_module.utils.data.TensorDataset(
        torch_module.from_numpy(xh_train),
        torch_module.from_numpy(xf_train),
        torch_module.from_numpy(y_train),
    )
    generator = torch_module.Generator().manual_seed(random_state)
    loader = torch_module.utils.data.DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=True,
        generator=generator,
        num_workers=num_workers,
        pin_memory=device_obj.type == "cuda",
        persistent_workers=num_workers > 0,
    )

    model = TCNQuantileModel(channels=channels, dropout=dropout).to(device_obj)
    optimizer = torch_module.optim.AdamW(
        model.parameters(), lr=learning_rate, weight_decay=weight_decay
    )
    lr_scheduler: Any | None
    if scheduler == "plateau":
        lr_scheduler = torch_module.optim.lr_scheduler.ReduceLROnPlateau(
            optimizer,
            mode="min",
            factor=scheduler_factor,
            patience=scheduler_patience,
            min_lr=min_learning_rate,
        )
    elif scheduler == "cosine":
        lr_scheduler = torch_module.optim.lr_scheduler.CosineAnnealingLR(
            optimizer, T_max=epochs, eta_min=min_learning_rate
        )
    else:
        lr_scheduler = None
    best_val = float("inf")
    best_state: dict[str, Any] | None = None
    no_improvement = 0
    best_epoch = 0

    val_history = torch_module.from_numpy(xh_val).to(device_obj)
    val_future = torch_module.from_numpy(xf_val).to(device_obj)
    val_target = torch_module.from_numpy(y_val).to(device_obj)
    amp_enabled = mixed_precision and device_obj.type == "cuda"
    amp_dtype = (
        torch_module.bfloat16
        if amp_enabled and torch_module.cuda.is_bf16_supported()
        else torch_module.float16
    )
    scaler = torch_module.amp.GradScaler(
        "cuda", enabled=amp_enabled and amp_dtype == torch_module.float16
    )
    epochs_trained = 0
    history: list[dict[str, float]] = []
    training_started = time.perf_counter()

    for _epoch in range(epochs):
        epoch_started = time.perf_counter()
        epochs_trained = _epoch + 1
        model.train()
        train_loss_sum = 0.0
        train_observations = 0
        for batch_history, batch_future, batch_target in loader:
            batch_history = batch_history.to(device_obj, non_blocking=True)
            batch_future = batch_future.to(device_obj, non_blocking=True)
            batch_target = batch_target.to(device_obj, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            with torch_module.autocast(
                device_type=device_obj.type,
                dtype=amp_dtype,
                enabled=amp_enabled,
            ):
                loss = pinball_loss(model(batch_history, batch_future), batch_target)
            train_loss_sum += float(loss.detach().item()) * int(batch_target.shape[0])
            train_observations += int(batch_target.shape[0])
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch_module.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            scaler.step(optimizer)
            scaler.update()

        model.eval()
        with torch_module.no_grad(), torch_module.autocast(
            device_type=device_obj.type,
            dtype=amp_dtype,
            enabled=amp_enabled,
        ):
            current_val = float(
                pinball_loss(model(val_history, val_future), val_target).item()
            )
        if current_val < best_val - 1e-7:
            best_val = current_val
            best_state = {
                key: value.detach().cpu().clone() for key, value in model.state_dict().items()
            }
            best_epoch = epochs_trained
            no_improvement = 0
        else:
            no_improvement += 1
        if lr_scheduler is not None:
            if scheduler == "plateau":
                lr_scheduler.step(current_val)
            else:
                lr_scheduler.step()
        elapsed = time.perf_counter() - training_started
        average_epoch = elapsed / epochs_trained
        record = {
            "epoch": float(epochs_trained),
            "train_loss": train_loss_sum / max(train_observations, 1),
            "validation_loss": current_val,
            "epoch_seconds": time.perf_counter() - epoch_started,
            "elapsed_seconds": elapsed,
            "eta_seconds": average_epoch * max(epochs - epochs_trained, 0),
            "learning_rate": float(optimizer.param_groups[0]["lr"]),
        }
        history.append(record)
        if progress_callback is not None:
            progress_callback(record)
        if no_improvement >= patience:
            break

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()

    def predict_arrays(history_array: np.ndarray, future_array: np.ndarray) -> np.ndarray:
        outputs: list[np.ndarray] = []
        model.eval()
        with torch_module.no_grad():
            for start in range(0, history_array.shape[0], batch_size):
                end = start + batch_size
                batch_history = torch_module.from_numpy(history_array[start:end]).to(device_obj)
                batch_future = torch_module.from_numpy(future_array[start:end]).to(device_obj)
                with torch_module.autocast(
                    device_type=device_obj.type,
                    dtype=amp_dtype,
                    enabled=amp_enabled,
                ):
                    output = model(batch_history, batch_future)
                outputs.append(output.float().cpu().numpy())
        return np.sort(np.concatenate(outputs, axis=0), axis=-1)

    train_quantiles = predict_arrays(xh_train, xf_train)
    validation_quantiles = predict_arrays(xh_val, xf_val)
    test_quantiles = predict_arrays(xh_test, xf_test)

    def split_metrics(
        prefix: str, quantiles: np.ndarray, targets: np.ndarray
    ) -> dict[str, float]:
        median = quantiles[:, :, 1]
        error = median - targets
        denominator = np.abs(targets) + np.abs(median)
        smape_terms = np.divide(
            2.0 * np.abs(error),
            denominator,
            out=np.zeros_like(error),
            where=denominator > 0.0,
        )
        q = np.asarray(_QUANTILES, dtype=float).reshape(1, 1, 3)
        quantile_error = targets[:, :, None] - quantiles
        pinball = np.maximum(q * quantile_error, (q - 1.0) * quantile_error).mean()
        coverage = np.mean(
            (targets >= quantiles[:, :, 0]) & (targets <= quantiles[:, :, 2])
        )
        return {
            f"{prefix}_mae": float(np.mean(np.abs(error))),
            f"{prefix}_rmse": float(np.sqrt(np.mean(np.square(error)))),
            f"{prefix}_smape": float(np.mean(smape_terms)),
            f"{prefix}_interval_coverage": float(coverage),
            f"{prefix}_mean_pinball_loss": float(pinball),
        }

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    parameter_count = sum(parameter.numel() for parameter in model.parameters())
    model = model.to("cpu")
    dummy_history = torch_module.zeros(
        (1, _HISTORY_CHANNELS, history_len), dtype=torch_module.float32
    )
    dummy_future = torch_module.zeros(
        (1, _FUTURE_CHANNELS, pred_len), dtype=torch_module.float32
    )
    torch_module.onnx.export(
        model,
        (dummy_history, dummy_future),
        str(destination),
        input_names=["history", "future"],
        output_names=["output"],
        dynamic_axes={
            "history": {0: "batch"},
            "future": {0: "batch"},
            "output": {0: "batch"},
        },
        opset_version=18,
    )
    np.savez(
        destination.with_suffix(".normalization.npz"),
        values=normalization,
        history_len=history_len,
        pred_len=pred_len,
        input_version=2,
    )
    metrics: dict[str, Any] = {
        "validation_pinball_loss": best_val,
        "train_samples": float(len(train_starts)),
        "validation_samples": float(len(val_starts)),
        "test_samples": float(len(test_starts)),
        "epochs_trained": float(epochs_trained),
        "best_epoch": float(best_epoch),
        "parameter_count": float(parameter_count),
        "weight_decay": float(weight_decay),
        "scheduler": scheduler,
        "scheduler_patience": float(scheduler_patience),
        "scheduler_factor": float(scheduler_factor),
        "min_learning_rate": float(min_learning_rate),
        "used_cuda": float(device_obj.type == "cuda"),
        "gpu_id": float(gpu_id if device_obj.type == "cuda" else -1),
        "history": history,
    }
    metrics.update(split_metrics("train", train_quantiles, y_train))
    metrics.update(split_metrics("validation", validation_quantiles, y_val))
    metrics.update(split_metrics("test", test_quantiles, y_test))
    return metrics
