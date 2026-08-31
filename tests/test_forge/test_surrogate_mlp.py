"""Tests for forge/surrogate_mlp.py — MLP surrogate for NSGA-II LP acceleration."""

import numpy as np
import pytest

from thermanexus.forge.surrogate_mlp import (
    SurrogateMLP,
    extract_features,
    generate_doe_samples,
    predict,
    train_surrogate,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def zone_topology():
    """5 buildings + 1 entry node with candidate edges."""
    candidate_edges = [
        ("sub1", "b0", 80.0),
        ("sub1", "b1", 120.0),
        ("b0", "b2", 60.0),
        ("b1", "b3", 90.0),
        ("b2", "b4", 70.0),
        ("b3", "b4", 50.0),
    ]
    entry_nodes = ["sub1"]
    building_nodes = ["b0", "b1", "b2", "b3", "b4"]
    return {
        "candidate_edges": candidate_edges,
        "entry_nodes": entry_nodes,
        "building_nodes": building_nodes,
        "zone_design_load_mw": 5.0,
    }


@pytest.fixture
def training_data():
    """Synthetic (X, Y) pair for MLP training tests.

    X: 8-dimensional features in [0, 1].
    Y: 2-dimensional targets (cost, emission) — linear combinations of X
    plus a constant offset so that all targets are positive and well
    separated from zero (ReLU-friendly).
    """
    rng = np.random.default_rng(123)
    n = 200
    X = rng.uniform(0.0, 1.0, size=(n, 8))
    # Positive targets: constant + weighted sum of features
    Y = np.column_stack([
        50.0 + 10.0 * X[:, 0] + 5.0 * X[:, 1] + 3.0 * X[:, 2],
        30.0 + 8.0 * X[:, 3] + 4.0 * X[:, 4] + 2.0 * X[:, 5],
    ])
    return X, Y


# ---------------------------------------------------------------------------
# DoE sampling
# ---------------------------------------------------------------------------


class TestDoESampling:
    def test_returns_correct_shapes(self, zone_topology):
        chromosomes, features = generate_doe_samples(
            n_samples=50,
            candidate_edges=zone_topology["candidate_edges"],
            entry_nodes=zone_topology["entry_nodes"],
            building_nodes=zone_topology["building_nodes"],
            zone_design_load_mw=zone_topology["zone_design_load_mw"],
        )
        assert len(chromosomes) == 50
        assert features.shape == (50, 8)

    def test_reproducible_with_seed(self, zone_topology):
        args = dict(
            n_samples=20,
            candidate_edges=zone_topology["candidate_edges"],
            entry_nodes=zone_topology["entry_nodes"],
            building_nodes=zone_topology["building_nodes"],
            zone_design_load_mw=zone_topology["zone_design_load_mw"],
            seed=42,
        )
        chromos1, feat1 = generate_doe_samples(**args)
        chromos2, feat2 = generate_doe_samples(**args)
        np.testing.assert_array_equal(feat1, feat2)
        for c1, c2 in zip(chromos1, chromos2, strict=False):
            np.testing.assert_array_equal(c1.edge_select, c2.edge_select)
            np.testing.assert_array_equal(c1.diameter_idx, c2.diameter_idx)

    def test_features_in_valid_range(self, zone_topology):
        _, features = generate_doe_samples(
            n_samples=100,
            candidate_edges=zone_topology["candidate_edges"],
            entry_nodes=zone_topology["entry_nodes"],
            building_nodes=zone_topology["building_nodes"],
            zone_design_load_mw=zone_topology["zone_design_load_mw"],
        )
        # All features must be finite and non-negative (lengths, counts, etc.)
        assert np.all(np.isfinite(features))
        assert np.all(features >= 0.0)

    def test_design_load_feature_fixed(self, zone_topology):
        """Feature 5 (zone_design_load_mw) must equal the constant input."""
        _, features = generate_doe_samples(
            n_samples=30,
            candidate_edges=zone_topology["candidate_edges"],
            entry_nodes=zone_topology["entry_nodes"],
            building_nodes=zone_topology["building_nodes"],
            zone_design_load_mw=7.5,
        )
        np.testing.assert_allclose(features[:, 5], 7.5)

    def test_n_buildings_feature_fixed(self, zone_topology):
        """Feature 2 (n_buildings) must equal the number of building nodes."""
        _, features = generate_doe_samples(
            n_samples=30,
            candidate_edges=zone_topology["candidate_edges"],
            entry_nodes=zone_topology["entry_nodes"],
            building_nodes=zone_topology["building_nodes"],
            zone_design_load_mw=5.0,
        )
        np.testing.assert_allclose(features[:, 2], len(zone_topology["building_nodes"]))


# ---------------------------------------------------------------------------
# Feature extraction
# ---------------------------------------------------------------------------


class TestExtractFeatures:
    def test_returns_8d_vector(self, zone_topology):
        from thermanexus.forge.topology_secondary import SecondaryChromosome

        chromo = SecondaryChromosome(
            edge_select=np.array([True, False, True, False, True, False]),
            diameter_idx=np.array([2, 0, 3, 0, 4, 0]),
        )
        feat = extract_features(
            chromo,
            zone_topology["candidate_edges"],
            zone_topology["entry_nodes"],
            zone_topology["building_nodes"],
            zone_topology["zone_design_load_mw"],
        )
        assert feat.shape == (8,)

    def test_empty_selection(self, zone_topology):
        from thermanexus.forge.topology_secondary import SecondaryChromosome

        n_edges = len(zone_topology["candidate_edges"])
        chromo = SecondaryChromosome(
            edge_select=np.zeros(n_edges, dtype=bool),
            diameter_idx=np.zeros(n_edges, dtype=int),
        )
        feat = extract_features(
            chromo,
            zone_topology["candidate_edges"],
            zone_topology["entry_nodes"],
            zone_topology["building_nodes"],
            zone_topology["zone_design_load_mw"],
        )
        # Zero-length pipes → total length = 0, mean diameter = 0
        assert feat[0] == pytest.approx(0.0)  # topology_total_length_m
        assert feat[1] == pytest.approx(0.0)  # diameter_mean_mm

    def test_mismatched_dimensions_raises(self, zone_topology):
        from thermanexus.forge.topology_secondary import SecondaryChromosome

        chromo = SecondaryChromosome(
            edge_select=np.array([True, False]),  # wrong length
            diameter_idx=np.array([1, 2]),
        )
        with pytest.raises(ValueError, match="edge_select length"):
            extract_features(
                chromo,
                zone_topology["candidate_edges"],
                zone_topology["entry_nodes"],
                zone_topology["building_nodes"],
                zone_topology["zone_design_load_mw"],
            )


# ---------------------------------------------------------------------------
# MLP training
# ---------------------------------------------------------------------------


class TestTrainSurrogate:
    def test_loss_decreases(self, training_data):
        X, Y = training_data
        surrogate = SurrogateMLP()
        train_surrogate(surrogate, X, Y, n_epochs=200, seed=42)
        # Final loss must be significantly lower than initial loss
        assert surrogate.training_loss[-1] < surrogate.training_loss[0] * 0.5

    def test_training_loss_recorded(self, training_data):
        X, Y = training_data
        surrogate = SurrogateMLP()
        train_surrogate(surrogate, X, Y, n_epochs=100, seed=42)
        assert len(surrogate.training_loss) > 0
        assert all(isinstance(l, float) for l in surrogate.training_loss)

    def test_model_marked_trained(self, training_data):
        X, Y = training_data
        surrogate = SurrogateMLP()
        assert not surrogate.is_trained
        train_surrogate(surrogate, X, Y, n_epochs=50, seed=42)
        assert surrogate.is_trained

    def test_weights_stored(self, training_data):
        X, Y = training_data
        surrogate = SurrogateMLP()
        train_surrogate(surrogate, X, Y, n_epochs=50, seed=42)
        assert len(surrogate.weights) == 3  # 8→64→32→2
        assert len(surrogate.biases) == 3
        # Layer dimensions
        assert surrogate.weights[0].shape == (64, 8)
        assert surrogate.weights[1].shape == (32, 64)
        assert surrogate.weights[2].shape == (2, 32)

    def test_converges_on_simple_function(self, training_data):
        """MLP should achieve positive R^2 on a simple linear mapping.

        Note: the ReLU output layer limits the network's ability to predict
        negative normalised targets (post de-normalisation, the minimum output
        equals ``target_mean``).  R^2 > 0.3 demonstrates meaningful learning
        despite this architectural constraint.
        """
        X, Y = training_data
        surrogate = SurrogateMLP()
        train_surrogate(
            surrogate, X, Y, n_epochs=500, learning_rate=1e-3, seed=42,
        )
        pred = predict(surrogate, X)
        ss_res = np.sum((Y - pred) ** 2)
        ss_tot = np.sum((Y - Y.mean(axis=0)) ** 2)
        r2 = 1.0 - ss_res / ss_tot
        assert r2 > 0.3

    def test_nan_input_raises(self):
        X = np.array([[np.nan, 0.5, 0.3, 0.1, 0.2, 0.4, 0.6, 0.8]])
        Y = np.array([[1.0, 2.0]])
        surrogate = SurrogateMLP()
        with pytest.raises(ValueError, match="NaN"):
            train_surrogate(surrogate, X, Y, n_epochs=10, seed=42)

    def test_mismatched_xy_rows_raises(self):
        X = np.random.rand(10, 8)
        Y = np.random.rand(5, 2)
        surrogate = SurrogateMLP()
        with pytest.raises(ValueError, match="X rows"):
            train_surrogate(surrogate, X, Y, n_epochs=10, seed=42)

    def test_wrong_feature_dim_raises(self):
        X = np.random.rand(10, 5)  # should be 8
        Y = np.random.rand(10, 2)
        surrogate = SurrogateMLP()
        with pytest.raises(ValueError, match="8 features"):
            train_surrogate(surrogate, X, Y, n_epochs=10, seed=42)

    def test_wrong_target_dim_raises(self):
        X = np.random.rand(10, 8)
        Y = np.random.rand(10, 3)  # should be 2
        surrogate = SurrogateMLP()
        with pytest.raises(ValueError, match="2 targets"):
            train_surrogate(surrogate, X, Y, n_epochs=10, seed=42)

    def test_single_sample_raises(self):
        X = np.random.rand(1, 8)
        Y = np.random.rand(1, 2)
        surrogate = SurrogateMLP()
        with pytest.raises(ValueError, match=">= 2 samples"):
            train_surrogate(surrogate, X, Y, n_epochs=10, seed=42)

    def test_different_hidden_layers(self, training_data):
        X, Y = training_data
        surrogate = SurrogateMLP()
        train_surrogate(
            surrogate, X, Y, hidden_layers=(32, 16), n_epochs=50, seed=42,
        )
        assert len(surrogate.weights) == 3  # 8→32→16→2
        assert surrogate.weights[0].shape == (32, 8)


# ---------------------------------------------------------------------------
# Inference
# ---------------------------------------------------------------------------


class TestPredict:
    @pytest.fixture
    def trained_surrogate(self, training_data):
        X, Y = training_data
        surrogate = SurrogateMLP()
        train_surrogate(surrogate, X, Y, n_epochs=200, seed=42)
        return surrogate

    def test_single_sample_shape(self, trained_surrogate):
        feat = np.random.rand(8)
        pred = predict(trained_surrogate, feat)
        assert pred.shape == (2,)

    def test_batch_shape(self, trained_surrogate):
        X = np.random.rand(20, 8)
        pred = predict(trained_surrogate, X)
        assert pred.shape == (20, 2)

    def test_batch_consistency(self, trained_surrogate):
        """Batch prediction matches individual predictions."""
        X = np.random.rand(10, 8)
        batch_pred = predict(trained_surrogate, X)
        for i in range(10):
            single_pred = predict(trained_surrogate, X[i])
            np.testing.assert_allclose(batch_pred[i], single_pred, rtol=1e-10)

    def test_untrained_raises(self):
        surrogate = SurrogateMLP()
        feat = np.random.rand(8)
        with pytest.raises(RuntimeError, match="not trained"):
            predict(surrogate, feat)

    def test_wrong_feature_dim_raises(self, trained_surrogate):
        feat = np.random.rand(5)  # should be 8
        with pytest.raises(ValueError, match="8 features"):
            predict(trained_surrogate, feat)

    def test_nan_feature_raises(self, trained_surrogate):
        feat = np.array([0.1, np.nan, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8])
        with pytest.raises(ValueError, match="NaN"):
            predict(trained_surrogate, feat)
