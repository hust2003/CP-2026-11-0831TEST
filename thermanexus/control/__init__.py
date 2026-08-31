"""模型预测控制、负荷预测与神经网络模块。

Forecasting utilities are imported eagerly because they are lightweight at
runtime.  MPC/optimization objects are loaded lazily so users can run the
forecast benchmark without importing the Pyomo optimization stack first.
"""

from __future__ import annotations

from typing import Any

from thermanexus.control.forecast import LoadForecasterTFT, QuantileForecast, train_tft
from thermanexus.control.forecast_baselines import PersistenceForecaster, SeasonalNaiveForecaster
from thermanexus.control.forecast_ensemble import (
    EnsembleLoadForecaster,
    MeanEnsembleForecaster,
    optimize_ensemble_weight,
    optimize_horizon_group_weights,
)
from thermanexus.control.forecast_metrics import (
    ForecastMetrics,
    evaluate_forecast,
    quantile_pinball_loss,
)
from thermanexus.control.forecast_postprocessing import (
    ConformalCalibratedForecaster,
    HeatingGateConfig,
    HeatingGatedForecaster,
    HorizonConformalCalibrator,
    tune_heating_gate,
)
from thermanexus.control.forecast_tcn import LoadForecasterTCN, train_tcn_forecaster
from thermanexus.control.forecast_xgboost import (
    LoadForecasterXGBoost,
    build_xgb_features,
    train_xgboost_forecaster,
)

_LAZY_MPC = {"MPCController", "MPCState", "MPCStepResult"}
_LAZY_POLICY = {"MPCPolicy", "train_mpc_policy"}
_LAZY_PROJECTION = {"project_to_feasible"}


def __getattr__(name: str) -> Any:
    """Lazy-load optimization-backed control symbols on first access."""
    if name in _LAZY_MPC:
        from thermanexus.control import mpc

        value = getattr(mpc, name)
    elif name in _LAZY_POLICY:
        from thermanexus.control import train

        value = getattr(train, name)
    elif name in _LAZY_PROJECTION:
        from thermanexus.control import projection

        value = getattr(projection, name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


__all__ = [
    "EnsembleLoadForecaster",
    "MeanEnsembleForecaster",
    "ConformalCalibratedForecaster",
    "ForecastMetrics",
    "LoadForecasterTCN",
    "LoadForecasterTFT",
    "LoadForecasterXGBoost",
    "HeatingGateConfig",
    "HeatingGatedForecaster",
    "HorizonConformalCalibrator",
    "MPCController",
    "MPCPolicy",
    "MPCState",
    "MPCStepResult",
    "PersistenceForecaster",
    "QuantileForecast",
    "SeasonalNaiveForecaster",
    "build_xgb_features",
    "evaluate_forecast",
    "optimize_ensemble_weight",
    "optimize_horizon_group_weights",
    "project_to_feasible",
    "quantile_pinball_loss",
    "train_mpc_policy",
    "train_tcn_forecaster",
    "train_tft",
    "train_xgboost_forecaster",
    "tune_heating_gate",
]
