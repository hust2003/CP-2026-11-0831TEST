"""气象预报数据格式（NWP / oracle 未来窗口）。

与 ``contracts.boundary.WeatherProfile``（已知全量气象）区分：本类型是
未来窗口预报形态，供 MPC/TFT 消费（spec 2026-08-11）。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class WeatherForecast(BaseModel):
    """Future hourly weather forecast (NWP or oracle) consumed by MPC/TFT.

    ``horizon_start`` is the season-relative hour index (absolute clock,
    aligned with ModelInput timeline); ``T_ambient`` is the forecast for
    hours [horizon_start, horizon_start + len(T_ambient)).
    """

    horizon_start: int = Field(description="Season hour index of forecast start [h]")
    # 显式 alias：to_camel 会把 T_ambient → tAmbient、GHI → ghi（首字母缩写
    # 被小写化），与前端类型 TAmbient/GHI 不一致——必须显式覆盖（boundary.py 同款先例）。
    T_ambient: list[float] = Field(
        alias="TAmbient", description="Hourly outdoor dry-bulb temperature forecast [°C]"
    )
    GHI: list[float] = Field(
        alias="GHI", default_factory=list, description="Forecast GHI [W/m²], optional"
    )
    wind_speed: list[float] = Field(
        default_factory=list, description="Forecast wind speed [m/s], optional"
    )
    source: Literal["nwp", "oracle", "synthetic"] = "oracle"

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
