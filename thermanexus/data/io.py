"""外部数据 I/O —— CSV/Parquet 读取 + SCADA 清洗与校验。

纯 I/O 与数据清洗模块——零 thermanexus 内部依赖。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

# =============================================================================
# 文件读取（原 loader.py）
# =============================================================================


def load_scada_csv(path: str) -> pd.DataFrame:
    """Load SCADA data from CSV file.

    Expects comma-separated values with a header row.  Timestamp columns
    are parsed automatically via ``pd.read_csv(parse_dates=True)``.

    Parameters
    ----------
    path : str
        Absolute or relative path to the CSV file.

    Returns
    -------
    pd.DataFrame
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    return pd.read_csv(p, parse_dates=True)


def load_scada_parquet(path: str) -> pd.DataFrame:
    """Load SCADA data from Parquet file.

    Parameters
    ----------
    path : str
        Absolute or relative path to the Parquet file.

    Returns
    -------
    pd.DataFrame
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    return pd.read_parquet(p)


# =============================================================================
# 数据清洗与校验（原 preprocessing.py）
# =============================================================================


def clean_scada_data(df: pd.DataFrame) -> pd.DataFrame:
    """Clean SCADA data: deduplicate, interpolate NaN, clip 3σ outliers.

    Steps (in order):
    1. Drop duplicate rows.
    2. Sort by timestamp if a timestamp column exists.
    3. Linear interpolation for missing values in numeric columns.
    4. Clip values outside [mean - 3σ, mean + 3σ] per numeric column.

    Parameters
    ----------
    df : pd.DataFrame
        Raw SCADA data.

    Returns
    -------
    pd.DataFrame
        Cleaned data with same columns.
    """
    cleaned = df.copy()

    # 1. Deduplicate
    cleaned = cleaned.drop_duplicates()

    # 2. Sort by timestamp if present
    ts_cols = [c for c in cleaned.columns if "time" in c.lower()]
    if ts_cols:
        cleaned = cleaned.sort_values(ts_cols[0]).reset_index(drop=True)

    # 3. Interpolate NaN in numeric columns
    numeric_cols = cleaned.select_dtypes(include=[np.number]).columns
    for col in numeric_cols:
        if cleaned[col].isna().any():
            cleaned[col] = cleaned[col].interpolate(
                method="linear", limit_direction="both"
            )

    # 4. 3σ outlier clipping per numeric column
    for col in numeric_cols:
        mean = cleaned[col].mean()
        std = cleaned[col].std()
        if std > 0:
            lo = mean - 3.0 * std
            hi = mean + 3.0 * std
            cleaned[col] = cleaned[col].clip(lower=lo, upper=hi)

    return cleaned


def validate_scada_schema(
    df: pd.DataFrame, expected_columns: list[str]
) -> list[str]:
    """Validate SCADA DataFrame schema.

    Checks:
    1. All expected columns are present.
    2. Numeric columns (not named 'timestamp' or containing 'time') have
       numeric dtypes.
    3. Heat load columns (containing 'load' or 'demand') are non-negative.

    Parameters
    ----------
    df : pd.DataFrame
        SCADA data to validate.
    expected_columns : list[str]
        Column names required in the DataFrame.

    Returns
    -------
    list[str]
        Error messages.  Empty list → validation passed.
    """
    errors: list[str] = []

    # Column presence
    existing = set(df.columns)
    for col in expected_columns:
        if col not in existing:
            errors.append(f"Missing column: {col!r}")

    # Numeric dtype check for non-timestamp columns
    for col in existing:
        if "time" in col.lower():
            continue
        if col not in expected_columns:
            continue
        if df[col].dtype.kind not in "fiub":
            errors.append(
                f"Column {col!r} has non-numeric dtype: {df[col].dtype}"
            )

    # Heat load non-negative
    for col in existing:
        if (
            ("load" in col.lower() or "demand" in col.lower())
            and df[col].dtype.kind in "fi"
            and (df[col] < 0).any()
        ):
            errors.append(f"Column {col!r} contains negative values")

    return errors
