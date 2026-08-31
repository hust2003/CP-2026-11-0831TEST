"""thermanexus.data.calibration — 1R1C 参数最小二乘标定的测试。"""
import numpy as np
import pytest

from thermanexus.data.calibration import calibrate_building_params
from thermanexus.physics.building import Building1R1C, BuildingParams


class TestCalibrateBuildingParams:
    @pytest.fixture
    def prior(self):
        return BuildingParams(
            floor_area_m2=100.0,
            envelope_area_m2=250.0,
            volume_m3=300.0,
            U_wall_W_per_m2K=1.0,
            ach_total=0.5,
            shgc=0.6,
            window_to_wall_ratio=0.2,
            internal_gains_W_per_m2=5.0,
            T_indoor_setpoint=20.0,
        )

    @pytest.fixture
    def synthetic_data(self, prior):
        """Generate synthetic data with a known loss scaling factor.

        Uses a cold temperature range and moderate solar to ensure enough
        positive-demand hours for the 72h minimum and good LS conditioning.
        """
        # True building has 80 % of the prior envelope losses.
        # Only the combined loss coefficient is identifiable from steady-state
        # heating data, so U_wall and ach both deviate by the same factor.
        scale = 0.8
        true_U = prior.U_wall_W_per_m2K * scale
        true_ach = prior.ach_total * scale
        true_params = BuildingParams(
            **{**vars(prior), "U_wall_W_per_m2K": true_U, "ach_total": true_ach}
        )
        bld = Building1R1C(true_params)

        n = 500  # hours — cold-season sample
        rng = np.random.default_rng(123)
        T_out = rng.uniform(-20.0, 10.0, size=n)
        I_solar = rng.uniform(0.0, 300.0, size=n)
        Q_measured = np.array([
            bld.net_heat_demand(float(T_out[t]), float(I_solar[t]))
            for t in range(n)
        ])
        # Add small measurement noise
        Q_measured += rng.normal(0, 0.5, size=n)
        return T_out, I_solar, np.maximum(Q_measured, 0.0), scale

    def test_calibration_converges_to_truth(self, prior, synthetic_data):
        T_out, I_solar, Q_measured, true_scale = synthetic_data
        calibrated = calibrate_building_params(
            T_out=T_out, I_solar=I_solar, Q_measured=Q_measured, prior=prior,
        )
        # Calibrated multiplier k recovers both U and ach from data
        expected_U = prior.U_wall_W_per_m2K * true_scale
        expected_ach = prior.ach_total * true_scale
        assert calibrated.U_wall_W_per_m2K == pytest.approx(expected_U, rel=0.10)
        assert calibrated.ach_total == pytest.approx(expected_ach, rel=0.10)

    def test_preserves_non_calibrated_params(self, prior, synthetic_data):
        T_out, I_solar, Q_measured, _ = synthetic_data
        calibrated = calibrate_building_params(
            T_out=T_out, I_solar=I_solar, Q_measured=Q_measured, prior=prior,
        )
        # Non-calibrated params should match prior
        assert calibrated.floor_area_m2 == prior.floor_area_m2
        assert calibrated.shgc == prior.shgc
        assert calibrated.window_to_wall_ratio == prior.window_to_wall_ratio
        assert calibrated.internal_gains_W_per_m2 == prior.internal_gains_W_per_m2
        # U_wall and ach are scaled by the same factor from prior
        scale_U = calibrated.U_wall_W_per_m2K / prior.U_wall_W_per_m2K
        scale_ach = calibrated.ach_total / prior.ach_total
        assert scale_U == pytest.approx(scale_ach, rel=1e-6)

    def test_insufficient_data_raises(self, prior):
        """Less than 72h of data should raise ValueError."""
        n = 50
        T_out = np.random.uniform(-10, 15, size=n)
        I_solar = np.random.uniform(0, 500, size=n)
        Q_measured = np.random.uniform(0, 100, size=n)
        with pytest.raises(ValueError, match="insufficient data"):
            calibrate_building_params(
                T_out=T_out, I_solar=I_solar, Q_measured=Q_measured, prior=prior,
            )

    def test_insufficient_temp_variation_raises(self, prior):
        """Delta T < 10 deg C should raise ValueError."""
        n = 100
        T_out = np.full(n, 5.0)  # constant temp — no variation
        I_solar = np.random.uniform(0, 500, size=n)
        Q_measured = np.random.uniform(0, 100, size=n)
        with pytest.raises(ValueError, match="temperature variation"):
            calibrate_building_params(
                T_out=T_out, I_solar=I_solar, Q_measured=Q_measured, prior=prior,
            )

    def test_nan_in_measured_raises(self, prior):
        n = 100
        T_out = np.random.uniform(-10, 15, size=n)
        I_solar = np.random.uniform(0, 500, size=n)
        Q_measured = np.random.uniform(0, 100, size=n)
        Q_measured[50] = np.nan
        with pytest.raises(ValueError, match="NaN"):
            calibrate_building_params(
                T_out=T_out, I_solar=I_solar, Q_measured=Q_measured, prior=prior,
            )
