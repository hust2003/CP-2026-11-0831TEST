"""Tests for training config loading — YAML → dict."""


class TestLoadTrainingCfg:
    """_load_training_cfg() — load and validate training.yaml."""

    def test_load_returns_dict(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        assert isinstance(cfg, dict)

    def test_has_tft_and_resmlp_sections(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        assert "tft" in cfg
        assert "resmlp" in cfg

    def test_tft_hyperparameters_present(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        tft = cfg["tft"]
        assert tft["hidden_dim"] == 256
        assert tft["attention_heads"] == 4
        assert tft["learning_rate"] == 0.001
        assert tft["batch_size"] == 256
        assert tft["quantiles"] == [0.1, 0.5, 0.9]

    def test_resmlp_hyperparameters_present(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        resmlp = cfg["resmlp"]
        assert resmlp["hidden_dim"] == 512
        assert resmlp["n_residual_blocks"] == 5
        assert resmlp["lambda_balance"] == 1.0
        assert resmlp["lambda_soc"] == 0.5

    def test_synthetic_data_params_present(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        assert cfg["tft"]["synthetic"]["n_timesteps"] == 3648
        assert cfg["resmlp"]["synthetic"]["n_samples"] == 10000

    def test_seed_present(self):
        from thermanexus.control.forecast import _load_training_cfg

        cfg = _load_training_cfg()
        assert "seed" in cfg
        assert isinstance(cfg["seed"], int)
