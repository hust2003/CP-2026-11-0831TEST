"""TFT 负荷预测 — 72h 历史 → 48h 分位数预测。

架构：Temporal Fusion Transformer（4 注意力头，4 层，hidden_dim=256，
LSTM 编码器 hidden=256，约 5M 参数）。

引用：algorithm/25 — TFT 架构设计。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd
    from pytorch_forecasting import TemporalFusionTransformer, TimeSeriesDataSet
    from pytorch_forecasting.data.encoders import TorchNormalizer

    from contracts import Config, ModelInput

import json
import os
from dataclasses import dataclass

import numpy as np
import torch


@dataclass
class QuantileForecast:
    """Quantile demand forecast for the next 48 hours.

    Attributes
    ----------
    P10 : np.ndarray, shape (48,)
        Lower-bound forecast (10th percentile).
    P50 : np.ndarray, shape (48,)
        Median forecast. Used for dispatch planning.
    P90 : np.ndarray, shape (48,)
        Upper-bound forecast (90th percentile).
    """

    P10: np.ndarray
    P50: np.ndarray
    P90: np.ndarray


def _make_dummy_forecast_onnx(output_path: str, seq_len: int = 72, pred_len: int = 48) -> None:
    """Generate a synthetic TFT ONNX model for inference-path testing.

    Creates a minimal ONNX graph that:
    - Takes encoder_cont [1, 72, 7] + decoder_cont [1, 48, 7]
      (7 features: load_MW, temp_C, hour_sin, hour_cos, weekday, holiday, encoder_length)
    - Outputs [1, 48, 3] (P10, P50, P90 quantile forecasts)
    - All outputs are constant 50 MW (sufficient for testing the inference path)
    """
    import onnx
    from onnx import TensorProto, helper

    encoder_info = helper.make_tensor_value_info(
        "encoder_cont", TensorProto.FLOAT, [1, seq_len, 7]
    )
    decoder_info = helper.make_tensor_value_info(
        "decoder_cont", TensorProto.FLOAT, [1, pred_len, 7]
    )

    # Output: constant 50 MW forecast for deterministic testing
    const_output = helper.make_tensor(
        name="const_out",
        data_type=TensorProto.FLOAT,
        dims=[1, pred_len, 3],
        vals=[50.0] * (pred_len * 3),
    )

    const_node = helper.make_node(
        "Constant",
        inputs=[],
        outputs=["output"],
        value=const_output,
    )

    graph = helper.make_graph(
        nodes=[const_node],
        name="synthetic_tft",
        inputs=[encoder_info, decoder_info],
        outputs=[
            helper.make_tensor_value_info(
                "output", TensorProto.FLOAT, [1, pred_len, 3]
            )
        ],
        initializer=[],
    )

    opset_id = helper.make_opsetid("", 21)
    model = helper.make_model(
        graph, producer_name="thermanexus-synthetic", opset_imports=[opset_id]
    )
    onnx.save(model, output_path)


class LoadForecasterTFT:
    """Temporal Fusion Transformer load forecaster.

    Loads a pre-trained ONNX model at construction time and provides
    quantile-aware 48h demand forecasts for MPC NN mode.

    Input:  past 72h measured load [MW] + outdoor temperature [deg C]
           + time features (hour, weekday, holiday)
    Output: next 48h hourly quantile forecast (P10, P50, P90)

    Parameters
    ----------
    onnx_path : str
        Path to ``load_forecast.onnx`` (fp16, ~12.5 MB).
    session : onnxruntime.InferenceSession or None
        Pre-built ONNX session to reuse.  When provided, the session is reused
        instead of constructing a new one from ``onnx_path`` (avoids the
        5–50 ms cold-start cost per control step).  Metadata (input/output
        names, normalizer params, ``x_reals``) is still read from the given
        session.  ``onnx_path`` is still required because it is used for the
        file-existence check when ``session`` is ``None``.
    """

    def __init__(self, onnx_path: str, session: Any = None) -> None:
        if session is not None:
            self._session = session
        else:
            if not os.path.exists(onnx_path):
                raise FileNotFoundError(
                    f"ONNX model not found: {onnx_path}. "
                    "Run train_tft() to generate the model first."
                )

            import onnxruntime as ort

            self._session = ort.InferenceSession(onnx_path)
        inputs = self._session.get_inputs()
        self._input_names = {inp.name: inp.name for inp in inputs}
        self._output_names = [out.name for out in self._session.get_outputs()]

        # Read denormalization params from ONNX metadata
        meta = self._session.get_modelmeta()
        self._denormalize = False
        # PF reals 顺序（含自动添加的 encoder_length）——推理时按此顺序组装特征
        self._x_reals: list[str] = []
        self._max_encoder_length: int = 72  # 默认值，被 metadata 覆盖
        self._forecast_horizon: int = 48  # 默认值，被 metadata 覆盖
        if meta.custom_metadata_map:
            mean_str = meta.custom_metadata_map.get("normalizer_mean", "")
            std_str = meta.custom_metadata_map.get("normalizer_std", "")
            if mean_str and std_str:
                import ast

                self._norm_mean = np.array(ast.literal_eval(mean_str), dtype=np.float32)
                self._norm_std = np.array(ast.literal_eval(std_str), dtype=np.float32)
                self._denormalize = True
            x_reals_str = meta.custom_metadata_map.get("x_reals", "")
            if x_reals_str:
                self._x_reals = x_reals_str.split(",")
            max_enc_str = meta.custom_metadata_map.get("max_encoder_length", "")
            if max_enc_str:
                self._max_encoder_length = int(max_enc_str)
            horizon_str = meta.custom_metadata_map.get("forecast_horizon", "")
            if horizon_str:
                self._forecast_horizon = int(horizon_str)

    def _stack_features(self, feats: dict[str, np.ndarray], length: int) -> np.ndarray:
        """按模型 x_reals 顺序将特征名→数组映射堆叠为 [1, length, n_features]。

        若模型 metadata 中存有 x_reals，则严格按该顺序输出（与导出时一致）；
        否则回退到 feats 的插入顺序（兼容旧模型）。
        """
        names = self._x_reals if self._x_reals else list(feats.keys())
        stacked = np.stack([feats[n] for n in names], axis=-1)  # [length, n]
        return np.expand_dims(stacked, axis=0)  # [1, length, n]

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
        """Generate 48h quantile demand forecast.

        Parameters
        ----------
        past_load : np.ndarray, shape (72,)
            Hourly heat load for the past 72 hours [MW].
        past_temp : np.ndarray, shape (72,)
            Hourly outdoor temperature for the past 72 hours [deg C].
        features : dict
            Time features: ``hour`` (shape 72,), ``weekday`` (shape 72,),
            ``holiday`` (shape 72,). Values are int-coded.
        future_temp : np.ndarray or None
            Future horizon-hour outdoor temperature forecast [deg C],
            shape (forecast_horizon,)（必须与 forecast_horizon 等长，否则
            np.stack 报晦涩形状错误）.  ``None`` fills zeros (legacy
            behavior — decoder treats unknown values as zero).
        past_occupancy : np.ndarray or None
            Past 72h area-weighted aggregate occupancy [0, 1].  When
            ``None`` the encoder occupancy input is zero-filled
            (reverts to pre-2026-08-19 behaviour).
        future_occupancy : np.ndarray or None
            Future 48h aggregate occupancy [0, 1].  ``None`` fills zeros.

        Returns
        -------
        QuantileForecast
            P10, P50, P90 arrays each of length 48.
        """
        seq_len = len(past_load)
        assert (
            seq_len == self._max_encoder_length
        ), f"Expected {self._max_encoder_length}h of past data, got {seq_len}h"

        hour = features.get("hour", np.arange(seq_len) % 24)
        weekday = features.get("weekday", np.zeros(seq_len))
        holiday = features.get("holiday", np.zeros(seq_len))

        # Sin/cos encoding for hour-of-day
        hour_sin = np.sin(2 * np.pi * hour / 24.0).astype(np.float32)
        hour_cos = np.cos(2 * np.pi * hour / 24.0).astype(np.float32)

        # encoder_length: PF 自动添加的静态特征，按 PF 归一化公式计算
        enc_len_value = float(
            (seq_len - 0.5 * self._max_encoder_length) / self._max_encoder_length * 2.0
        )

        # 按特征名组装 encoder（未知量 load/temp 在 encoder 中为实测值）
        encoder_feats = {
            # TimeSeriesDataSet uses the target normalizer for the encoder-side
            # target as well.  The exported TFT therefore expects normalized
            # historical load, while its other reals stay in their configured
            # feature space.  Feeding raw MW here caused the large systematic
            # deployment bias seen in slurm_198883.
            "load_MW": (
                (past_load.astype(np.float32) - self._norm_mean[0]) / self._norm_std[0]
                if self._denormalize and self._norm_std[0] > 0
                else past_load.astype(np.float32)
            ),
            "temp_C": past_temp.astype(np.float32),
            "hour_sin": hour_sin,
            "hour_cos": hour_cos,
            "weekday": weekday.astype(np.float32),
            "holiday": holiday.astype(np.float32),
            "encoder_length": np.full(seq_len, enc_len_value, dtype=np.float32),
            "occupancy": (
                past_occupancy.astype(np.float32)
                if past_occupancy is not None
                else np.zeros(seq_len, dtype=np.float32)
            ),
        }
        encoder_cont = self._stack_features(encoder_feats, seq_len)

        # Decoder: 未来 forecast_horizon 时间特征；load 为未知量填零，temp 填未来气温预报
        # （2026-08-12 起，spec §6.2——训练侧 temp_C 已为 known reals）；future_temp=None 时
        # 填零（旧行为向后兼容）。occupancy 是确定性函数（建筑组合 + 小时），
        # decoder 训练即见未来 occupancy 真值。
        forecast_horizon = self._forecast_horizon
        last_hour = float(hour[-1])
        default_future_hours = (np.arange(1, forecast_horizon + 1) + last_hour) % 24
        future_hours = np.asarray(
            features.get("future_hour", default_future_hours), dtype=np.float32
        )
        if future_hours.shape != (forecast_horizon,):
            raise ValueError(
                f"features['future_hour'] must have shape ({forecast_horizon},), "
                f"got {future_hours.shape}"
            )
        future_hour_sin = np.sin(2 * np.pi * future_hours / 24.0).astype(np.float32)
        future_hour_cos = np.cos(2 * np.pi * future_hours / 24.0).astype(np.float32)

        # Calendar rollover is derived from the last observed weekday, not from
        # encoder length.  Explicit future vectors can be supplied by benchmark
        # and deployment callers for holidays or non-standard calendars.
        hour_offsets = np.arange(1, forecast_horizon + 1)
        day_increments = np.floor_divide((int(last_hour) % 24) + hour_offsets, 24)
        default_future_weekday = (float(weekday[-1]) + day_increments) % 7
        future_weekday = np.asarray(
            features.get("future_weekday", default_future_weekday), dtype=np.float32
        )
        if future_weekday.shape != (forecast_horizon,):
            raise ValueError(
                f"features['future_weekday'] must have shape ({forecast_horizon},), "
                f"got {future_weekday.shape}"
            )
        future_holiday = np.asarray(
            features.get("future_holiday", (future_weekday >= 5).astype(np.float32)),
            dtype=np.float32,
        )
        if future_holiday.shape != (forecast_horizon,):
            raise ValueError(
                f"features['future_holiday'] must have shape ({forecast_horizon},), "
                f"got {future_holiday.shape}"
            )

        if future_temp is not None:
            future_temp = np.asarray(future_temp, dtype=np.float32)
            if future_temp.shape != (forecast_horizon,):
                raise ValueError(
                    f"future_temp must have shape ({forecast_horizon},), got {future_temp.shape}"
                )
        if past_occupancy is not None and np.asarray(past_occupancy).shape != (seq_len,):
            raise ValueError(f"past_occupancy must have shape ({seq_len},)")
        if (
            future_occupancy is not None
            and np.asarray(future_occupancy).shape != (forecast_horizon,)
        ):
            raise ValueError(f"future_occupancy must have shape ({forecast_horizon},)")

        decoder_feats = {
            "load_MW": np.zeros(forecast_horizon, dtype=np.float32),
            "temp_C": (
                future_temp.astype(np.float32)
                if future_temp is not None
                else np.zeros(forecast_horizon, dtype=np.float32)
            ),
            "hour_sin": future_hour_sin,
            "hour_cos": future_hour_cos,
            "weekday": future_weekday.astype(np.float32),
            "holiday": future_holiday,
            "encoder_length": np.full(forecast_horizon, enc_len_value, dtype=np.float32),
            "occupancy": (
                future_occupancy.astype(np.float32)
                if future_occupancy is not None
                else np.zeros(forecast_horizon, dtype=np.float32)
            ),
        }
        decoder_cont = self._stack_features(decoder_feats, forecast_horizon)

        # Run inference — pass both inputs
        feed = {}
        if "encoder_cont" in self._input_names:
            feed["encoder_cont"] = encoder_cont
        if "decoder_cont" in self._input_names:
            feed["decoder_cont"] = decoder_cont
        if not feed:
            # Fallback for old single-input models
            feed = {self._input_names[list(self._input_names.keys())[0]]: encoder_cont}

        outputs = self._session.run(self._output_names, feed)

        # outputs[0] shape: [1, 48, 3] — [batch, horizon, quantiles]
        forecast = outputs[0][0]  # [48, 3]

        # Denormalize if metadata available
        if self._denormalize and self._norm_mean.size > 0:
            forecast = forecast * self._norm_std[0] + self._norm_mean[0]

        # Numerical crossings can occur independently of the scale contract.
        # Preserve the quantile semantics expected by every downstream module.
        forecast = np.sort(forecast, axis=-1)

        return QuantileForecast(
            P10=forecast[:, 0],
            P50=forecast[:, 1],
            P90=forecast[:, 2],
        )


def _load_training_cfg(path: str = "data/config/training.yaml") -> dict[str, Any]:
    """加载 YAML 训练配置。

    Parameters
    ----------
    path : str
        YAML 配置文件路径。默认 ``data/config/training.yaml``。

    Returns
    -------
    dict[str, Any]
        解析后的配置字典，含 ``tft`` 和 ``resmlp`` 两个顶级 key。
    """
    import yaml

    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)  # type: ignore[no-any-return]


def _resolve_tft_epochs(epochs: int | None, tft_cfg: dict[str, Any]) -> int:
    """训练轮数：显式参数优先，否则取 ``training.yaml`` 的 ``tft.max_epochs``。"""
    return epochs if epochs is not None else int(tft_cfg["max_epochs"])


def _synthetic_demand_data(
    n_timesteps: int,
    cfg_synthetic: dict[str, Any],
) -> pd.DataFrame:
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
    temp = 5.0 + 15.0 * np.sin(2 * np.pi * t / 8760 - np.pi / 2) + rng.normal(0, 2.0, n_timesteps)
    # 时间特征
    hour = t % 24
    hour_sin = np.sin(2 * np.pi * hour / 24)
    hour_cos = np.cos(2 * np.pi * hour / 24)
    weekday = (t // 24) % 7
    holiday = (weekday >= 5).astype(float)

    # occupancy [0,1]：与 _build_tft_dataset 的 time_varying_known_reals 对齐
    # （occupancy 是 known real，PF 在 _preprocess_data 中会 StandardScaler.fit
    # data[["occupancy"]]——列必须存在）。用 office 冬季工作日曲线平铺（与
    # contracts.schedule.occupancy_curve 同源），供热季合成数据合理近似。
    from contracts import occupancy_curve

    occ_curve = occupancy_curve("office", "winter", True)
    occupancy = np.tile(occ_curve, n_timesteps // 24 + 1)[:n_timesteps]

    return pd.DataFrame(
        {
            "time_idx": t,
            "load_MW": load,
            "temp_C": temp,
            "hour_sin": hour_sin,
            "hour_cos": hour_cos,
            "weekday": weekday,
            "holiday": holiday,
            "occupancy": occupancy,
            "group_id": "zone_0",
        }
    )


def _build_tft_dataset(
    df: pd.DataFrame,
    cfg: dict[str, Any],
    *,
    target_normalizer: Any = "auto",
    scalers: dict[str, Any] | None = None,
) -> TimeSeriesDataSet:
    """将 raw DataFrame 转为 pytorch-forecasting TimeSeriesDataSet。

    Parameters
    ----------
    df : pd.DataFrame
        合成数据或 LP 输出数据。
    cfg : dict
        YAML 中 ``tft`` 的配置。
    target_normalizer : any
        PF 目标归一化器。训练入口把 ``"auto"`` 收敛为可导出的
        ``TorchNormalizer(method="standard")``，配合 ``scalers`` 关闭 reals 标准化——
        闭环推理 ``LoadForecasterTFT.predict`` 喂原始值，训练侧必须
        同口径（否则 encoder 分布错位，预测不可用）。
    scalers : dict or None
        PF reals scalers 覆盖。训练入口的 ``None`` 会解析为
        ``{name: None for name in known_reals}``，保证部署侧使用原始单位。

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
        min_encoder_length=cfg["past_window"],
        max_encoder_length=cfg["past_window"],
        min_prediction_length=cfg["forecast_horizon"],
        max_prediction_length=cfg["forecast_horizon"],
        # temp_C 移入 known reals（2026-08-12，spec §6.1）：气象预报精度足够高，
        # decoder 训练即见未来气温真值；推理时填 NWP 预报值而非零。
        # occupancy（2026-08-19）：面积加权聚合 occupancy [0,1]——需求的主要
        # 驱动因子（内热项 × occupancy）。decoder 训练即见未来 occupancy 真值
        # （occupancy 是确定性函数：由建筑组合 + 小时决定，无需预报）。
        time_varying_known_reals=[
            "hour_sin", "hour_cos", "weekday", "holiday", "temp_C", "occupancy",
        ],
        time_varying_unknown_reals=["load_MW"],
        target_normalizer=target_normalizer,
        scalers=scalers,
    )


def _normalizer_params(normalizer: Any) -> tuple[str, str] | None:
    """提取目标归一化参数 ``(mean, std)`` 为字符串，供 ONNX metadata 写入。

    兼容两种属性约定：
    - sklearn 式 ``mean`` / ``std``（``EncoderNormalizer`` 系）；
    - torch 式 ``center_`` / ``scale_``（``TorchNormalizer``，域内训练显式
      传 ``TorchNormalizer(method="standard")``——"auto" 解析出的 ReLU/
      log 变换无线性参数，返回 None，推理侧保持现状不做反归一化）。

    Parameters
    ----------
    normalizer : any
        PF 目标归一化器（``tft_model.output_transformer``）。

    Returns
    -------
    tuple[str, str] or None
        ``(mean_str, std_str)``；无线性参数时返回 None。
    """
    import numpy as np

    def _to_list(v: Any) -> list[float]:
        if isinstance(v, torch.Tensor):
            v = v.detach().cpu().numpy()
        arr = np.asarray(v, dtype=np.float64)
        return arr.reshape(-1).tolist()

    mean = getattr(normalizer, "mean", None)
    std = getattr(normalizer, "std", None)
    if mean is None or std is None:
        center = getattr(normalizer, "center_", None)
        scale = getattr(normalizer, "scale_", None)
        if center is None or scale is None:
            return None
        mean, std = center, scale
    return str(_to_list(mean)), str(_to_list(std))


class _TFTOnnxWrapper(torch.nn.Module):
    """将 PF TFT 包装为接受扁平张量的 ONNX 兼容模型。

    PF TFT 的 forward() 接收字典，包含 encoder_cont/decoder_cont/
    encoder_lengths/decoder_lengths/encoder_cat/decoder_cat 等 key。
    此 wrapper 做格式桥接：接受分离张量，组装为 TFT 输入字典。
    encoder_cont 与 decoder_cont 作为独立输入，避免导出时将 decoder
    切片固化为常量图。
    """

    def __init__(self, tft_model: TemporalFusionTransformer) -> None:
        super().__init__()
        self.tft = tft_model
        # prediction_length 存储在 dataset_parameters 中（PF 1.8 API）
        hparams = dict(tft_model.hparams)
        self.pred_length = int(
            hparams.get("prediction_length")
            or hparams.get("dataset_parameters", {}).get("max_prediction_length")
            or 48
        )
        # 分类变量维度（无分类变量时为零）
        self._encoder_cat_dim = len(hparams.get("time_varying_categoricals_encoder", []))
        self._decoder_cat_dim = len(hparams.get("time_varying_categoricals_decoder", []))

    def forward(
        self,
        encoder_cont: torch.Tensor,
        decoder_cont: torch.Tensor,
    ) -> torch.Tensor:
        # encoder_cont: [1, past_window, n_encoder_features]
        # decoder_cont: [1, pred_length, n_decoder_features]
        batch_size = encoder_cont.size(0)
        encoder_lengths = torch.full((batch_size,), encoder_cont.size(1), dtype=torch.int64)
        decoder_lengths = torch.full((batch_size,), decoder_cont.size(1), dtype=torch.int64)
        # 分类变量：若模型需要则传空张量
        if self._encoder_cat_dim > 0:
            encoder_cat = torch.zeros(
                batch_size, encoder_cont.size(1), self._encoder_cat_dim, dtype=torch.int64
            )
        else:
            encoder_cat = torch.zeros(batch_size, encoder_cont.size(1), 0, dtype=torch.int64)
        if self._decoder_cat_dim > 0:
            decoder_cat = torch.zeros(
                batch_size, decoder_cont.size(1), self._decoder_cat_dim, dtype=torch.int64
            )
        else:
            decoder_cat = torch.zeros(batch_size, decoder_cont.size(1), 0, dtype=torch.int64)
        # target_scale: [batch, 2] — 反归一化用。ONNX 导出时用单位缩放
        # （推理时由 LoadForecasterTFT 在外部做反归一化）
        # PF target_scale is [center, scale], not [scale, scale].  [1, 1]
        # shifts every normalized prediction by one standard deviation before
        # the external inverse transform, which explains the ~120 MW bias in
        # slurm_198883.  Unit inverse transform is [0, 1].
        target_scale = torch.tensor([[0.0, 1.0]], dtype=encoder_cont.dtype).expand(batch_size, 2)
        x = {
            "encoder_cont": encoder_cont,
            "decoder_cont": decoder_cont,
            "encoder_lengths": encoder_lengths,
            "decoder_lengths": decoder_lengths,
            "encoder_cat": encoder_cat,
            "decoder_cat": decoder_cat,
            "target_scale": target_scale,
        }
        return _extract_tft_prediction(self.tft(x))


def _extract_tft_prediction(output: Any) -> torch.Tensor:
    """Extract prediction across PF dict/NetworkOutput return variants."""
    if isinstance(output, dict):
        prediction = output["prediction"]
    elif hasattr(output, "prediction"):
        prediction = output.prediction
    else:
        try:
            prediction = output["prediction"]
        except (KeyError, TypeError, IndexError) as exc:
            raise TypeError(f"Unsupported TFT output type: {type(output)!r}") from exc
    if not isinstance(prediction, torch.Tensor):
        raise TypeError("TFT prediction output must be a torch.Tensor")
    return prediction


def _export_tft_onnx(
    tft_model: TemporalFusionTransformer,
    past_window: int,
    output_path: str,
    *,
    extra_metadata: dict[str, str] | None = None,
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

    # ONNX 导出前把模型移回 CPU（避免 device mismatch：训练在 GPU 上，
    # 但 dummy 输入在 CPU → torch.export 报 FakeTensorDeviceMismatchError）。
    tft_model_cpu = tft_model.to("cpu")
    wrapper = _TFTOnnxWrapper(tft_model_cpu)
    wrapper.eval()

    pred_length = wrapper.pred_length
    # x_reals 包含自动添加的 encoder_length，需按模型实际维度来
    n_features = len(tft_model_cpu.hparams.x_reals)
    dummy_encoder = torch.randn(1, past_window, n_features)
    # 未来 decoder 特征：简单填零（训练时 decoder_cont 由数据集提供）
    dummy_decoder = torch.zeros(1, pred_length, n_features)

    onnx_path_tmp = output_path.rsplit(".", 1)[0] + "_fp32.onnx"
    # 使用 legacy 导出器（dynamo=False）：TFT 内部使用 encoder_lengths.max()
    # 等数据依赖表达式，torch.export 无法处理。
    torch.onnx.export(
        wrapper,
        (dummy_encoder, dummy_decoder),
        onnx_path_tmp,
        input_names=["encoder_cont", "decoder_cont"],
        output_names=["output"],
        dynamic_axes={
            "encoder_cont": {0: "batch"},
            "decoder_cont": {0: "batch"},
            "output": {0: "batch"},
        },
        opset_version=18,
        dynamo=False,
    )

    # 写入 metadata（归一化参数供推理时反归一化）
    normalizer = tft_model.output_transformer
    metadata: dict[str, str] = {
        "past_window": str(past_window),
        "forecast_horizon": str(pred_length),
        # PF reals 顺序（含自动添加的 encoder_length）——推理时按此顺序组装特征
        "x_reals": ",".join(tft_model.hparams.x_reals),
        "max_encoder_length": str(tft_model.hparams.max_encoder_length),
        "normalization_contract": (
            "encoder_target=zscore;onnx_target_scale=[0,1];external_inverse=true"
        ),
    }
    metadata.update(extra_metadata or {})
    # Try to extract normalizer params (may not always be available)
    # 两种属性约定：sklearn 式 mean/std（EncoderNormalizer 系）与 torch 式
    # center_/scale_（TorchNormalizer，域内训练显式传入的标准缩放）。
    norm_params = _normalizer_params(normalizer)
    if norm_params is not None:
        metadata["normalizer_mean"], metadata["normalizer_std"] = norm_params

    # 注意：fp16 量化已禁用。onnxconverter_common 的自动转换会在
    # multihead_attn / glu 等节点产生混合精度（fp16/fp32 混用），
    # 导致 ORT 加载时报类型不匹配。fp32 ONNX 体积约 14 MB，可接受。
    model_fp32 = onnx.load(onnx_path_tmp)
    for key, value in metadata.items():
        entry = model_fp32.metadata_props.add()
        entry.key = key
        entry.value = value

    onnx.save(model_fp32, output_path)

    os.remove(onnx_path_tmp)


def _tft_prediction_parity_test(
    tft_model: TemporalFusionTransformer,
    validation_loader: Any,
    onnx_path: str,
    *,
    tolerance_mw: float = 0.05,
) -> dict[str, Any]:
    """Compare best-checkpoint PyTorch and ORT outputs on one identical window.

    Three paths are checked: native PF prediction (dataset target_scale), the
    export wrapper plus explicit inverse transform, and ONNX Runtime plus the
    same inverse transform.  The report is persisted beside the ONNX artifact;
    exceeding ``tolerance_mw`` is a hard error.
    """
    import onnxruntime as ort

    try:
        batch_x, _ = next(iter(validation_loader))
    except StopIteration as exc:
        raise RuntimeError("TFT parity test requires a non-empty validation loader") from exc

    cpu_x = {
        key: value.detach().cpu() if isinstance(value, torch.Tensor) else value
        for key, value in batch_x.items()
    }
    model = tft_model.to("cpu").eval()
    wrapper = _TFTOnnxWrapper(model).eval()
    encoder = cpu_x["encoder_cont"][:1]
    decoder = cpu_x["decoder_cont"][:1]
    native_x = {
        key: value[:1] if isinstance(value, torch.Tensor) and value.ndim > 0 else value
        for key, value in cpu_x.items()
    }
    with torch.inference_mode():
        native_out = model(native_x)
        native = _extract_tft_prediction(native_out)
        wrapped_normalized = wrapper(encoder, decoder)

    norm_params = _normalizer_params(model.output_transformer)
    if norm_params is None:
        raise RuntimeError("TFT parity test requires an explicit linear target normalizer")
    center = float(np.asarray(json.loads(norm_params[0]), dtype=np.float64).reshape(-1)[0])
    scale = float(np.asarray(json.loads(norm_params[1]), dtype=np.float64).reshape(-1)[0])
    if not np.isfinite(scale) or scale <= 0:
        raise RuntimeError(f"Invalid TFT target scale: {scale}")

    load_index = list(model.hparams.x_reals).index("load_MW")
    encoder_target = encoder[..., load_index].detach().numpy()
    encoder_target_raw = encoder_target * scale + center
    encoder_target_roundtrip = (encoder_target_raw - center) / scale
    encoder_roundtrip_error = float(
        np.max(np.abs(encoder_target_roundtrip - encoder_target))
    )
    native_target_scale = native_x["target_scale"].detach().numpy().reshape(-1, 2)[0]
    target_scale_error = float(
        np.max(np.abs(native_target_scale - np.asarray([center, scale])))
    )

    wrapped_raw = wrapped_normalized.detach().numpy() * scale + center
    native_raw = native.detach().numpy()
    session = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
    ort_normalized = session.run(
        None,
        {
            "encoder_cont": encoder.numpy().astype(np.float32, copy=False),
            "decoder_cont": decoder.numpy().astype(np.float32, copy=False),
        },
    )[0]
    ort_raw = ort_normalized * scale + center

    labels = ("P10", "P50", "P90")

    def comparison(left: np.ndarray, right: np.ndarray) -> dict[str, Any]:
        delta = np.abs(np.asarray(left) - np.asarray(right))
        return {
            label: {
                "max_abs_mw": float(delta[..., idx].max()),
                "mean_abs_mw": float(delta[..., idx].mean()),
            }
            for idx, label in enumerate(labels)
        }

    native_vs_wrapper = comparison(native_raw, wrapped_raw)
    native_vs_onnx = comparison(native_raw, ort_raw)
    wrapper_vs_onnx = comparison(wrapped_raw, ort_raw)
    max_abs = max(
        item["max_abs_mw"]
        for block in (native_vs_wrapper, native_vs_onnx, wrapper_vs_onnx)
        for item in block.values()
    )
    scale_tolerance = 1e-5
    report: dict[str, Any] = {
        "passed": bool(
            max_abs <= tolerance_mw
            and target_scale_error <= scale_tolerance
            and encoder_roundtrip_error <= scale_tolerance
        ),
        "tolerance_mw": tolerance_mw,
        "scale_tolerance": scale_tolerance,
        "max_abs_mw": float(max_abs),
        "target_normalizer": type(model.output_transformer).__name__,
        "target_center": center,
        "target_scale": scale,
        "validation_batch_target_scale": native_target_scale.tolist(),
        "validation_target_scale_max_abs_error": target_scale_error,
        "encoder_target_zscore_roundtrip_max_abs": encoder_roundtrip_error,
        "inverse_transform": "prediction_MW = normalized_prediction * target_scale + target_center",
        "input_window": {
            "encoder_shape": list(encoder.shape),
            "decoder_shape": list(decoder.shape),
            "same_tensor_for_all_paths": True,
        },
        "native_vs_wrapper": native_vs_wrapper,
        "native_vs_onnx": native_vs_onnx,
        "wrapper_vs_onnx": wrapper_vs_onnx,
    }
    parity_path = os.path.splitext(onnx_path)[0] + ".parity.json"
    with open(parity_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    report["report_path"] = os.path.abspath(parity_path)
    if not report["passed"]:
        raise RuntimeError(
            f"TFT PyTorch/ONNX parity failed: max_abs={max_abs:.6f} MW "
            f"(tolerance={tolerance_mw:.6f} MW), scale_error={target_scale_error:.6g}, "
            f"roundtrip_error={encoder_roundtrip_error:.6g}; report={parity_path}"
        )
    return report


def train_tft(
    config: Config,
    model_input: ModelInput,
    output_path: str,
    epochs: int | None = None,
    df: pd.DataFrame | None = None,
    *,
    target_normalizer: Any = "auto",
    scalers: dict[str, Any] | None = None,
    callbacks: list[Any] | None = None,
    validation_df: pd.DataFrame | None = None,
    validation_min_prediction_idx: int | None = None,
    accelerator: str = "auto",
    devices: str | int | list[int] = "auto",
    strategy: str = "auto",
    precision: str = "auto",
    num_workers: int = 0,
    batch_size: int | None = None,
    random_state: int | None = None,
    progress_callback: Callable[[dict[str, float]], None] | None = None,
    lightning_logger: Any = False,
    hidden_size: int | None = None,
    lstm_layers: int | None = None,
    dropout: float | None = None,
    weight_decay: float | None = None,
    reduce_on_plateau_patience: int | None = None,
    reduce_on_plateau_factor: float | None = None,
    parity_tolerance_mw: float = 0.05,
) -> dict[str, Any]:
    """Offline training of the TFT load forecasting model.

    Training pipeline:

    1. Load YAML config (``data/config/training.yaml``).
    2. Generate synthetic demand data (sine + noise)；或 ``df`` 给定
       域内时序（阶段 2：闭环同源 demand/weather 组装，``scripts/
       retrain_mpc_domain.py`` 调用）。
    3. Build ``TimeSeriesDataSet`` (pytorch-forecasting).
    4. Train TFT with pinball loss, AdamW, cosine annealing.
    5. Export ONNX fp16 → ``output_path``.

    Parameters
    ----------
    config : Config
        Top-level configuration（保留参数，阶段 2 用于推断维度）。
    model_input : ModelInput
        Full-season data（保留参数，阶段 1 忽略；域内时序由调用方从
        ModelInput 组装为 ``df``）。
    output_path : str
        ONNX 导出路径。
    epochs : int or None
        训练轮数，覆盖 YAML 默认值；``None`` 时取
        ``training.yaml`` 的 ``tft.max_epochs``。
    df : pandas.DataFrame or None
        域内训练时序（列: time_idx/load_MW/temp_C/hour_sin/hour_cos/
        weekday/holiday/group_id——与 ``_synthetic_demand_data`` 同构）。
        ``None`` = 阶段 1 合成数据（现状行为）。
    target_normalizer : any
        ``"auto"`` 会转换为显式 ``TorchNormalizer(method="standard")``；
        推理反归一化依赖 metadata 中的线性参数。
    scalers : dict or None
        ``None`` 会关闭 known reals 的隐式标准化（推理喂原始值，训练侧
        必须同口径）；也可显式传入受控 scaler 映射。
    callbacks : list or None
        额外 lightning callback（合并进 EarlyStopping）；外部可注入
        val_loss 记录回调以观测收敛曲线。
    validation_df : pandas.DataFrame or None
        独立时间验证数据。可包含训练集末尾的 encoder context；其目标起点由
        ``validation_min_prediction_idx`` 限制，避免训练目标进入验证损失。
    """
    import logging
    import os
    import time

    import torch
    from pytorch_forecasting import TemporalFusionTransformer, TimeSeriesDataSet
    from pytorch_forecasting.metrics import QuantileLoss as PFQuantileLoss

    logger = logging.getLogger(__name__)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    # ── 1. Load config ──
    cfg = _load_training_cfg()
    tft_cfg = cfg["tft"]
    seed = random_state if random_state is not None else cfg.get("seed", 42)
    torch.manual_seed(seed)
    np.random.seed(seed)
    epochs = _resolve_tft_epochs(epochs, tft_cfg)
    effective_batch_size = batch_size or int(tft_cfg["batch_size"])
    effective_hidden_size = int(hidden_size or tft_cfg["hidden_dim"])
    effective_lstm_layers = int(lstm_layers or tft_cfg["lstm_layers"])
    effective_dropout = float(dropout if dropout is not None else tft_cfg["dropout"])
    effective_weight_decay = float(
        weight_decay if weight_decay is not None else tft_cfg.get("weight_decay", 1e-4)
    )
    plateau_patience = int(
        reduce_on_plateau_patience
        if reduce_on_plateau_patience is not None
        else tft_cfg.get("reduce_on_plateau_patience", 4)
    )
    plateau_factor = float(
        reduce_on_plateau_factor
        if reduce_on_plateau_factor is not None
        else tft_cfg.get("reduce_on_plateau_factor", 2.0)
    )
    if effective_batch_size < 1 or num_workers < 0:
        raise ValueError("batch_size must be positive and num_workers must be non-negative")
    # Every exported model must have a reproducible linear target transform.
    # Likewise, deployment supplies known reals in physical/native units, so
    # disable PF's implicit per-feature scalers unless callers explicitly
    # provide another fully managed transform contract.
    if isinstance(target_normalizer, str) and target_normalizer == "auto":
        target_normalizer = TorchNormalizer(method="standard")
    if scalers is None:
        scalers = dict.fromkeys(
            (
                "encoder_length",
                "hour_sin",
                "hour_cos",
                "weekday",
                "holiday",
                "temp_C",
                "occupancy",
            )
        )

    # ── 2. Generate training series ──
    if df is None:
        # 阶段 1：合成数据（sine + noise）——现状行为
        synth_cfg = dict(tft_cfg["synthetic"])
        synth_cfg["seed"] = seed
        df = _synthetic_demand_data(
            n_timesteps=synth_cfg["n_timesteps"],
            cfg_synthetic=synth_cfg,
        )

    # ── 3. Build dataset ──
    dataset = _build_tft_dataset(
        df, tft_cfg, target_normalizer=target_normalizer, scalers=scalers
    )
    if validation_df is None:
        # Backward-compatible fallback for standalone/synthetic smoke training.
        val_dataset = TimeSeriesDataSet.from_dataset(
            dataset, df, predict=True, stop_randomization=True
        )
    else:
        if validation_min_prediction_idx is None:
            raise ValueError(
                "validation_min_prediction_idx is required when validation_df is provided"
            )
        val_dataset = TimeSeriesDataSet.from_dataset(
            dataset,
            validation_df,
            min_prediction_idx=validation_min_prediction_idx,
            stop_randomization=True,
        )
    train_loader = dataset.to_dataloader(
        train=True,
        batch_size=effective_batch_size,
        num_workers=num_workers,
        persistent_workers=num_workers > 0,
    )
    val_loader = val_dataset.to_dataloader(
        train=False,
        batch_size=effective_batch_size,
        num_workers=num_workers,
        persistent_workers=num_workers > 0,
    )

    # ── 4. Build model ──
    tft_model = TemporalFusionTransformer.from_dataset(
        dataset,
        learning_rate=tft_cfg["learning_rate"],
        hidden_size=effective_hidden_size,
        attention_head_size=tft_cfg["attention_heads"],
        lstm_layers=effective_lstm_layers,
        dropout=effective_dropout,
        loss=PFQuantileLoss(tft_cfg["quantiles"]),
        optimizer="adamw",
        weight_decay=effective_weight_decay,
        reduce_on_plateau_patience=plateau_patience,
        reduce_on_plateau_reduction=plateau_factor,
    )

    # ── 5. Train ──
    import lightning.pytorch as pl
    from lightning.pytorch.callbacks import EarlyStopping, ModelCheckpoint

    history: list[dict[str, float]] = []
    training_started = time.perf_counter()

    class _TrainingHistory(pl.Callback):
        def __init__(self) -> None:
            self.epoch_started = training_started

        def on_train_epoch_start(self, trainer: Any, pl_module: Any) -> None:
            del trainer, pl_module
            self.epoch_started = time.perf_counter()

        def on_validation_epoch_end(self, trainer: Any, pl_module: Any) -> None:
            del pl_module
            if trainer.sanity_checking or not trainer.is_global_zero:
                return
            metrics = trainer.callback_metrics

            def value(*names: str) -> float:
                for name in names:
                    metric = metrics.get(name)
                    if metric is not None:
                        return float(metric.detach().cpu() if hasattr(metric, "detach") else metric)
                return float("nan")

            epoch = int(trainer.current_epoch) + 1
            elapsed = time.perf_counter() - training_started
            record = {
                "epoch": float(epoch),
                "train_loss": value("train_loss_epoch", "train_loss"),
                "validation_loss": value("val_loss"),
                "epoch_seconds": time.perf_counter() - self.epoch_started,
                "elapsed_seconds": elapsed,
                "eta_seconds": elapsed / epoch * max(epochs - epoch, 0),
                "learning_rate": float(trainer.optimizers[0].param_groups[0]["lr"]),
            }
            history.append(record)
            if progress_callback is not None:
                progress_callback(record)

    history_callback = _TrainingHistory()

    early_stop = EarlyStopping(
        monitor="val_loss",
        patience=tft_cfg["early_stopping_patience"],
        mode="min",
    )
    checkpoint_dir = os.path.splitext(output_path)[0] + "_checkpoints"
    checkpoint_callback = ModelCheckpoint(
        dirpath=checkpoint_dir,
        filename="best-{epoch:03d}-{val_loss:.6f}",
        monitor="val_loss",
        mode="min",
        save_top_k=1,
        save_last=False,
        auto_insert_metric_name=False,
    )
    # GPU acceleration and precision are explicit so formal runs can use A100s.
    import torch as _torch

    if accelerator == "auto":
        resolved_accelerator = "gpu" if _torch.cuda.is_available() else "cpu"
    elif accelerator in {"gpu", "cuda"}:
        if not _torch.cuda.is_available():
            raise RuntimeError("GPU was requested for TFT training but CUDA is not available")
        resolved_accelerator = "gpu"
    elif accelerator == "cpu":
        resolved_accelerator = "cpu"
    else:
        raise ValueError("accelerator must be 'auto', 'cpu', 'gpu', or 'cuda'")
    resolved_devices: str | int | list[int] = (
        "auto" if resolved_accelerator == "cpu" else devices
    )
    if precision == "auto":
        resolved_precision = (
            "bf16-mixed"
            if resolved_accelerator == "gpu" and _torch.cuda.is_bf16_supported()
            else "32-true"
        )
    else:
        resolved_precision = precision
    trainer = pl.Trainer(
        max_epochs=epochs,
        gradient_clip_val=tft_cfg["gradient_clip_val"],
        callbacks=[early_stop, checkpoint_callback, history_callback, *(callbacks or [])],
        enable_progress_bar=True,
        enable_model_summary=False,
        logger=lightning_logger,
        accelerator=resolved_accelerator,
        devices=resolved_devices,
        strategy=strategy,
        precision=resolved_precision,
        deterministic="warn",
    )
    trainer.fit(tft_model, train_loader, val_loader)

    # ── 6. Reload the validation-best checkpoint, then export and verify ──
    best_model_path = checkpoint_callback.best_model_path
    if not best_model_path:
        raise RuntimeError("TFT training did not produce a validation-best checkpoint")
    best_checkpoint = torch.load(best_model_path, map_location="cpu", weights_only=False)
    best_epoch = int(best_checkpoint.get("epoch", -1)) + 1
    best_val_loss = float(checkpoint_callback.best_model_score.detach().cpu())
    best_model = TemporalFusionTransformer.load_from_checkpoint(best_model_path, map_location="cpu")
    _export_tft_onnx(
        best_model,
        tft_cfg["past_window"],
        output_path,
        extra_metadata={
            "best_model_path": os.path.abspath(best_model_path),
            "best_epoch": str(best_epoch),
            "best_val_loss": repr(best_val_loss),
        },
    )
    parity_report = _tft_prediction_parity_test(
        best_model,
        val_loader,
        output_path,
        tolerance_mw=parity_tolerance_mw,
    )
    logger.info("TFT ONNX exported to %s", output_path)
    parameter_count = sum(parameter.numel() for parameter in best_model.parameters())
    return {
        "history": history,
        "epochs_trained": len(history),
        "best_validation_loss": best_val_loss,
        "best_model_path": os.path.abspath(best_model_path),
        "best_epoch": best_epoch,
        "best_val_loss": best_val_loss,
        "parity": parity_report,
        "parameter_count": parameter_count,
        "batch_size": effective_batch_size,
        "lstm_layers": effective_lstm_layers,
        "hidden_dim": effective_hidden_size,
        "dropout": effective_dropout,
        "weight_decay": effective_weight_decay,
        "reduce_on_plateau_patience": plateau_patience,
        "precision": resolved_precision,
        "accelerator": resolved_accelerator,
        "devices": resolved_devices,
    }
