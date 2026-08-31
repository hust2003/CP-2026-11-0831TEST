"""ResMLP training smoke test — synthetic data → train → ONNX → inference."""

import os
import tempfile


class TestTrainResMLP:
    """train_mpc_policy() — full training pipeline smoke test."""

    def test_training_runs_and_produces_onnx(self):
        """train_mpc_policy should run and produce a valid ONNX file."""
        from unittest.mock import MagicMock

        from thermanexus.control.train import train_mpc_policy

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_resmlp.onnx")
            config = MagicMock()
            config.technologies.sources = {"src_1": None, "src_2": None}
            config.spatial.zones = [MagicMock(id="z1"), MagicMock(id="z2")]

            train_mpc_policy(config, n_samples=200, output_path=output_path, epochs=1)

            assert os.path.exists(output_path), "ONNX file not created"
            assert os.path.getsize(output_path) > 1000, "ONNX file too small"

    def test_onnx_can_be_loaded_by_inference_class(self):
        """Exported ONNX should be loadable by MPCPolicy."""
        from unittest.mock import MagicMock

        from thermanexus.control.train import MPCPolicy, train_mpc_policy

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_resmlp.onnx")
            config = MagicMock()
            config.technologies.sources = {"src_1": None}
            config.spatial.zones = [MagicMock(id="z1")]
            train_mpc_policy(config, n_samples=100, output_path=output_path, epochs=1)

            policy = MPCPolicy(output_path)
            state = {
                "T_indoor": [20.0],
                "soc": [5.0],
                "T_out_recent": [2.0] * 72,
            }
            result = policy.predict(state)
            assert isinstance(result, dict)
            assert len(result) > 0


class TestTrainResMLPDomain:
    """train_mpc_policy(states=, actions=) — BC 域内化路径（LP rollout 数据）。"""

    def test_training_with_custom_states_actions(self):
        """显式 (state, action) 数组 → 训练并导出；metadata 的 source/zone 顺序
        与 config 一致（MPCPolicy.predict 解包顺序契约）。"""
        from unittest.mock import MagicMock

        import numpy as np

        from thermanexus.control.train import MPCPolicy, train_mpc_policy

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_resmlp_bc.onnx")
            rng = np.random.default_rng(3)
            states = rng.standard_normal((300, 80)).astype(np.float32)
            actions = rng.uniform(0, 40, (300, 16)).astype(np.float32)
            config = MagicMock()
            config.technologies.sources = {
                "coal_chp": None,
                "gas_boiler": None,
                "air_source_hp": None,
                "biomass_boiler": None,
            }
            config.spatial.zones = [
                MagicMock(id="0"),
                MagicMock(id="1"),
                MagicMock(id="2"),
                MagicMock(id="3"),
            ]
            history = train_mpc_policy(
                config, output_path=output_path, epochs=1,
                states=states, actions=actions,
            )
            assert os.path.exists(output_path), "ONNX file not created"
            assert "train_loss" in history and "val_loss" in history

            policy = MPCPolicy(output_path)
            assert policy.source_ids == [
                "coal_chp", "gas_boiler", "air_source_hp", "biomass_boiler",
            ]
            assert policy.zone_ids == ["0", "1", "2", "3"]
            state = {
                "T_indoor": [20.0] * 4,
                "soc": [0.5, 0.5],
                "T_out_recent": [5.0] * 72,
            }
            result = policy.predict(state)
            assert set(result) == {
                "coal_chp", "gas_boiler", "air_source_hp", "biomass_boiler",
            }
            assert all(v >= 0.0 for zones in result.values() for v in zones.values())

    def test_custom_data_dimension_mismatch_raises(self):
        """states/actions 行数不一致 → ValueError（显式失败，不静默）。"""
        from unittest.mock import MagicMock

        import numpy as np
        import pytest

        from thermanexus.control.train import train_mpc_policy

        config = MagicMock()
        config.technologies.sources = {"src_1": None}
        config.spatial.zones = [MagicMock(id="z1")]
        with pytest.raises(ValueError, match="n_samples"):
            train_mpc_policy(
                config,
                output_path="/tmp/never_written.onnx",
                epochs=1,
                states=np.zeros((10, 80), dtype=np.float32),
                actions=np.zeros((9, 4), dtype=np.float32),
            )
