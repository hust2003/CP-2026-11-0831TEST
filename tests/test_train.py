"""thermanexus.control.train 的测试 — ResMLP MPC 策略网络。"""

import pytest


class TestMPCPolicy:
    """MPCPolicy — ResMLP inference for MPC NN mode."""

    def test_onnx_load_failure_is_graceful(self):
        """Loading a nonexistent ONNX file should raise FileNotFoundError."""
        from thermanexus.control.train import MPCPolicy

        with pytest.raises(FileNotFoundError):
            MPCPolicy("nonexistent_policy.onnx")

    def test_predict_output_is_dict(self):
        """predict() should return a dispatch dict."""
        from thermanexus.control.train import MPCPolicy

        try:
            policy = MPCPolicy("models/mpc_policy.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available for integration test")

        state = {
            "T_indoor": [20.0, 19.5, 21.0],
            "soc": [5.0, 3.0],
            "T_out_recent": [2.0] * 72,
        }
        result = policy.predict(state)
        assert isinstance(result, dict)

    def test_predict_output_shape_matches_sources_and_zones(self):
        """Output dispatch dict should have expected source/zone structure."""
        from thermanexus.control.train import MPCPolicy

        try:
            policy = MPCPolicy("models/mpc_policy.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available")

        state = {
            "T_indoor": [20.0, 20.0],
            "soc": [5.0],
            "T_out_recent": [2.0] * 72,
        }
        result = policy.predict(state)
        for src_id, zones in result.items():
            assert isinstance(src_id, str)
            assert isinstance(zones, dict)
            for _, val in zones.items():
                assert isinstance(val, float)

    def test_class_exists_and_signature(self):
        """Verify MPCPolicy class exists with correct method signatures."""
        import inspect

        from thermanexus.control.train import MPCPolicy

        sig = inspect.signature(MPCPolicy.__init__)
        params = list(sig.parameters.keys())
        assert "self" in params
        assert "onnx_path" in params

        sig = inspect.signature(MPCPolicy.predict)
        params = list(sig.parameters.keys())
        assert "self" in params
        assert "state" in params

    def test_predict_with_zero_state(self):
        """Zero-filled state should produce non-negative dispatch."""
        from thermanexus.control.train import MPCPolicy

        try:
            policy = MPCPolicy("models/mpc_policy.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available")

        state = {
            "T_indoor": [0.0, 0.0],
            "soc": [0.0],
            "T_out_recent": [0.0] * 72,
        }
        result = policy.predict(state)
        for _, zones in result.items():
            for _, val in zones.items():
                assert val >= -1e-6


class TestTrainMPCPolicy:
    """train_mpc_policy() — offline ResMLP training."""

    def test_function_exists_and_has_signature(self):
        """train_mpc_policy should be importable with correct parameters."""
        import inspect

        from thermanexus.control.train import train_mpc_policy
        sig = inspect.signature(train_mpc_policy)
        params = list(sig.parameters.keys())
        assert "config" in params
        assert "n_samples" in params
        assert "output_path" in params
        assert "epochs" in params

    def test_defaults_from_yaml(self):
        """n_samples/epochs 未显式传时应取 training.yaml 的 resmlp 值。"""
        from thermanexus.control.train import _resolve_mpc_defaults

        cfg = {"resmlp": {"max_epochs": 500, "synthetic": {"n_samples": 10000}}}
        assert _resolve_mpc_defaults(None, None, cfg["resmlp"]) == (10000, 500)
        assert _resolve_mpc_defaults(50, 1, cfg["resmlp"]) == (50, 1)


def test_control_package_re_exports_policy():
    """MPCPolicy should be importable from thermanexus.control."""
    from thermanexus.control import MPCPolicy

    assert MPCPolicy is not None
