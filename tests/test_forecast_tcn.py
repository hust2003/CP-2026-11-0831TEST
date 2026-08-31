"""Tests for the TCN implementation."""

import numpy as np
import pytest

from thermanexus.control.forecast_tcn import LoadForecasterTCN, _build_tcn_inputs


def test_tcn_loader_reports_missing_model(tmp_path):
    with pytest.raises(FileNotFoundError):
        LoadForecasterTCN(str(tmp_path / "missing.onnx"))


def test_tcn_forward_shape_and_loss():
    torch = pytest.importorskip("torch")
    from thermanexus.control.forecast_tcn import TCNQuantileModel, pinball_loss

    model = TCNQuantileModel(channels=8, dropout=0.0)
    history = torch.randn(2, 7, 72)
    future = torch.randn(2, 6, 48)
    outputs = model(history, future)
    assert outputs.shape == (2, 48, 3)
    assert torch.all(outputs[..., 0] <= outputs[..., 1])
    assert torch.all(outputs[..., 1] <= outputs[..., 2])
    assert torch.all(outputs >= 0.0)
    loss = pinball_loss(outputs, torch.rand(2, 48))
    assert np.isfinite(float(loss.detach().item()))


def test_tcn_input_uses_future_temperature():
    normalization = np.array([20.0, 2.0, 5.0, 5.0])
    history, future = _build_tcn_inputs(
        np.full(72, 20.0),
        np.full(72, 5.0),
        {},
        normalization,
        future_temp=np.arange(48.0),
    )
    assert history.shape == (1, 7, 72)
    assert future.shape == (1, 6, 48)
    np.testing.assert_allclose(future[0, 0], (np.arange(48.0) - 5.0) / 5.0)
