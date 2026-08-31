"""Weather station mapping for composer cities.

Maps a city (name + lon/lat) to the nearest xauat weather station and
loads climate data (monthly normals, typical year, outdoor design params).

Usage::

    >>> from composer.weather_mapper import find_station
    >>> w = find_station("西安", 108.94, 34.26)
    >>> assert w.station_id > 0
    >>> assert len(w.monthly_normals.temperature_day_avg) == 12
"""

import json
import math
import sqlite3
from pathlib import Path
from typing import Any

from composer.types import MonthlyNormals, OutdoorDesignParams, TypicalYearHourly, WeatherProfile

# =============================================================================
# City name normalisation
# =============================================================================

_CITY_SUFFIXES: tuple[str, ...] = (
    "自治州",
    "地区",
    "市",
    "县",
    "区",
    "盟",
)

# =============================================================================
# Wind speed bin midpoints (m/s) for 8-bin annual wind frequency matrix.
# The xauat wind_json encodes 8 speed bins (list1–list8) across 16 cardinal
# directions (N, NNE, NE, ENE, E, ESE, SE, SSE, S, SSW, SW, WSW, W, WNW, NW, NNW).
# Bin midpoints follow Chinese meteorological convention (GB/T 35227-2017).
# =============================================================================

_WIND_BIN_MIDPOINTS: list[float] = [1.0, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0, 15.0]

# =============================================================================
# City → Province mapping
# =============================================================================
# Subset covering all prefecture-level cities used by demography.py.
# Keys are bare names (no administrative suffix); values are province names
# as they appear in the xauat stations table.
# =============================================================================

_CITY_PROVINCE: dict[str, str] = {
    # ---- 北京市 (municipality) ----
    "北京": "北京",
    # ---- 天津市 (municipality) ----
    "天津": "天津",
    # ---- 河北省 (11 cities) ----
    "石家庄": "河北", "唐山": "河北", "秦皇岛": "河北", "邯郸": "河北",
    "邢台": "河北", "保定": "河北", "张家口": "河北", "承德": "河北",
    "沧州": "河北", "廊坊": "河北", "衡水": "河北",
    # ---- 山西省 (11 cities) ----
    "太原": "山西", "大同": "山西", "阳泉": "山西", "长治": "山西",
    "晋城": "山西", "朔州": "山西", "晋中": "山西", "运城": "山西",
    "忻州": "山西", "临汾": "山西", "吕梁": "山西",
    # ---- 内蒙古自治区 (9 cities + 3 leagues) ----
    "呼和浩特": "内蒙古", "包头": "内蒙古", "乌海": "内蒙古", "赤峰": "内蒙古",
    "通辽": "内蒙古", "鄂尔多斯": "内蒙古", "呼伦贝尔": "内蒙古",
    "巴彦淖尔": "内蒙古", "乌兰察布": "内蒙古",
    "兴安": "内蒙古", "锡林郭勒": "内蒙古", "阿拉善": "内蒙古",
    # ---- 辽宁省 (14 cities) ----
    "沈阳": "辽宁", "大连": "辽宁", "鞍山": "辽宁", "抚顺": "辽宁",
    "本溪": "辽宁", "丹东": "辽宁", "锦州": "辽宁", "营口": "辽宁",
    "阜新": "辽宁", "辽阳": "辽宁", "盘锦": "辽宁", "铁岭": "辽宁",
    "朝阳": "辽宁", "葫芦岛": "辽宁",
    # ---- 吉林省 (8 cities + 1 autonomous prefecture) ----
    "长春": "吉林", "吉林": "吉林", "四平": "吉林", "辽源": "吉林",
    "通化": "吉林", "白山": "吉林", "松原": "吉林", "白城": "吉林",
    "延边朝鲜族": "吉林",
    # ---- 黑龙江省 (12 cities + 1 prefecture) ----
    "哈尔滨": "黑龙江", "齐齐哈尔": "黑龙江", "鸡西": "黑龙江",
    "鹤岗": "黑龙江", "双鸭山": "黑龙江", "大庆": "黑龙江",
    "伊春": "黑龙江", "佳木斯": "黑龙江", "七台河": "黑龙江",
    "牡丹江": "黑龙江", "黑河": "黑龙江", "绥化": "黑龙江",
    "大兴安岭": "黑龙江",
    # ---- 上海市 (municipality) ----
    "上海": "上海",
    # ---- 江苏省 (13 cities) ----
    "南京": "江苏", "无锡": "江苏", "徐州": "江苏", "常州": "江苏",
    "苏州": "江苏", "南通": "江苏", "连云港": "江苏", "淮安": "江苏",
    "盐城": "江苏", "扬州": "江苏", "镇江": "江苏", "泰州": "江苏",
    "宿迁": "江苏",
    # ---- 浙江省 (11 cities) ----
    "杭州": "浙江", "宁波": "浙江", "温州": "浙江", "嘉兴": "浙江",
    "湖州": "浙江", "绍兴": "浙江", "金华": "浙江", "衢州": "浙江",
    "舟山": "浙江", "台州": "浙江", "丽水": "浙江",
    # ---- 安徽省 (16 cities) ----
    "合肥": "安徽", "芜湖": "安徽", "蚌埠": "安徽", "淮南": "安徽",
    "马鞍山": "安徽", "淮北": "安徽", "铜陵": "安徽", "安庆": "安徽",
    "黄山": "安徽", "滁州": "安徽", "阜阳": "安徽", "宿州": "安徽",
    "六安": "安徽", "亳州": "安徽", "池州": "安徽", "宣城": "安徽",
    # ---- 福建省 (9 cities) ----
    "福州": "福建", "厦门": "福建", "莆田": "福建", "三明": "福建",
    "泉州": "福建", "漳州": "福建", "南平": "福建", "龙岩": "福建",
    "宁德": "福建",
    # ---- 江西省 (11 cities) ----
    "南昌": "江西", "景德镇": "江西", "萍乡": "江西", "九江": "江西",
    "新余": "江西", "鹰潭": "江西", "赣州": "江西", "吉安": "江西",
    "宜春": "江西", "抚州": "江西", "上饶": "江西",
    # ---- 山东省 (16 cities) ----
    "济南": "山东", "青岛": "山东", "淄博": "山东", "枣庄": "山东",
    "东营": "山东", "烟台": "山东", "潍坊": "山东", "济宁": "山东",
    "泰安": "山东", "威海": "山东", "日照": "山东", "临沂": "山东",
    "德州": "山东", "聊城": "山东", "滨州": "山东", "菏泽": "山东",
    "莱芜": "山东",
    # ---- 河南省 (17 cities + 1 sub-city) ----
    "郑州": "河南", "开封": "河南", "洛阳": "河南", "平顶山": "河南",
    "安阳": "河南", "鹤壁": "河南", "新乡": "河南", "焦作": "河南",
    "濮阳": "河南", "许昌": "河南", "漯河": "河南", "三门峡": "河南",
    "南阳": "河南", "商丘": "河南", "信阳": "河南", "周口": "河南",
    "驻马店": "河南", "济源": "河南",
    # ---- 湖北省 (12 cities + 1 autonomous prefecture + 3 sub-cities) ----
    "武汉": "湖北", "黄石": "湖北", "十堰": "湖北", "宜昌": "湖北",
    "襄阳": "湖北", "鄂州": "湖北", "荆门": "湖北", "孝感": "湖北",
    "荆州": "湖北", "黄冈": "湖北", "咸宁": "湖北", "随州": "湖北",
    "恩施土家族苗族": "湖北", "仙桃": "湖北", "潜江": "湖北", "天门": "湖北",
    # ---- 湖南省 (13 cities + 1 autonomous prefecture) ----
    "长沙": "湖南", "株洲": "湖南", "湘潭": "湖南", "衡阳": "湖南",
    "邵阳": "湖南", "岳阳": "湖南", "常德": "湖南", "张家界": "湖南",
    "益阳": "湖南", "郴州": "湖南", "永州": "湖南", "怀化": "湖南",
    "娄底": "湖南", "湘西土家族苗族": "湖南",
    # ---- 广东省 (21 cities) ----
    "广州": "广东", "韶关": "广东", "深圳": "广东", "珠海": "广东",
    "汕头": "广东", "佛山": "广东", "江门": "广东", "湛江": "广东",
    "茂名": "广东", "肇庆": "广东", "惠州": "广东", "梅州": "广东",
    "汕尾": "广东", "河源": "广东", "阳江": "广东", "清远": "广东",
    "东莞": "广东", "中山": "广东", "潮州": "广东", "揭阳": "广东",
    "云浮": "广东",
    # ---- 广西壮族自治区 (14 cities) ----
    "南宁": "广西", "柳州": "广西", "桂林": "广西", "梧州": "广西",
    "北海": "广西", "防城港": "广西", "钦州": "广西", "贵港": "广西",
    "玉林": "广西", "百色": "广西", "贺州": "广西", "河池": "广西",
    "来宾": "广西", "崇左": "广西",
    # ---- 海南省 (4 cities) ----
    "海口": "海南", "三亚": "海南", "三沙": "海南", "儋州": "海南",
    # ---- 重庆市 (municipality) ----
    "重庆": "重庆",
    # ---- 四川省 (18 cities + 3 autonomous prefectures) ----
    "成都": "四川", "自贡": "四川", "攀枝花": "四川", "泸州": "四川",
    "德阳": "四川", "绵阳": "四川", "广元": "四川", "遂宁": "四川",
    "内江": "四川", "乐山": "四川", "南充": "四川", "眉山": "四川",
    "宜宾": "四川", "广安": "四川", "达州": "四川", "雅安": "四川",
    "巴中": "四川", "资阳": "四川",
    "阿坝藏族羌族": "四川", "甘孜藏族": "四川", "凉山彝族": "四川",
    # ---- 贵州省 (6 cities + 3 autonomous prefectures) ----
    "贵阳": "贵州", "六盘水": "贵州", "遵义": "贵州", "安顺": "贵州",
    "毕节": "贵州", "铜仁": "贵州",
    "黔西南布依族苗族": "贵州", "黔东南苗族侗族": "贵州", "黔南布依族苗族": "贵州",
    # ---- 云南省 (8 cities + 8 autonomous prefectures) ----
    "昆明": "云南", "曲靖": "云南", "玉溪": "云南", "保山": "云南",
    "昭通": "云南", "丽江": "云南", "普洱": "云南", "临沧": "云南",
    "楚雄彝族": "云南", "红河哈尼族彝族": "云南", "文山壮族苗族": "云南",
    "西双版纳傣族": "云南", "大理白族": "云南", "德宏傣族景颇族": "云南",
    "怒江傈僳族": "云南", "迪庆藏族": "云南",
    # ---- 西藏自治区 (6 cities + 1 prefecture) ----
    "拉萨": "西藏", "日喀则": "西藏", "昌都": "西藏", "林芝": "西藏",
    "山南": "西藏", "那曲": "西藏", "阿里": "西藏",
    # ---- 陕西省 (10 cities) ----
    "西安": "陕西", "铜川": "陕西", "宝鸡": "陕西", "咸阳": "陕西",
    "渭南": "陕西", "延安": "陕西", "汉中": "陕西", "榆林": "陕西",
    "安康": "陕西", "商洛": "陕西",
    # ---- 甘肃省 (12 cities + 2 autonomous prefectures) ----
    "兰州": "甘肃", "嘉峪关": "甘肃", "金昌": "甘肃", "白银": "甘肃",
    "天水": "甘肃", "武威": "甘肃", "张掖": "甘肃", "平凉": "甘肃",
    "酒泉": "甘肃", "庆阳": "甘肃", "定西": "甘肃", "陇南": "甘肃",
    "临夏回族": "甘肃", "甘南藏族": "甘肃",
    # ---- 青海省 (2 cities + 6 autonomous prefectures) ----
    "西宁": "青海", "海东": "青海",
    "海北藏族": "青海", "黄南藏族": "青海", "海南藏族": "青海",
    "果洛藏族": "青海", "玉树藏族": "青海", "海西蒙古族藏族": "青海",
    # ---- 宁夏回族自治区 (5 cities) ----
    "银川": "宁夏", "石嘴山": "宁夏", "吴忠": "宁夏", "固原": "宁夏",
    "中卫": "宁夏",
    # ---- 新疆维吾尔自治区 (4 cities + 5 autonomous prefectures + 5 prefectures) ----
    "乌鲁木齐": "新疆", "克拉玛依": "新疆", "吐鲁番": "新疆", "哈密": "新疆",
    "昌吉回族": "新疆", "博尔塔拉蒙古": "新疆", "巴音郭楞蒙古": "新疆",
    "克孜勒苏柯尔克孜": "新疆", "伊犁哈萨克": "新疆",
    "塔城": "新疆", "阿勒泰": "新疆", "阿克苏": "新疆",
    "喀什": "新疆", "和田": "新疆",
    "直辖县级": "新疆",
    # ---- County-level cities that appear as "市" in the DB ----
    "个旧": "云南", "开远": "云南", "弥勒": "云南", "蒙自": "云南",
    "同仁": "青海", "东方": "海南",
}


# =============================================================================
# Haversine distance
# =============================================================================


def _haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Compute great-circle distance [km] between two (lon, lat) points.

    Uses the standard haversine formula with Earth radius 6371 km.
    No external dependencies required.
    """
    r_earth = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r_earth * c


# =============================================================================
# City name normalisation
# =============================================================================


def _normalise_city_name(raw: str) -> str:
    """Strip administrative suffixes and whitespace from a city name.

    Parameters
    ----------
    raw : str
        Raw city name, e.g. ``"西安市"``, ``"大理白族自治州"``.

    Returns
    -------
    str
        Bare name, e.g. ``"西安"``, ``"大理白族"``.
    """
    name = raw.strip()
    for suffix in _CITY_SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            name = name[: -len(suffix)]
            break
    return name


def _strip_station_parenthetical(city: str) -> str:
    """Strip parenthetical qualifier from a station city name.

    E.g. ``"西安（泾河）"`` → ``"西安"``, ``"北京"`` → ``"北京"``.
    """
    for sep in ("（", "("):
        idx = city.find(sep)
        if idx > 0:
            return city[:idx].strip()
    return city.strip()


# =============================================================================
# JSON blob parsers
# =============================================================================


def _parse_monthly(json_str: str) -> MonthlyNormals:
    """Parse xauat ``monthly_json`` into a ``MonthlyNormals`` model.

    Parameters
    ----------
    json_str : str
        Raw JSON string from ``stations.monthly_json``.

    Returns
    -------
    MonthlyNormals
    """
    data = json.loads(json_str)
    temperature = data.get("temperature", {})
    humidity = data.get("humidity", {})
    solar = data.get("solar", {})

    def _get_list(parent: dict[str, Any], key: str, default_len: int = 12) -> list[float]:
        vals = parent.get(key, [])
        if isinstance(vals, list) and len(vals) == default_len:
            return list(vals)
        return [0.0] * default_len

    temperature_day_avg = _get_list(temperature, "dayAvgMonthAvgList")
    temperature_day_max = _get_list(temperature, "dayMaxMonthAvgList")
    temperature_day_min = _get_list(temperature, "dayMinMonthAvgList")
    humidity_avg = _get_list(humidity, "dayAvgMonthAvgList")
    solar_daily_sum = _get_list(solar, "daySumList")

    # Wind speed is not available in monthly_json; computed separately from
    # the annual wind frequency matrix (wind_json).  Fill with zeros here
    # — the caller should overlay _compute_wind_speed_avg if desired.
    wind_speed_avg: list[float] = [0.0] * 12

    return MonthlyNormals(
        temperature_day_avg=temperature_day_avg,
        temperature_day_max=temperature_day_max,
        temperature_day_min=temperature_day_min,
        humidity_avg=humidity_avg,
        solar_daily_sum=solar_daily_sum,
        wind_speed_avg=wind_speed_avg,
    )


def _parse_typical_year(json_str: str | None) -> TypicalYearHourly | None:
    """Parse xauat ``typical_year_json`` into a ``TypicalYearHourly`` model.

    Parameters
    ----------
    json_str : str or None
        Raw JSON string from ``stations.typical_year_json``, or ``None``
        if the station lacks typical-year data (32 stations).

    Returns
    -------
    TypicalYearHourly or None
        ``None`` when *json_str* is ``None`` or parsing fails.
    """
    if json_str is None:
        return None

    try:
        data = json.loads(json_str)
    except (json.JSONDecodeError, TypeError):
        return None

    try:
        results = data.get("typicalList", {}).get("result", [])
        if not results:
            return None

        # The 7 result entries are positional:
        #   0: dryTem, 1: sunRad, 2: PointTem, 3: dirRad,
        #   4: scatterRad, 5: dryTemMax, 6: dryTemMin
        def _get(idx: int, key: str) -> list[float]:
            if idx < len(results) and key in results[idx]:
                return list(results[idx][key])
            return [0.0] * 288

        return TypicalYearHourly(
            dry_bulb_temperature=_get(0, "dryTem"),
            solar_radiation=_get(1, "sunRad"),
            dew_point_temperature=_get(2, "PointTem"),
            direct_radiation=_get(3, "dirRad"),
            scattered_radiation=_get(4, "scatterRad"),
            dry_bulb_temperature_max=_get(5, "dryTemMax"),
            dry_bulb_temperature_min=_get(6, "dryTemMin"),
        )
    except (KeyError, IndexError, TypeError):
        return None


def _parse_outdoor(json_str: str) -> OutdoorDesignParams:
    """Parse xauat ``outdoor_json`` into an ``OutdoorDesignParams`` model.

    Extracts the two mandatory fields (winter heating and air-conditioning
    design temperatures) and preserves all remaining ~40 parameters in
    ``extra``.

    Parameters
    ----------
    json_str : str
        Raw JSON string from ``stations.outdoor_json``.

    Returns
    -------
    OutdoorDesignParams
    """
    data = json.loads(json_str)
    ocp = data.get("ocpMulgrpcInfo") or {}

    temper_win_air_ct_48h = float(ocp.get("temperWinAirCt48Hours", 0.0))
    temper_win_air_ct_24h = float(ocp.get("temperWinAirCt24Hours", 0.0))

    # Preserve all remaining outdoor design parameters in extra.
    # Filter out stationId and the two mandatory fields already extracted.
    extra = {
        k: v
        for k, v in ocp.items()
        if k not in ("stationId", "temperWinAirCt48Hours", "temperWinAirCt24Hours")
    }

    return OutdoorDesignParams(
        temper_win_air_ct_48h=temper_win_air_ct_48h,
        temper_win_air_ct_24h=temper_win_air_ct_24h,
        extra=extra,
    )


# =============================================================================
# Wind speed computation from wind frequency matrix
# =============================================================================


def _compute_wind_speed_avg(wind_json_str: str) -> list[float]:
    """Compute annual mean wind speed [m/s] from xauat wind frequency matrix.

    The wind_json encodes 8 speed bins (list1–list8) across 16 directions
    as frequency percentages.  Returns a list of 12 identical values
    (annual average repeated for each month).

    Parameters
    ----------
    wind_json_str : str
        Raw JSON string from ``stations.wind_json``.

    Returns
    -------
    list[float]
        Twelve identical annual-average wind speed values [m/s].
    """
    try:
        data = json.loads(wind_json_str)
    except (json.JSONDecodeError, TypeError):
        return [0.0] * 12

    total_weight = 0.0
    weighted_sum = 0.0

    for bin_idx in range(1, 9):
        bin_key = f"list{bin_idx}"
        freqs = data.get(bin_key, [])
        if not isinstance(freqs, list):
            continue
        bin_midpoint = _WIND_BIN_MIDPOINTS[bin_idx - 1]
        for val in freqs:
            try:
                freq = float(val)
            except (ValueError, TypeError):
                continue
            total_weight += freq
            weighted_sum += freq * bin_midpoint

    avg_speed = weighted_sum / total_weight if total_weight > 0 else 0.0

    return [avg_speed] * 12


# =============================================================================
# Database validation
# =============================================================================


def _is_valid_db(db_path: str) -> bool:
    """Check whether *db_path* is a real SQLite database (not an LFS stub).

    A valid SQLite file is at least 100 bytes (the header).  LFS stub
    files are typically 132 bytes (the pointer file).
    """
    path = Path(db_path)
    if not path.exists():
        return False
    if not path.is_file():
        return False
    file_size = path.stat().st_size
    if file_size < 512:  # SQLite header is 100 bytes; be generous
        return False
    # Quick check: SQLite magic header
    try:
        with open(db_path, "rb") as f:
            header = f.read(16)
        return header == b"SQLite format 3\x00"
    except OSError:
        return False


# =============================================================================
# Province resolution
# =============================================================================


def _resolve_province(city_bare: str) -> str | None:
    """Look up the province for a bare city name."""
    return _CITY_PROVINCE.get(city_bare)


def _row_has_outdoor(row: sqlite3.Row) -> bool:
    """Check whether a ``stations`` row has valid outdoor design data.

    Returns ``False`` when ``ocpMulgrpcInfo`` is JSON-null (the most common
    incomplete-data pattern in the xauat database).
    """
    outdoor_json = row["outdoor_json"]
    if not outdoor_json:
        return False
    # Quick string check: if ocpMulgrpcInfo is immediately followed by `:null`,
    # the outdoor design parameters are missing.
    return '"ocpMulgrpcInfo":null' not in outdoor_json.replace(" ", "")


def _has_outdoor_data(profile: WeatherProfile) -> bool:
    """Check whether *profile* has valid (non-null) outdoor design data.

    A station whose ``outdoor_json`` has ``ocpMulgrpcInfo: null`` will have
    ``temper_win_air_ct_48h == 0.0`` and ``extra == {}``.  We treat such
    stations as having incomplete data.
    """
    return (
        profile.outdoor_design.temper_win_air_ct_48h != 0.0
        or profile.outdoor_design.temper_win_air_ct_24h != 0.0
        or len(profile.outdoor_design.extra) > 0
    )


# =============================================================================
# Find station
# =============================================================================


def find_station(
    city: str,
    lon: float,
    lat: float,
    db_path: str = "data/processed/buildingdata-xauat.db",
) -> WeatherProfile:
    """Find the nearest xauat weather station for a city.

    Steps (in order):
    1. Normalise city name — strip "市" "县" "区" etc.
    2. Exact (or near-exact) match on normalised name in ``stations.city``
       → nearest by haversine distance.
    3. Same-province stations within 200 km → nearest.
    4. Nation-wide sweep → nearest regardless of distance.

    Parameters
    ----------
    city : str
        City name, e.g. ``"西安"`` or ``"西安市"``.
    lon : float
        City centre longitude [degrees].
    lat : float
        City centre latitude [degrees].
    db_path : str
        Path to ``buildingdata-xauat.db``.

    Returns
    -------
    WeatherProfile
        Climate profile with station metadata, monthly normals, typical-year
        hourly data (may be ``None`` for 32 stations), and outdoor design
        parameters.

    Raises
    ------
    FileNotFoundError
        If *db_path* does not exist or is not a valid SQLite database.
    RuntimeError
        If no station can be found (should not happen with 1045 stations).
    """
    if not _is_valid_db(db_path):
        raise FileNotFoundError(
            f"xauat database not found or is an LFS stub: {db_path}"
        )

    city_bare = _normalise_city_name(city)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        # -----------------------------------------------------------------
        # Step 1–2: exact-ish match on normalised city name
        # -----------------------------------------------------------------
        station = _match_by_city_name(cursor, city_bare, lon, lat)
        if station is not None and _has_outdoor_data(station):
            return station
        # If name match found but outdoor data is missing, keep it as
        # fallback and continue searching for a station with complete data.
        name_match_fallback = station

        # -----------------------------------------------------------------
        # Step 3: same-province stations within 200 km
        # -----------------------------------------------------------------
        province = _resolve_province(city_bare)
        if province is not None:
            station = _match_by_province_and_distance(
                cursor, province, lon, lat, max_dist_km=200.0, display_city=city_bare,
            )
            if station is not None and _has_outdoor_data(station):
                return station
            if station is not None and name_match_fallback is None:
                name_match_fallback = station

        # -----------------------------------------------------------------
        # Step 4: nation-wide nearest
        # -----------------------------------------------------------------
        cursor.execute(
            """SELECT station_id, city, province, longitude, latitude, altitude_m,
                      climate_zone, monthly_json, wind_json, typical_year_json,
                      outdoor_json
               FROM stations"""
        )
        best: sqlite3.Row | None = None
        best_dist = float("inf")

        for row in cursor:
            d = _haversine_km(lon, lat, row["longitude"], row["latitude"])
            if d < best_dist:
                best_dist = d
                best = row

        if best is not None:
            return _row_to_weather_profile(city_bare, best, best_dist)

        # Last resort: use the name-matched fallback even with bad outdoor data
        if name_match_fallback is not None:
            return name_match_fallback

        raise RuntimeError(f"No station found for city '{city_bare}'")

    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _match_by_city_name(
    cursor: sqlite3.Cursor,
    city_bare: str,
    lon: float,
    lat: float,
) -> WeatherProfile | None:
    """Try to match *city_bare* against the ``stations.city`` column.

    Attempts, in order:
    1. Exact match on normalised name.
    2. Exact match on normalised name after stripping parenthetical from
       the station city.
    3. LIKE match: station city starts with the normalised name.

    If multiple stations match, returns the nearest by haversine distance.
    """
    # Collect candidates using a simple scan with normalisation.
    # Strategy: fetch all stations, filter in Python — the table has only
    # 1045 rows so this is fast enough.
    cursor.execute(
        """SELECT station_id, city, province, longitude, latitude, altitude_m,
                  climate_zone, monthly_json, wind_json, typical_year_json,
                  outdoor_json
           FROM stations"""
    )

    candidates: list[tuple[sqlite3.Row, float]] = []

    for row in cursor:
        station_city = row["city"].strip()
        station_city_bare = _strip_station_parenthetical(station_city)

        # Exact or near-exact match on normalised name
        is_exact = station_city == city_bare or station_city_bare == city_bare
        is_prefix = station_city.startswith(city_bare) or station_city_bare.startswith(
            city_bare
        )
        if is_exact or is_prefix:
            d = _haversine_km(lon, lat, row["longitude"], row["latitude"])
            candidates.append((row, d))

    if not candidates:
        return None

    # Prefer stations with valid outdoor design data, then by distance.
    # A station with null ocpMulgrpcInfo has temperWinAirCt48Hours=0.0
    # which is incorrect for any Chinese city (even Hainan needs ~8°C).
    def _sort_key(item: tuple[sqlite3.Row, float]) -> tuple[int, float]:
        row, dist = item
        has_outdoor = _row_has_outdoor(row)
        return (0 if has_outdoor else 1, dist)

    candidates.sort(key=_sort_key)
    best_row, best_dist = candidates[0]
    return _row_to_weather_profile(city_bare, best_row, best_dist)


def _match_by_province_and_distance(
    cursor: sqlite3.Cursor,
    province: str,
    lon: float,
    lat: float,
    max_dist_km: float = 200.0,
    display_city: str = "",
) -> WeatherProfile | None:
    """Find the nearest station in *province* within *max_dist_km*.

    *display_city* is used as the ``city`` field in the returned
    ``WeatherProfile`` (it should be the original user query, not the
    station's internal city name).
    """
    cursor.execute(
        """SELECT station_id, city, province, longitude, latitude, altitude_m,
                  climate_zone, monthly_json, wind_json, typical_year_json,
                  outdoor_json
           FROM stations
           WHERE province = ?""",
        (province,),
    )

    best: sqlite3.Row | None = None
    best_dist = float("inf")
    best_has_outdoor = False

    for row in cursor:
        d = _haversine_km(lon, lat, row["longitude"], row["latitude"])
        if d > max_dist_km:
            continue
        has_outdoor = _row_has_outdoor(row)
        # Prefer stations with outdoor data; among same quality, prefer nearer.
        if has_outdoor and not best_has_outdoor:
            best_dist = d
            best = row
            best_has_outdoor = True
        elif has_outdoor == best_has_outdoor and d < best_dist:
            best_dist = d
            best = row

    if best is None:
        return None

    city_label = display_city if display_city else best["city"].strip()
    return _row_to_weather_profile(city_label, best, best_dist)


def _row_to_weather_profile(
    city: str,
    row: sqlite3.Row,
    distance_km: float,
) -> WeatherProfile:
    """Convert a ``stations`` row into a ``WeatherProfile``.

    Parameters
    ----------
    city : str
        Display name for the city (may differ from the station's own city column).
    row : sqlite3.Row
        Database row with all station columns.
    distance_km : float
        Haversine distance from the query point to the station [km].
    """
    monthly_normals = _parse_monthly(row["monthly_json"])

    # Overlay wind speed from wind frequency matrix
    try:
        wind_speed = _compute_wind_speed_avg(row["wind_json"])
        monthly_normals = MonthlyNormals(
            temperature_day_avg=monthly_normals.temperature_day_avg,
            temperature_day_max=monthly_normals.temperature_day_max,
            temperature_day_min=monthly_normals.temperature_day_min,
            humidity_avg=monthly_normals.humidity_avg,
            solar_daily_sum=monthly_normals.solar_daily_sum,
            wind_speed_avg=wind_speed,
        )
    except (json.JSONDecodeError, TypeError, KeyError):
        pass  # Keep the zero-filled wind_speed_avg from _parse_monthly

    typical_year_288h = _parse_typical_year(row["typical_year_json"])
    outdoor_design = _parse_outdoor(row["outdoor_json"])

    return WeatherProfile(
        city=_normalise_city_name(city),
        station_id=row["station_id"],
        station_name=row["city"].strip(),
        distance_km=round(distance_km, 2),
        climate_zone=row["climate_zone"] or "",
        monthly_normals=monthly_normals,
        typical_year_288h=typical_year_288h,
        outdoor_design=outdoor_design,
    )
