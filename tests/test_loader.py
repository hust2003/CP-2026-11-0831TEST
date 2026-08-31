"""thermanexus.data.io 的测试 — CSV/Parquet I/O。"""
import os
import tempfile

import pandas as pd
import pytest

from thermanexus.data.io import load_scada_csv, load_scada_parquet


class TestLoadScadaCsv:
    @pytest.fixture
    def csv_path(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False) as f:
            f.write("timestamp,T_out,heat_load_MW\n")
            f.write("2026-01-01 00:00,-5.0,120.0\n")
            f.write("2026-01-01 01:00,-6.0,125.0\n")
            f.write("2026-01-01 02:00,-5.5,122.0\n")
            path = f.name
        yield path
        os.unlink(path)

    def test_load_returns_dataframe(self, csv_path):
        df = load_scada_csv(csv_path)
        assert isinstance(df, pd.DataFrame)
        assert len(df) == 3

    def test_load_columns_match(self, csv_path):
        df = load_scada_csv(csv_path)
        assert list(df.columns) == ["timestamp", "T_out", "heat_load_MW"]

    def test_load_numeric_types(self, csv_path):
        df = load_scada_csv(csv_path)
        assert df["heat_load_MW"].dtype.kind in "fi"

    def test_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            load_scada_csv("/nonexistent/path.csv")


class TestLoadScadaParquet:
    @pytest.fixture
    def parquet_path(self):
        df = pd.DataFrame({
            "timestamp": pd.date_range("2026-01-01", periods=5, freq="h"),
            "T_out": [-5.0, -5.5, -6.0, -4.5, -4.0],
            "heat_load_MW": [120.0, 122.0, 125.0, 118.0, 115.0],
        })
        with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as f:
            df.to_parquet(f.name)
            path = f.name
        yield path
        os.unlink(path)

    def test_load_returns_dataframe(self, parquet_path):
        df = load_scada_parquet(parquet_path)
        assert isinstance(df, pd.DataFrame)
        assert len(df) == 5

    def test_load_preserves_dtypes(self, parquet_path):
        df = load_scada_parquet(parquet_path)
        assert df["heat_load_MW"].dtype.kind in "fi"
