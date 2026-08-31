"""thermanexus.control.forecast 的测试 — TFT 负荷预测。"""

import sys

import numpy as np
import pytest


@pytest.fixture
def sample_input():
    """72h of past load and temperature data."""
    past_load = np.random.default_rng(42).uniform(30, 80, size=72).astype(np.float32)
    past_temp = np.random.default_rng(42).uniform(-5, 10, size=72).astype(np.float32)
    features = {
        "hour": np.arange(72) % 24,
        "weekday": np.zeros(72, dtype=np.int64),
        "holiday": np.zeros(72, dtype=np.int64),
    }
    return past_load, past_temp, features


class TestQuantileForecast:
    """QuantileForecast dataclass."""

    def test_quantile_forecast_creation(self):
        from thermanexus.control.forecast import QuantileForecast

        qf = QuantileForecast(
            P10=np.array([10.0, 11.0] * 24),
            P50=np.array([15.0, 16.0] * 24),
            P90=np.array([20.0, 21.0] * 24),
        )
        assert len(qf.P10) == 48
        assert len(qf.P50) == 48
        assert len(qf.P90) == 48


class TestLoadForecasterTFT:
    """LoadForecasterTFT — ONNX inference for 72h→48h demand forecasting."""

    def test_onnx_load_failure_is_graceful(self):
        """Loading a nonexistent ONNX file should raise FileNotFoundError, not crash."""
        from thermanexus.control.forecast import LoadForecasterTFT

        with pytest.raises(FileNotFoundError):
            LoadForecasterTFT("nonexistent_model.onnx")

    def test_predict_output_length(self, sample_input):
        """predict() should return 48h forecasts for each quantile."""
        from thermanexus.control.forecast import LoadForecasterTFT

        try:
            forecaster = LoadForecasterTFT("models/load_forecast.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available for integration test")

        past_load, past_temp, features = sample_input
        result = forecaster.predict(past_load, past_temp, features)
        assert len(result.P10) == 48
        assert len(result.P50) == 48
        assert len(result.P90) == 48

    def test_predict_quantile_ordering(self, sample_input):
        """P10 <= P50 <= P90 at every time step."""
        from thermanexus.control.forecast import LoadForecasterTFT

        try:
            forecaster = LoadForecasterTFT("models/load_forecast.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available")

        past_load, past_temp, features = sample_input
        result = forecaster.predict(past_load, past_temp, features)

        for t in range(48):
            assert result.P10[t] <= result.P50[t] + 1e-6
            assert result.P50[t] <= result.P90[t] + 1e-6

    def test_predict_returns_numpy_arrays(self, sample_input):
        """All quantile outputs should be numpy float arrays."""
        from thermanexus.control.forecast import LoadForecasterTFT

        try:
            forecaster = LoadForecasterTFT("models/load_forecast.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available")

        past_load, past_temp, features = sample_input
        result = forecaster.predict(past_load, past_temp, features)

        assert isinstance(result.P10, np.ndarray)
        assert isinstance(result.P50, np.ndarray)
        assert isinstance(result.P90, np.ndarray)
        assert result.P10.dtype in (np.float32, np.float64)

    def test_predict_with_constant_input(self, sample_input):
        """Constant load and temperature should produce reasonable output."""
        from thermanexus.control.forecast import LoadForecasterTFT

        try:
            forecaster = LoadForecasterTFT("models/load_forecast.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available")

        past_load = np.full(72, 50.0, dtype=np.float32)
        past_temp = np.full(72, 5.0, dtype=np.float32)
        features = {
            "hour": np.arange(72) % 24,
            "weekday": np.zeros(72),
            "holiday": np.zeros(72),
        }

        result = forecaster.predict(past_load, past_temp, features)
        assert np.all(np.isfinite(result.P50))
        assert np.all(result.P50 >= -1e-6)

    def test_class_exists_and_has_correct_signature(self):
        """Verify LoadForecasterTFT class exists with expected methods."""
        import inspect

        from thermanexus.control.forecast import LoadForecasterTFT
        sig = inspect.signature(LoadForecasterTFT.__init__)
        params = list(sig.parameters.keys())
        assert "self" in params
        assert "onnx_path" in params

        sig = inspect.signature(LoadForecasterTFT.predict)
        params = list(sig.parameters.keys())
        assert "self" in params
        assert "past_load" in params
        assert "past_temp" in params
        assert "features" in params


def _make_fake_onnx_session(monkeypatch, metadata: dict):
    """构造带指定 metadata 的 fake onnxruntime session。"""
    import types as _types


    class FakeInferenceSession:
        def __init__(self, path):
            self.path = path

        def get_inputs(self):
            return [
                _types.SimpleNamespace(name="encoder_cont"),
                _types.SimpleNamespace(name="decoder_cont"),
            ]

        def get_outputs(self):
            return [_types.SimpleNamespace(name="output")]

        def get_modelmeta(self):
            return _types.SimpleNamespace(custom_metadata_map=metadata)

        def run(self, output_names, input_feed):
            n = input_feed["decoder_cont"].shape[1]
            out = np.random.default_rng(0).random((1, n, 3)).astype(np.float32)
            return [out]

    monkeypatch.setitem(
        sys.modules,
        "onnxruntime",
        _types.SimpleNamespace(InferenceSession=FakeInferenceSession),
    )


def test_predict_window_and_horizon_from_metadata(monkeypatch, tmp_path):
    """推理窗口/时域应从 ONNX metadata 读取，而非写死 72/48。"""
    import os

    from thermanexus.control.forecast import LoadForecasterTFT

    onnx_path = os.path.join(tmp_path, "fake.onnx")
    with open(onnx_path, "w", encoding="utf-8") as f:
        f.write("fake")
    _make_fake_onnx_session(
        monkeypatch,
        {
            "max_encoder_length": "36",
            "forecast_horizon": "24",
            "x_reals": "load_MW,temp_C,hour_sin,hour_cos,weekday,holiday,encoder_length",
            "normalizer_mean": "[0.0,0.0,0.0,0.0,0.0,0.0,0.0]",
            "normalizer_std": "[1.0,1.0,1.0,1.0,1.0,1.0,1.0]",
        },
    )
    forecaster = LoadForecasterTFT(onnx_path)

    assert forecaster._max_encoder_length == 36
    assert forecaster._forecast_horizon == 24

    past_load = np.zeros(36, dtype=np.float32)
    past_temp = np.zeros(36, dtype=np.float32)
    features = {
        "hour": np.arange(36) % 24,
        "weekday": np.zeros(36, dtype=np.int64),
        "holiday": np.zeros(36, dtype=np.int64),
    }
    result = forecaster.predict(past_load, past_temp, features)
    assert len(result.P50) == 24


def test_tft_deployment_target_normalization_and_inverse_transform():
    """Raw history and normalized ONNX outputs must use one target scale contract."""
    import types

    from thermanexus.control.forecast import LoadForecasterTFT

    class Session:
        def get_inputs(self):
            return [
                types.SimpleNamespace(name="encoder_cont"),
                types.SimpleNamespace(name="decoder_cont"),
            ]

        def get_outputs(self):
            return [types.SimpleNamespace(name="output")]

        def get_modelmeta(self):
            return types.SimpleNamespace(
                custom_metadata_map={
                    "max_encoder_length": "72",
                    "forecast_horizon": "48",
                    "x_reals": "load_MW,temp_C,hour_sin,hour_cos,weekday,holiday",
                    "normalizer_mean": "[100.0]",
                    "normalizer_std": "[20.0]",
                }
            )

        def run(self, output_names, feed):
            del output_names
            self.feed = feed
            normalized = np.tile(np.asarray([-1.0, 0.0, 1.0]), (1, 48, 1))
            return [normalized.astype(np.float32)]

    session = Session()
    forecaster = LoadForecasterTFT("unused.onnx", session=session)
    past_load = np.linspace(80.0, 120.0, 72)
    result = forecaster.predict(
        past_load,
        np.zeros(72),
        {"hour": np.arange(72) % 24, "weekday": np.zeros(72), "holiday": np.zeros(72)},
        future_temp=np.zeros(48),
    )
    encoder_load = session.feed["encoder_cont"][0, :, 0]
    np.testing.assert_allclose(encoder_load, (past_load - 100.0) / 20.0)
    np.testing.assert_allclose(result.P10, 80.0)
    np.testing.assert_allclose(result.P50, 100.0)
    np.testing.assert_allclose(result.P90, 120.0)


def test_train_tft_epochs_default_from_yaml():
    """train_tft 未显式传 epochs 时应取 training.yaml 的 tft.max_epochs。"""
    from thermanexus.control.forecast import _resolve_tft_epochs

    cfg = {"tft": {"max_epochs": 500}}
    assert _resolve_tft_epochs(None, cfg["tft"]) == 500
    assert _resolve_tft_epochs(1, cfg["tft"]) == 1


def test_control_package_re_exports_forecaster():
    """LoadForecasterTFT and QuantileForecast should be importable from thermanexus.control."""
    from thermanexus.control import LoadForecasterTFT, QuantileForecast

    assert LoadForecasterTFT is not None
    assert QuantileForecast is not None


class TestLoadForecasterTFTPredict:
    """predict(future_temp=) — decoder temp_C 填预报值（feed 捕获，不依赖真实模型）。"""

    @pytest.fixture
    def dummy_onnx(self, tmp_path):
        from thermanexus.control.forecast import _make_dummy_forecast_onnx

        path = tmp_path / "dummy_fc.onnx"
        _make_dummy_forecast_onnx(str(path))
        return str(path)

    def _capture_feed(self, forecaster, monkeypatch, out_shape=(1, 48, 3)):
        captured: dict = {}

        def fake_run(output_names, feed):
            captured["feed"] = feed
            return [np.full(out_shape, 50.0, dtype=np.float32)]

        monkeypatch.setattr(forecaster._session, "run", fake_run)
        return captured

    def _temp_idx(self, forecaster) -> int:
        """temp_C 特征索引：metadata x_reals 优先，否则回退插入顺序。"""
        if forecaster._x_reals:
            return forecaster._x_reals.index("temp_C")
        return [
            "load_MW",
            "temp_C",
            "hour_sin",
            "hour_cos",
            "weekday",
            "holiday",
            "encoder_length",
            "occupancy",
        ].index("temp_C")

    def test_predict_fills_decoder_temp_with_future_temp(
        self, dummy_onnx, monkeypatch, sample_input
    ):
        """future_temp 提供 → decoder_cont[:, :, 1]（temp_C 索引）== future_temp。"""
        from thermanexus.control.forecast import LoadForecasterTFT

        forecaster = LoadForecasterTFT(dummy_onnx)
        captured = self._capture_feed(forecaster, monkeypatch)
        past_load, past_temp, features = sample_input
        future_temp = np.arange(48, dtype=np.float32)

        forecaster.predict(past_load, past_temp, features, future_temp=future_temp)

        decoder = captured["feed"]["decoder_cont"]
        assert decoder.shape == (1, 48, 8)  # [batch, horizon, 8 features (+occupancy)]
        assert np.allclose(
            decoder[0, :, self._temp_idx(forecaster)], future_temp
        )

    def test_predict_decoder_temp_zero_when_no_future_temp(
        self, dummy_onnx, monkeypatch, sample_input
    ):
        """future_temp=None → decoder temp_C 全零（旧行为向后兼容）。"""
        from thermanexus.control.forecast import LoadForecasterTFT

        forecaster = LoadForecasterTFT(dummy_onnx)
        captured = self._capture_feed(forecaster, monkeypatch)
        past_load, past_temp, features = sample_input

        forecaster.predict(past_load, past_temp, features)

        decoder = captured["feed"]["decoder_cont"]
        assert np.allclose(decoder[0, :, self._temp_idx(forecaster)], 0.0)

    def test_dataset_treats_temp_as_known_reals(self):
        """训练数据集：temp_C 在 time_varying_known_reals（decoder 训练见真值）。"""
        import pandas as pd

        from thermanexus.control.forecast import _build_tft_dataset

        n = 140
        df = pd.DataFrame(
            {
                "time_idx": list(range(n)),
                "load_MW": [50.0] * n,
                "temp_C": [2.0] * n,
                "hour_sin": [0.0] * n,
                "hour_cos": [1.0] * n,
                "weekday": [0] * n,
                "holiday": [0] * n,
                "group_id": ["zone_0"] * n,
                "occupancy": [0.5] * n,
            }
        )
        cfg = {
            "past_window": 72,
            "forecast_horizon": 48,
        }
        ds = _build_tft_dataset(df, cfg)
        assert "temp_C" in ds.time_varying_known_reals
        assert "occupancy" in ds.time_varying_known_reals
        assert "temp_C" not in ds.time_varying_unknown_reals
