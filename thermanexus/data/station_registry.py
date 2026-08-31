"""气象站 ID → (lat, lon) 注册表。

Composer 输出的每个城市 meta.json 都带有 ``station_id``（WMO 编号），
但气象坐标并不嵌入 scenario JSON。 本模块提供 ``station_to_latlon()``，
从静态注册表（``data/resources/station_coords.json``，由 xauat 气象站
数据库导出）把 ``station_id`` 解析为 ``(lat, lon)``，供 API 气象管线使用。

``data/`` 允许依赖 ``contracts/`` + 外部数据文件——本模块零内部依赖，
仅读一个 JSON 注册表，符合 ``data/`` 依赖规则。

References
----------
- xauat ``stations`` 表：station_id / latitude / longitude / city / province
"""

from __future__ import annotations

import json
from pathlib import Path

DEFAULT_REGISTRY_PATH = Path("data/resources/station_coords.json")


def load_station_coords(
    path: str | Path = DEFAULT_REGISTRY_PATH,
) -> dict[int, tuple[float, float]]:
    """读取静态气象站坐标注册表。

    Parameters
    ----------
    path : str or Path
        注册表 JSON 路径。键为 ``station_id``（str），值为
        ``[lat, lon]``。

    Returns
    -------
    dict[int, tuple[float, float]]
        ``station_id → (lat, lon)`` 映射。文件缺失时返回空 dict，
        调用方需自行降级。
    """
    p = Path(path)
    if not p.exists():
        return {}
    raw = json.loads(p.read_text(encoding="utf-8"))
    return {int(sid): (float(v[0]), float(v[1])) for sid, v in raw.items()}


def station_to_latlon(
    station_id: int | None,
    path: str | Path = DEFAULT_REGISTRY_PATH,
) -> tuple[float, float] | None:
    """把 ``station_id`` 解析为 ``(lat, lon)``。

    Parameters
    ----------
    station_id : int or None
        气象站 WMO 编号。``None`` 直接返回 ``None``。
    path : str or Path
        注册表路径。

    Returns
    -------
    tuple[float, float] or None
        ``(lat, lat)``。找不到 / ``station_id`` 为 ``None`` 返回 ``None``。
    """
    if station_id is None:
        return None
    coords = load_station_coords(path)
    return coords.get(int(station_id))


def resolve_weather_coords(
    station_id: int | None,
    center_lat: float | None = None,
    center_lon: float | None = None,
    path: str | Path = DEFAULT_REGISTRY_PATH,
) -> tuple[float, float]:
    """Resolve weather coordinates with a明确的优先级链。

    优先级: 显式城市中心坐标 > station_id 注册表 > 北京兜底。

    Virtual cities emit ``station_id=0`` (not a real WMO id) but carry
    an explicit ``(center_lat, center_lon)`` from the composer config —
    this function consumes those coordinates before falling back to the
    station registry, so virtual cities get their configured weather
    instead of Beijing's.

    Parameters
    ----------
    station_id : int or None
        WMO/CMA weather-station ID.  Resolved via the static registry
        when no explicit center is given.
    center_lat, center_lon : float or None
        Explicit city-center coordinates (from composer ``meta.json``).
        When both are present, they take precedence over ``station_id``.
    path : str or Path
        Registry JSON path.

    Returns
    -------
    tuple[float, float]
        ``(lat, lon)`` for weather loading.  Falls back to Beijing
        ``(40.0, 116.0)`` only when neither source resolves.
    """
    if center_lat is not None and center_lon is not None:
        return (center_lat, center_lon)
    resolved = station_to_latlon(station_id, path=path)
    if resolved is not None:
        return resolved
    return (40.0, 116.0)
