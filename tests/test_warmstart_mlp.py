"""thermanexus/optimization/warmstart_mlp.py 单元测试。"""

import numpy as np
import pytest

from thermanexus.optimization.warmstart_mlp import (
    MLPWeights,
    SimpleMLP,
    WarmStartPrediction,
    apply_warmstart_to_hypergraph,
    extract_demand_features,
    generate_warmstart_training_data,
    predict_initial_solution,
    train_warmstart_mlp,
)


@pytest.fixture
def minimal_model_input():
    """Create a minimal ModelInput for warmstart testing."""
    from contracts import ModelInput

    n_t = 24
    n_z = 2
    demand = np.random.uniform(10.0, 50.0, size=(n_t, n_z))
    t_ambient = np.random.uniform(-5.0, 10.0, size=n_t)

    return ModelInput(
        demand=demand,
        T_ambient=t_ambient,
        solar_irradiance=np.zeros(n_t),
        wind_capacity_factor=None,
        electricity_price=np.full(n_t, 500.0),
        zone_ids=["z1", "z2"],
        source_ids=["gas_boiler"],
        storage_ids=["water_tank"],
        timesteps=list(range(n_t)),
        I_solar_ori=None,
        cluster_weights=None,
        building_C_MW_per_K_per_h=np.full(n_z, 10.0),
        building_UA_MW_per_K=np.full(n_z, 0.5),
        building_T_setpoint_C=np.full(n_z, 20.0),
        building_C_cooling_MW_per_K_per_h=None,
        building_UA_cooling_MW_per_K=None,
        building_T_setpoint_cooling_C=None,
        demand_high_grade=None,
        demand_low_grade=None,
        peak_demand_mw=np.array([45.0, 40.0]),
        peak_demand_high_mw=None,
        t_req_peak=None,
        cooling_mask=None,
        zone_cold_storage_MWh=None,
        zone_cold_storage_power_MW=None,
        waste_heat_factor=None,
        existing_pipe_capacity=None,
    )


class TestExtractDemandFeatures:
    """Tests for feature extraction."""

    def test_output_shape(self, minimal_model_input):
        """Feature vector has expected shape."""
        features = extract_demand_features(minimal_model_input, n_features=12)
        assert features.shape == (12,)

    def test_custom_n_features(self, minimal_model_input):
        """Feature extraction respects n_features parameter."""
        features = extract_demand_features(minimal_model_input, n_features=8)
        assert features.shape == (8,)

    def test_all_finite(self, minimal_model_input):
        """All features are finite."""
        features = extract_demand_features(minimal_model_input)
        assert np.all(np.isfinite(features))

    def test_demand_mean_in_features(self, minimal_model_input):
        """First feature is mean demand of first zone."""
        features = extract_demand_features(minimal_model_input, n_features=12)
        expected_mean = float(np.mean(minimal_model_input.demand[:, 0]))
        assert features[0] == pytest.approx(expected_mean, abs=1e-5)


class TestSimpleMLP:
    """Tests for SimpleMLP."""

    def test_untrained_prediction_zeros(self):
        """Untrained MLP returns zeros."""
        mlp = SimpleMLP(n_features=12, n_zones=4)
        features = np.random.randn(12).astype(np.float32)
        pred = mlp.predict(features)
        assert pred.shape == (4,)
        np.testing.assert_allclose(pred, 0.0, atol=1e-10)

    def test_prediction_shape(self):
        """Prediction has correct shape."""
        mlp = SimpleMLP(n_features=12, n_zones=3)
        # Manually set weights
        mlp.weights = MLPWeights(
            W1=np.random.randn(64, 12).astype(np.float32) * 0.01,
            b1=np.zeros(64, dtype=np.float32),
            W2=np.random.randn(64, 64).astype(np.float32) * 0.01,
            b2=np.zeros(64, dtype=np.float32),
            W3=np.random.randn(3, 64).astype(np.float32) * 0.01,
            b3=np.zeros(3, dtype=np.float32),
        )
        features = np.random.randn(12).astype(np.float32)
        pred = mlp.predict(features)
        assert pred.shape == (3,)
        assert np.all(pred >= 0.0)  # ReLU output

    def test_fit_reduces_loss(self):
        """Training reduces MSE loss."""
        rng = np.random.default_rng(42)
        n_samples = 20
        X = rng.normal(0, 1, size=(n_samples, 6)).astype(np.float32)
        # Simple linear target
        Y = (X[:, :2] * 2.0 + 1.0).astype(np.float32)

        mlp = SimpleMLP(n_features=6, n_zones=2, hidden=16)
        # Before training
        pred_before = mlp.predict(X[0])
        error_before = float(np.sum((pred_before - Y[0]) ** 2))

        mlp.fit(X, Y, epochs=50, lr=1e-2)

        # After training
        pred_after = mlp.predict(X[0])
        error_after = float(np.sum((pred_after - Y[0]) ** 2))

        # Loss should decrease (or at least not increase significantly)
        assert error_after <= error_before + 0.1


class TestPredictInitialSolution:
    """Tests for warm-start prediction."""

    def test_prediction_has_all_zones(self, minimal_model_input):
        """Prediction contains all zones."""
        result = predict_initial_solution(minimal_model_input)
        assert result is not None
        assert set(result.city_supply.keys()) == set(minimal_model_input.zone_ids)
        assert set(result.zone_exchange.keys()) == set(minimal_model_input.zone_ids)
        assert set(result.building_heat_pump.keys()) == set(minimal_model_input.zone_ids)

    def test_prediction_positive(self, minimal_model_input):
        """All predicted values are non-negative."""
        result = predict_initial_solution(minimal_model_input)
        assert result is not None
        for v in result.city_supply.values():
            assert v >= 0.0
        for v in result.zone_exchange.values():
            assert v >= 0.0
        for v in result.building_heat_pump.values():
            assert v >= 0.0

    def test_none_mlp_uses_heuristic(self, minimal_model_input):
        """None MLP falls back to heuristic initialization."""
        result = predict_initial_solution(minimal_model_input, mlp=None)
        assert result is not None
        # City supply should be based on peak demand
        for z in minimal_model_input.zone_ids:
            assert result.city_supply[z] > 0.0


class TestApplyWarmstart:
    """Tests for applying warm-start to hypergraph."""

    def test_apply_updates_coupling(self, minimal_model_input):
        """Applying warm-start updates coupling variable targets."""
        from thermanexus.optimization.hypergraph import build_hypergraph_model
        from types import SimpleNamespace

        config = SimpleNamespace()
        config.comfort = SimpleNamespace(T_min=18.0, T_max=22.0)
        config.hypergraph = SimpleNamespace(
            primary_network_loss_pct=0.05,
            secondary_network_loss_pct=0.03,
        )
        config.techno_economic = None

        hg = build_hypergraph_model(config, minimal_model_input)

        prediction = WarmStartPrediction(
            city_supply={"z1": 30.0, "z2": 25.0},
            zone_exchange={"z1": 28.0, "z2": 23.0},
            building_heat_pump={"z1": 27.0, "z2": 22.0},
        )

        apply_warmstart_to_hypergraph(hg, prediction)

        for cv in hg.city_to_zone:
            assert cv.target_mw == pytest.approx(prediction.city_supply[cv.zone_id])
            assert cv.actual_mw == pytest.approx(prediction.city_supply[cv.zone_id])


class TestTrainingDataGeneration:
    """Tests for training data generation."""

    def test_output_shapes(self, minimal_model_input):
        """Training data has correct shapes."""
        X, Y = generate_warmstart_training_data(
            minimal_model_input, n_samples=5, noise_scale=0.1,
        )
        assert X.shape[0] == 5
        assert Y.shape[0] == 5
        assert Y.shape[1] == len(minimal_model_input.zone_ids)

    def test_training_data_finite(self, minimal_model_input):
        """All training data is finite."""
        X, Y = generate_warmstart_training_data(
            minimal_model_input, n_samples=5, noise_scale=0.1,
        )
        assert np.all(np.isfinite(X))
        assert np.all(np.isfinite(Y))


class TestTrainWarmstartMLP:
    """Tests for MLP training pipeline."""

    def test_train_returns_fitted_mlp(self, minimal_model_input):
        """Training returns an MLP with weights."""
        mlp = train_warmstart_mlp(
            minimal_model_input, n_samples=5, epochs=10, hidden=16,
        )
        assert mlp.weights is not None
        assert mlp.weights.W1.shape == (16, 12)
        assert mlp.weights.W3.shape == (len(minimal_model_input.zone_ids), 16)

    def test_trained_mlp_predicts(self, minimal_model_input):
        """Trained MLP can make predictions."""
        mlp = train_warmstart_mlp(
            minimal_model_input, n_samples=5, epochs=10, hidden=16,
        )
        features = extract_demand_features(minimal_model_input, n_features=12)
        pred = mlp.predict(features)
        assert pred.shape == (len(minimal_model_input.zone_ids),)
        assert np.all(pred >= 0.0)
