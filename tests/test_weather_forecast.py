"""contracts.weather — WeatherForecast 契约类型测试。"""

import pytest
from pydantic import ValidationError

from contracts import WeatherForecast


def test_weather_forecast_camelcase_serialization() -> None:
    """T_ambient → TAmbient、GHI → GHI 显式 alias（boundary.py 同款先例）。"""
    fc = WeatherForecast(horizon_start=100, TAmbient=[-5.0, 0.0, 5.0], GHI=[100.0])
    assert fc.T_ambient == [-5.0, 0.0, 5.0]
    assert fc.GHI == [100.0]
    payload = fc.model_dump(by_alias=True)
    assert payload["TAmbient"] == [-5.0, 0.0, 5.0]
    assert payload["GHI"] == [100.0]
    assert "T_ambient" not in payload
    assert "ghi" not in payload


def test_weather_forecast_defaults() -> None:
    """source 默认 oracle；GHI/wind_speed 默认空列表。"""
    fc = WeatherForecast(horizon_start=0, TAmbient=[1.0])
    assert fc.source == "oracle"
    assert fc.GHI == []
    assert fc.wind_speed == []


def test_weather_forecast_source_enum() -> None:
    """source 只接受 nwp/oracle/synthetic；populate_by_name 下双名可构造。"""
    fc = WeatherForecast(horizon_start=0, T_ambient=[1.0, 2.0], source="nwp")
    assert fc.source == "nwp"
    with pytest.raises(ValidationError):
        WeatherForecast(horizon_start=0, TAmbient=[1.0], source="invalid")
