"""TFT training smoke test — synthetic data → train → ONNX → inference."""

import os
import tempfile

import numpy as np


class TestTrainTFT:
    """train_tft() — full training pipeline smoke test."""

    def test_training_runs_and_produces_onnx(self):
        """train_tft should run and produce a valid ONNX file."""
        from unittest.mock import MagicMock

        from thermanexus.control.forecast import train_tft

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_tft.onnx")
            config = MagicMock()
            model_input = MagicMock()

            train_tft(config, model_input, output_path, epochs=1)

            assert os.path.exists(output_path), "ONNX file not created"
            assert os.path.getsize(output_path) > 1000, "ONNX file too small"

    def test_onnx_can_be_loaded_by_inference_class(self):
        """Exported ONNX should be loadable by LoadForecasterTFT."""
        from unittest.mock import MagicMock

        from thermanexus.control.forecast import LoadForecasterTFT, train_tft

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_tft.onnx")
            train_tft(MagicMock(), MagicMock(), output_path, epochs=1)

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


class TestTrainTFTDomain:
    """train_tft(df=...) — 域内化训练路径（闭环推理同源同口径数据）。"""

    def _domain_df(self, n: int = 400, seed: int = 7):
        import pandas as pd

        from contracts import occupancy_curve

        rng = np.random.default_rng(seed)
        t = np.arange(n)
        load = 40.0 + 15.0 * np.sin(2 * np.pi * t / 24) + rng.normal(0, 3, n)
        # occupancy [0,1]：_build_tft_dataset 将其列为 time_varying_known_reals，
        # PF 在 _preprocess_data 中会 StandardScaler.fit data[["occupancy"]]——
        # 列必须存在，否则 KeyError。用 office 冬季工作日曲线平铺（与生产合成数据同源）。
        occ_curve = occupancy_curve("office", "winter", True)
        occupancy = np.tile(occ_curve, n // 24 + 1)[:n]
        return pd.DataFrame(
            {
                "time_idx": t,
                "load_MW": load,
                "temp_C": 5.0 + 10.0 * np.sin(2 * np.pi * t / 168),
                "hour_sin": np.sin(2 * np.pi * (t % 24) / 24),
                "hour_cos": np.cos(2 * np.pi * (t % 24) / 24),
                "weekday": ((t // 24) % 7).astype(float),
                "holiday": ((t // 24) % 7 >= 5).astype(float),
                "occupancy": occupancy,
                "group_id": "zone_0",
            }
        )

    def test_custom_df_training_runs_and_denormalizes(self):
        """自定义 df + TorchNormalizer + 关闭 reals scaler → ONNX 带归一化
        metadata，推理输出回到目标原始 MW 量级（域内一致）。"""
        from unittest.mock import MagicMock

        from pytorch_forecasting.data.encoders import TorchNormalizer

        from thermanexus.control.forecast import LoadForecasterTFT, train_tft

        # 关闭 reals 标准化（推理喂原始值）：目标 load_MW 由
        # target_normalizer 单独处理，不能出现在 scalers 中（PF 断言）。
        _no_scale = ("encoder_length", "hour_sin", "hour_cos", "weekday", "holiday", "temp_C")
        scalers = dict.fromkeys(_no_scale)
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_tft_domain.onnx")
            df = self._domain_df()
            train_tft(
                MagicMock(),
                MagicMock(),
                output_path,
                epochs=1,
                df=df,
                target_normalizer=TorchNormalizer(method="standard"),
                scalers=scalers,
            )
            assert os.path.exists(output_path), "ONNX file not created"

            forecaster = LoadForecasterTFT(output_path)
            # TorchNormalizer 的 center_/scale_ 必须落入 metadata（反归一化路径）
            assert forecaster._denormalize, "normalizer metadata expected"

            past_load = df["load_MW"].to_numpy()[:72].astype(np.float32)
            past_temp = df["temp_C"].to_numpy()[:72].astype(np.float32)
            features = {
                "hour": np.arange(72) % 24,
                "weekday": np.zeros(72, dtype=np.int64),
                "holiday": np.zeros(72, dtype=np.int64),
            }
            result = forecaster.predict(past_load, past_temp, features)
            assert np.all(np.isfinite(result.P50))
            # 反归一化后应在目标（~40 MW 基准）量级，而非 N(0,1)
            assert 10.0 < float(np.mean(result.P50)) < 80.0

    def test_custom_df_with_metrics_callback(self):
        """train_tft 透传 callbacks——外部可记录 val_loss 曲线（收敛可见）。"""
        from unittest.mock import MagicMock

        import lightning.pytorch as pl

        from thermanexus.control.forecast import train_tft

        seen: list[float] = []

        class _Recorder(pl.Callback):
            def on_validation_epoch_end(self, trainer, pl_module) -> None:  # type: ignore[no-untyped-def]
                # sanity-check 校验轮 val_loss 尚未挂载——防御跳过
                v = trainer.callback_metrics.get("val_loss")
                if v is not None:
                    seen.append(float(v))

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_tft_cb.onnx")
            train_tft(
                MagicMock(),
                MagicMock(),
                output_path,
                epochs=2,
                df=self._domain_df(n=300),
                callbacks=[_Recorder()],
            )
            assert os.path.exists(output_path)
            assert len(seen) >= 1, "val_loss callback 未触发"
