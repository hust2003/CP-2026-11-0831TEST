"""thermanexus.data.io 的测试 — SCADA 清洗与验证。"""
import numpy as np
import pandas as pd
import pytest

from thermanexus.data.io import clean_scada_data, validate_scada_schema


class TestCleanScadaData:
    @pytest.fixture
    def dirty_df(self):
        # 24 rows: enough normal data so 500 MW is clearly >3σ from the bulk mean.
        rng = np.random.default_rng(42)
        base_load = rng.normal(120.0, 3.0, 24).tolist()
        base_load[5] = 500.0  # deliberate outlier
        t_out = rng.normal(-5.0, 0.5, 24).tolist()
        t_out[2] = np.nan  # deliberate NaN
        return pd.DataFrame({
            "timestamp": pd.date_range("2026-01-01", periods=24, freq="h"),
            "T_out": t_out,
            "heat_load_MW": base_load,
        })

    def test_removes_duplicates(self):
        df = pd.DataFrame({
            "timestamp": [
                "2026-01-01 00:00", "2026-01-01 01:00",
                "2026-01-01 00:00",  # duplicate
            ],
            "T_out": [-5.0, -6.0, -5.0],
            "heat_load_MW": [120.0, 125.0, 120.0],
        })
        cleaned = clean_scada_data(df)
        assert len(cleaned) <= 3
        assert cleaned.duplicated().sum() == 0

    def test_fills_nan_by_interpolation(self, dirty_df):
        cleaned = clean_scada_data(dirty_df)
        numeric_cols = cleaned.select_dtypes(include=[np.number]).columns
        for col in numeric_cols:
            assert not cleaned[col].isna().any(), f"NaN found in {col}"

    def test_clips_outliers(self, dirty_df):
        """3σ clipping: the raw outlier should be reduced."""
        cleaned = clean_scada_data(dirty_df)
        # The 500 MW outlier must be clipped downwards
        assert cleaned["heat_load_MW"].max() < dirty_df["heat_load_MW"].max()
        # All values must lie within the bounds computed from the pre-clip data
        col = "heat_load_MW"
        raw = dirty_df[col].dropna()
        raw_mean = raw.mean()
        raw_std = raw.std()
        lo = raw_mean - 3.0 * raw_std
        hi = raw_mean + 3.0 * raw_std
        assert cleaned[col].min() >= lo
        assert cleaned[col].max() <= hi

    def test_preserves_row_count(self, dirty_df):
        cleaned = clean_scada_data(dirty_df)
        assert len(cleaned) == len(dirty_df)

    def test_empty_dataframe(self):
        df = pd.DataFrame({"timestamp": [], "T_out": [], "heat_load_MW": []})
        cleaned = clean_scada_data(df)
        assert len(cleaned) == 0


class TestValidateScadaSchema:
    @pytest.fixture
    def valid_df(self):
        return pd.DataFrame({
            "timestamp": pd.date_range("2026-01-01", periods=3, freq="h"),
            "T_out": [-5.0, -6.0, -4.0],
            "heat_load_MW": [120.0, 125.0, 118.0],
        })

    def test_all_columns_present(self, valid_df):
        errors = validate_scada_schema(
            valid_df, expected_columns=["timestamp", "T_out", "heat_load_MW"]
        )
        assert len(errors) == 0

    def test_missing_column(self, valid_df):
        errors = validate_scada_schema(
            valid_df,
            expected_columns=["timestamp", "T_out", "heat_load_MW", "flow_rate"],
        )
        assert len(errors) > 0
        assert any("flow_rate" in e.lower() for e in errors)

    def test_negative_heat_load(self, valid_df):
        df = valid_df.copy()
        df.loc[0, "heat_load_MW"] = -10.0
        errors = validate_scada_schema(
            df, expected_columns=["timestamp", "T_out", "heat_load_MW"]
        )
        assert len(errors) > 0

    def test_non_numeric_numeric_column(self):
        df = pd.DataFrame({
            "timestamp": pd.date_range("2026-01-01", periods=2, freq="h"),
            "T_out": ["cold", "very cold"],
            "heat_load_MW": [120.0, 125.0],
        })
        errors = validate_scada_schema(
            df, expected_columns=["timestamp", "T_out", "heat_load_MW"]
        )
        assert len(errors) > 0
