"""City demographics extraction from CNKI statistical database.

Reads city-level demographic and heating indicators from
``data/processed/statistical-data-cnki.db`` and returns a
``Demographics`` Pydantic model.

Usage::

    >>> from composer.demography import extract_demographics
    >>> d = extract_demographics("西安")
    >>> assert d.city == "西安"
    >>> assert d.population_total is not None
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from composer.types import Demographics

# =============================================================================
# City → Province mapping
# =============================================================================
# All 346 prefecture-level regions present in the CNKI database, organised by
# province / autonomous region / municipality.  Keys are the **bare** city name
# (no "市"/"县"/"区"/"自治州"/"地区"/"盟" suffix); values are the province name
# as it appears in the ``regions`` table.
# =============================================================================

_CITY_PROVINCE: dict[str, str] = {
    # ---- 北京市 (municipality) ----
    "北京": "北京市",
    # ---- 天津市 (municipality) ----
    "天津": "天津市",
    # ---- 河北省 (11 cities) ----
    "石家庄": "河北省",
    "唐山": "河北省",
    "秦皇岛": "河北省",
    "邯郸": "河北省",
    "邢台": "河北省",
    "保定": "河北省",
    "张家口": "河北省",
    "承德": "河北省",
    "沧州": "河北省",
    "廊坊": "河北省",
    "衡水": "河北省",
    # ---- 山西省 (11 cities) ----
    "太原": "山西省",
    "大同": "山西省",
    "阳泉": "山西省",
    "长治": "山西省",
    "晋城": "山西省",
    "朔州": "山西省",
    "晋中": "山西省",
    "运城": "山西省",
    "忻州": "山西省",
    "临汾": "山西省",
    "吕梁": "山西省",
    # ---- 内蒙古自治区 (9 cities + 3 leagues) ----
    "呼和浩特": "内蒙古自治区",
    "包头": "内蒙古自治区",
    "乌海": "内蒙古自治区",
    "赤峰": "内蒙古自治区",
    "通辽": "内蒙古自治区",
    "鄂尔多斯": "内蒙古自治区",
    "呼伦贝尔": "内蒙古自治区",
    "巴彦淖尔": "内蒙古自治区",
    "乌兰察布": "内蒙古自治区",
    "兴安": "内蒙古自治区",
    "锡林郭勒": "内蒙古自治区",
    "阿拉善": "内蒙古自治区",
    # ---- 辽宁省 (14 cities) ----
    "沈阳": "辽宁省",
    "大连": "辽宁省",
    "鞍山": "辽宁省",
    "抚顺": "辽宁省",
    "本溪": "辽宁省",
    "丹东": "辽宁省",
    "锦州": "辽宁省",
    "营口": "辽宁省",
    "阜新": "辽宁省",
    "辽阳": "辽宁省",
    "盘锦": "辽宁省",
    "铁岭": "辽宁省",
    "朝阳": "辽宁省",
    "葫芦岛": "辽宁省",
    # ---- 吉林省 (8 cities + 1 autonomous prefecture) ----
    "长春": "吉林省",
    "吉林": "吉林省",
    "四平": "吉林省",
    "辽源": "吉林省",
    "通化": "吉林省",
    "白山": "吉林省",
    "松原": "吉林省",
    "白城": "吉林省",
    "延边朝鲜族": "吉林省",
    # ---- 黑龙江省 (12 cities + 1 prefecture) ----
    "哈尔滨": "黑龙江省",
    "齐齐哈尔": "黑龙江省",
    "鸡西": "黑龙江省",
    "鹤岗": "黑龙江省",
    "双鸭山": "黑龙江省",
    "大庆": "黑龙江省",
    "伊春": "黑龙江省",
    "佳木斯": "黑龙江省",
    "七台河": "黑龙江省",
    "牡丹江": "黑龙江省",
    "黑河": "黑龙江省",
    "绥化": "黑龙江省",
    "大兴安岭": "黑龙江省",
    # ---- 上海市 (municipality) ----
    "上海": "上海市",
    # ---- 江苏省 (13 cities) ----
    "南京": "江苏省",
    "无锡": "江苏省",
    "徐州": "江苏省",
    "常州": "江苏省",
    "苏州": "江苏省",
    "南通": "江苏省",
    "连云港": "江苏省",
    "淮安": "江苏省",
    "盐城": "江苏省",
    "扬州": "江苏省",
    "镇江": "江苏省",
    "泰州": "江苏省",
    "宿迁": "江苏省",
    # ---- 浙江省 (11 cities) ----
    "杭州": "浙江省",
    "宁波": "浙江省",
    "温州": "浙江省",
    "嘉兴": "浙江省",
    "湖州": "浙江省",
    "绍兴": "浙江省",
    "金华": "浙江省",
    "衢州": "浙江省",
    "舟山": "浙江省",
    "台州": "浙江省",
    "丽水": "浙江省",
    # ---- 安徽省 (16 cities) ----
    "合肥": "安徽省",
    "芜湖": "安徽省",
    "蚌埠": "安徽省",
    "淮南": "安徽省",
    "马鞍山": "安徽省",
    "淮北": "安徽省",
    "铜陵": "安徽省",
    "安庆": "安徽省",
    "黄山": "安徽省",
    "滁州": "安徽省",
    "阜阳": "安徽省",
    "宿州": "安徽省",
    "六安": "安徽省",
    "亳州": "安徽省",
    "池州": "安徽省",
    "宣城": "安徽省",
    # ---- 福建省 (9 cities) ----
    "福州": "福建省",
    "厦门": "福建省",
    "莆田": "福建省",
    "三明": "福建省",
    "泉州": "福建省",
    "漳州": "福建省",
    "南平": "福建省",
    "龙岩": "福建省",
    "宁德": "福建省",
    # ---- 江西省 (11 cities) ----
    "南昌": "江西省",
    "景德镇": "江西省",
    "萍乡": "江西省",
    "九江": "江西省",
    "新余": "江西省",
    "鹰潭": "江西省",
    "赣州": "江西省",
    "吉安": "江西省",
    "宜春": "江西省",
    "抚州": "江西省",
    "上饶": "江西省",
    # ---- 山东省 (16 cities) ----
    "济南": "山东省",
    "青岛": "山东省",
    "淄博": "山东省",
    "枣庄": "山东省",
    "东营": "山东省",
    "烟台": "山东省",
    "潍坊": "山东省",
    "济宁": "山东省",
    "泰安": "山东省",
    "威海": "山东省",
    "日照": "山东省",
    "临沂": "山东省",
    "德州": "山东省",
    "聊城": "山东省",
    "滨州": "山东省",
    "菏泽": "山东省",
    "莱芜": "山东省",
    # ---- 河南省 (17 cities + 1 sub-city) ----
    "郑州": "河南省",
    "开封": "河南省",
    "洛阳": "河南省",
    "平顶山": "河南省",
    "安阳": "河南省",
    "鹤壁": "河南省",
    "新乡": "河南省",
    "焦作": "河南省",
    "濮阳": "河南省",
    "许昌": "河南省",
    "漯河": "河南省",
    "三门峡": "河南省",
    "南阳": "河南省",
    "商丘": "河南省",
    "信阳": "河南省",
    "周口": "河南省",
    "驻马店": "河南省",
    "济源": "河南省",
    # ---- 湖北省 (12 cities + 1 autonomous prefecture + 3 sub-cities) ----
    "武汉": "湖北省",
    "黄石": "湖北省",
    "十堰": "湖北省",
    "宜昌": "湖北省",
    "襄阳": "湖北省",
    "鄂州": "湖北省",
    "荆门": "湖北省",
    "孝感": "湖北省",
    "荆州": "湖北省",
    "黄冈": "湖北省",
    "咸宁": "湖北省",
    "随州": "湖北省",
    "恩施土家族苗族": "湖北省",
    "仙桃": "湖北省",
    "潜江": "湖北省",
    "天门": "湖北省",
    # ---- 湖南省 (13 cities + 1 autonomous prefecture) ----
    "长沙": "湖南省",
    "株洲": "湖南省",
    "湘潭": "湖南省",
    "衡阳": "湖南省",
    "邵阳": "湖南省",
    "岳阳": "湖南省",
    "常德": "湖南省",
    "张家界": "湖南省",
    "益阳": "湖南省",
    "郴州": "湖南省",
    "永州": "湖南省",
    "怀化": "湖南省",
    "娄底": "湖南省",
    "湘西土家族苗族": "湖南省",
    # ---- 广东省 (21 cities) ----
    "广州": "广东省",
    "韶关": "广东省",
    "深圳": "广东省",
    "珠海": "广东省",
    "汕头": "广东省",
    "佛山": "广东省",
    "江门": "广东省",
    "湛江": "广东省",
    "茂名": "广东省",
    "肇庆": "广东省",
    "惠州": "广东省",
    "梅州": "广东省",
    "汕尾": "广东省",
    "河源": "广东省",
    "阳江": "广东省",
    "清远": "广东省",
    "东莞": "广东省",
    "中山": "广东省",
    "潮州": "广东省",
    "揭阳": "广东省",
    "云浮": "广东省",
    # ---- 广西壮族自治区 (14 cities) ----
    "南宁": "广西壮族自治区",
    "柳州": "广西壮族自治区",
    "桂林": "广西壮族自治区",
    "梧州": "广西壮族自治区",
    "北海": "广西壮族自治区",
    "防城港": "广西壮族自治区",
    "钦州": "广西壮族自治区",
    "贵港": "广西壮族自治区",
    "玉林": "广西壮族自治区",
    "百色": "广西壮族自治区",
    "贺州": "广西壮族自治区",
    "河池": "广西壮族自治区",
    "来宾": "广西壮族自治区",
    "崇左": "广西壮族自治区",
    # ---- 海南省 (4 cities) ----
    "海口": "海南省",
    "三亚": "海南省",
    "三沙": "海南省",
    "儋州": "海南省",
    # ---- 重庆市 (municipality) ----
    "重庆": "重庆市",
    # ---- 四川省 (18 cities + 3 autonomous prefectures) ----
    "成都": "四川省",
    "自贡": "四川省",
    "攀枝花": "四川省",
    "泸州": "四川省",
    "德阳": "四川省",
    "绵阳": "四川省",
    "广元": "四川省",
    "遂宁": "四川省",
    "内江": "四川省",
    "乐山": "四川省",
    "南充": "四川省",
    "眉山": "四川省",
    "宜宾": "四川省",
    "广安": "四川省",
    "达州": "四川省",
    "雅安": "四川省",
    "巴中": "四川省",
    "资阳": "四川省",
    "阿坝藏族羌族": "四川省",
    "甘孜藏族": "四川省",
    "凉山彝族": "四川省",
    # ---- 贵州省 (6 cities + 3 autonomous prefectures) ----
    "贵阳": "贵州省",
    "六盘水": "贵州省",
    "遵义": "贵州省",
    "安顺": "贵州省",
    "毕节": "贵州省",
    "铜仁": "贵州省",
    "黔西南布依族苗族": "贵州省",
    "黔东南苗族侗族": "贵州省",
    "黔南布依族苗族": "贵州省",
    # ---- 云南省 (8 cities + 8 autonomous prefectures) ----
    "昆明": "云南省",
    "曲靖": "云南省",
    "玉溪": "云南省",
    "保山": "云南省",
    "昭通": "云南省",
    "丽江": "云南省",
    "普洱": "云南省",
    "临沧": "云南省",
    "楚雄彝族": "云南省",
    "红河哈尼族彝族": "云南省",
    "文山壮族苗族": "云南省",
    "西双版纳傣族": "云南省",
    "大理白族": "云南省",
    "德宏傣族景颇族": "云南省",
    "怒江傈僳族": "云南省",
    "迪庆藏族": "云南省",
    # ---- 西藏自治区 (6 cities + 1 prefecture) ----
    "拉萨": "西藏自治区",
    "日喀则": "西藏自治区",
    "昌都": "西藏自治区",
    "林芝": "西藏自治区",
    "山南": "西藏自治区",
    "那曲": "西藏自治区",
    "阿里": "西藏自治区",
    # ---- 陕西省 (10 cities) ----
    "西安": "陕西省",
    "铜川": "陕西省",
    "宝鸡": "陕西省",
    "咸阳": "陕西省",
    "渭南": "陕西省",
    "延安": "陕西省",
    "汉中": "陕西省",
    "榆林": "陕西省",
    "安康": "陕西省",
    "商洛": "陕西省",
    # ---- 甘肃省 (12 cities + 2 autonomous prefectures) ----
    "兰州": "甘肃省",
    "嘉峪关": "甘肃省",
    "金昌": "甘肃省",
    "白银": "甘肃省",
    "天水": "甘肃省",
    "武威": "甘肃省",
    "张掖": "甘肃省",
    "平凉": "甘肃省",
    "酒泉": "甘肃省",
    "庆阳": "甘肃省",
    "定西": "甘肃省",
    "陇南": "甘肃省",
    "临夏回族": "甘肃省",
    "甘南藏族": "甘肃省",
    # ---- 青海省 (2 cities + 6 autonomous prefectures) ----
    "西宁": "青海省",
    "海东": "青海省",
    "海北藏族": "青海省",
    "黄南藏族": "青海省",
    "海南藏族": "青海省",
    "果洛藏族": "青海省",
    "玉树藏族": "青海省",
    "海西蒙古族藏族": "青海省",
    # ---- 宁夏回族自治区 (5 cities) ----
    "银川": "宁夏回族自治区",
    "石嘴山": "宁夏回族自治区",
    "吴忠": "宁夏回族自治区",
    "固原": "宁夏回族自治区",
    "中卫": "宁夏回族自治区",
    # ---- 新疆维吾尔自治区 (4 cities + 5 autonomous prefectures + 5 prefectures) ----
    "乌鲁木齐": "新疆维吾尔自治区",
    "克拉玛依": "新疆维吾尔自治区",
    "吐鲁番": "新疆维吾尔自治区",
    "哈密": "新疆维吾尔自治区",
    "昌吉回族": "新疆维吾尔自治区",
    "博尔塔拉蒙古": "新疆维吾尔自治区",
    "巴音郭楞蒙古": "新疆维吾尔自治区",
    "克孜勒苏柯尔克孜": "新疆维吾尔自治区",
    "伊犁哈萨克": "新疆维吾尔自治区",
    "塔城": "新疆维吾尔自治区",
    "阿勒泰": "新疆维吾尔自治区",
    "阿克苏": "新疆维吾尔自治区",
    "喀什": "新疆维吾尔自治区",
    "和田": "新疆维吾尔自治区",
    # ---- 直辖县级 (directly-administered county-level units) ----
    "直辖县级": "新疆维吾尔自治区",
    # ---- County-level cities that appear as "市" in the DB ----
    "个旧": "云南省",
    "开远": "云南省",
    "弥勒": "云南省",
    "蒙自": "云南省",
    "同仁": "青海省",
    "东方": "海南省",
}

# =============================================================================
# Suffixes to strip during city-name normalisation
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
# Indicator descriptors
# =============================================================================
# Each descriptor maps a Demographics field to:
#   field      : the attribute name on Demographics
#   indicators : ordered list of CNKI indicator names to try (first match wins)
#   unit_mul   : multiplier applied to the raw CNKI value to convert to the
#                unit expected by Demographics
#   is_int     : if True, round the final value to int
# =============================================================================


class _IndicatorSpec:
    __slots__ = ("field", "indicators", "unit_mul", "is_int")

    def __init__(
        self,
        field: str,
        indicators: list[str],
        unit_mul: float = 1.0,
        is_int: bool = False,
    ) -> None:
        self.field = field
        self.indicators = indicators
        self.unit_mul = unit_mul
        self.is_int = is_int


_INDICATOR_SPECS: list[_IndicatorSpec] = [
    _IndicatorSpec(
        "population_total",
        ["总人口数(普查)", "市区人口数"],
        unit_mul=1.0,  # "总人口数(普查)" is in 人; "市区人口数" is in 万人
        is_int=True,
    ),
    _IndicatorSpec(
        "population_urban",
        ["城镇人口数(普查)", "城区人口数"],
        unit_mul=1.0,  # "城镇人口数(普查)" is in 人; "城区人口数" is in 万人
        is_int=True,
    ),
    _IndicatorSpec(
        "built_up_area_km2",
        ["城市建成区面积"],
        unit_mul=1.0,  # already km²
        is_int=False,
    ),
    _IndicatorSpec(
        "heating_area_10k_m2",
        ["城市集中供热面积"],
        unit_mul=1.0,  # already 万 m²
        is_int=False,
    ),
    _IndicatorSpec(
        "heating_area_residential_10k_m2",
        ["城市住宅供热面积"],
        unit_mul=1.0,  # already 万 m²
        is_int=False,
    ),
    _IndicatorSpec(
        "heating_area_public_10k_m2",
        ["城市公共建筑集中供热面积"],
        unit_mul=1.0,  # already 万 m²
        is_int=False,
    ),
    _IndicatorSpec(
        "gdp_per_capita_CNY",
        [],  # not available in CNKI
        unit_mul=1.0,
        is_int=False,
    ),
    _IndicatorSpec(
        "population_density_per_km2",
        ["城市人口密度"],
        unit_mul=1.0,  # already 人/km²
        is_int=False,
    ),
    _IndicatorSpec(
        "heating_capacity_mw",
        ["城市热水供热能力"],
        unit_mul=1.0,  # already MW
        is_int=False,
    ),
]

# Indicators whose CNKI unit is "万人" (10 000 people) and therefore require
# a ×10 000 conversion to match the Demographics unit (persons).
_10K_PEOPLE_INDICATORS: frozenset[str] = frozenset(
    {"市区人口数", "城区人口数"}
)

# 跨库同键指标的口径优先级（COMPOSER-FIELDS-TO-USE.md §口径优先级）：
# 供热/建成区/人口 → 01 城市统计（全市口径）；04 为城区口径，仅作次选。
# 缺失时回退无 db_id 查询（保留跨库兜底能力）。
_DB_PREFERENCE: dict[str, str] = {
    "城市建成区面积": "01",
    "城市人口密度": "01",
    "城市集中供热面积": "01",
    "城市住宅供热面积": "01",
    "城市公共建筑集中供热面积": "01",
    "城市热水供热能力": "01",
    "总人口数(普查)": "01",
    "市区人口数": "01",
    "城镇人口数(普查)": "01",
    "城区人口数": "01",
}


# =============================================================================
# Helpers
# =============================================================================


def _normalise_city_name(raw: str) -> str:
    """Strip administrative suffixes from a city name.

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


def _resolve_province(city_bare: str) -> str | None:
    """Look up the province for a bare city name."""
    return _CITY_PROVINCE.get(city_bare)


def _resolve_db_city(cursor: sqlite3.Cursor, city_bare: str) -> str | None:
    """Find the exact city name used in the CNKI database.

    Tries the bare name + "市" first, then the bare name with each known
    suffix, and finally a LIKE search.

    Returns the ``region`` value from ``v_values``, or ``None``.
    """
    # Direct match with common suffixes
    for suffix in ("市", "自治州", "地区", "盟", ""):
        candidate = city_bare + suffix
        cursor.execute(
            "SELECT 1 FROM v_values WHERE region = ? LIMIT 1",
            (candidate,),
        )
        if cursor.fetchone() is not None:
            return candidate

    # LIKE fallback
    cursor.execute(
        "SELECT DISTINCT region FROM v_values WHERE region LIKE ? LIMIT 1",
        (city_bare + "%",),
    )
    row = cursor.fetchone()
    return row[0] if row is not None else None


def _query_indicator_value_with_year(
    cursor: sqlite3.Cursor,
    indicator: str,
    region: str,
    db_id: str | None = None,
) -> tuple[float | None, int | None]:
    """Return the most-recent non-NULL *(value, year)* for *indicator* in *region*.

    *db_id* 指定数据库（如 ``"01"`` 城市统计）时按口径过滤——同键指标跨库
    并存（01 全市 vs 04 城区），混查会导致两套口径按 ``ORDER BY year DESC``
    静默混用。
    """
    if db_id is not None:
        cursor.execute(
            """
            SELECT value, year FROM v_values
            WHERE indicator = ? AND region = ? AND db_id = ?
              AND value IS NOT NULL
            ORDER BY year DESC
            LIMIT 1
            """,
            (indicator, region, db_id),
        )
    else:
        cursor.execute(
            """
            SELECT value, year FROM v_values
            WHERE indicator = ? AND region = ?
              AND value IS NOT NULL
            ORDER BY year DESC
            LIMIT 1
            """,
            (indicator, region),
        )
    row = cursor.fetchone()
    if row is None:
        return None, None
    return row[0], row[1]


def _query_indicator_value(
    cursor: sqlite3.Cursor,
    indicator: str,
    region: str,
) -> float | None:
    """Return the most-recent non-NULL value for *indicator* in *region*."""
    val, _ = _query_indicator_value_with_year(cursor, indicator, region)
    return val


# ---------------------------------------------------------------------------
# Fallback: provincial / national average
# ---------------------------------------------------------------------------


def _compute_provincial_average(
    cursor: sqlite3.Cursor,
    indicator: str,
    province: str,
    year: int,
    db_id: str | None = None,
) -> float | None:
    """Average *indicator* value across all cities in *province* for *year*.

    Cities are identified as rows in ``v_values`` whose ``region`` appears as
    a key (bare name) in ``_CITY_PROVINCE`` and maps to *province*.
    """
    city_bare_names = [
        k for k, v in _CITY_PROVINCE.items() if v == province
    ]
    if not city_bare_names:
        return None

    # Match by bare name + common suffix patterns
    patterns: list[str] = []
    for bare in city_bare_names:
        patterns.extend([bare + "市", bare + "自治州", bare + "地区", bare + "盟"])
    # Also try exact bare name match
    patterns.extend(city_bare_names)

    placeholders_pat = ", ".join("?" for _ in patterns)
    db_clause = "AND db_id = ?" if db_id is not None else ""
    params: list[object] = [indicator] + patterns + [year]
    if db_id is not None:
        params.append(db_id)
    cursor.execute(
        f"""
        SELECT AVG(value) FROM v_values
        WHERE indicator = ? AND region IN ({placeholders_pat})
          AND year = ? AND value IS NOT NULL
          {db_clause}
        """,
        params,
    )
    row = cursor.fetchone()
    return row[0] if row is not None else None


def _compute_national_average(
    cursor: sqlite3.Cursor,
    indicator: str,
    year: int,
    db_id: str | None = None,
) -> float | None:
    """Average *indicator* value across all cities for *year*."""
    # Use region_level = '市' to get city-level data only
    db_clause = "AND db_id = ?" if db_id is not None else ""
    params: list[object] = [indicator, year]
    if db_id is not None:
        params.append(db_id)
    cursor.execute(
        f"""
        SELECT AVG(value) FROM v_values
        WHERE indicator = ? AND region_level = '市'
          AND year = ? AND value IS NOT NULL
          {db_clause}
        """,
        params,
    )
    row = cursor.fetchone()
    return row[0] if row is not None else None


# =============================================================================
# Public API
# =============================================================================


def extract_demographics(
    city: str,
    db_path: str = "data/processed/statistical-data-cnki.db",
) -> Demographics:
    """Extract city demographics from the CNKI statistical database.

    Falls back: city -> provincial average -> national average.

    Parameters
    ----------
    city : str
        City name, e.g. ``"西安"`` or ``"西安市"`` (normalised internally).
    db_path : str
        Path to ``statistical-data-cnki.db``.

    Returns
    -------
    Demographics
        Pydantic model from ``contracts/physical.py``.  Fields that cannot
        be resolved at any level are left as ``None``.
    """
    bare = _normalise_city_name(city)
    province = _resolve_province(bare)

    if not Path(db_path).exists():
        return Demographics(
            city=bare,
            province=province or "",
            source_note=f"Database not found: {db_path}",
        )

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        db_city = _resolve_db_city(cursor, bare)

        notes: list[str] = []
        kwargs: dict[str, object] = {"city": bare, "province": province or ""}

        # -- City not found: return early with all-None fields ---------------
        if db_city is None:
            for spec in _INDICATOR_SPECS:
                kwargs[spec.field] = None
            kwargs["year_of_data"] = 2024
            kwargs["source_note"] = f"City '{bare}' not found in CNKI database"
            return Demographics(**kwargs)  # type: ignore[arg-type]

        notes.append(f"CNKI region: {db_city}")
        if province is None:
            notes.append("Province unknown")

        # -- Extract each indicator ------------------------------------------
        years_found: list[int] = []

        for spec in _INDICATOR_SPECS:
            if not spec.indicators:
                kwargs[spec.field] = None
                continue

            val, yr = _resolve_with_fallback(
                cursor, spec, db_city, province,
            )
            kwargs[spec.field] = val
            if yr is not None:
                years_found.append(yr)

        # -- Year of data: most recent across all successful lookups ---------
        year_of_data = max(years_found) if years_found else 2024

        # -- Compute public heating area as residual if missing --------------
        if (
            kwargs.get("heating_area_public_10k_m2") is None
            and kwargs.get("heating_area_10k_m2") is not None
            and kwargs.get("heating_area_residential_10k_m2") is not None
        ):
            total = kwargs["heating_area_10k_m2"]
            res = kwargs["heating_area_residential_10k_m2"]
            if isinstance(total, (int, float)) and isinstance(res, (int, float)):
                kwargs["heating_area_public_10k_m2"] = max(0.0, float(total) - float(res))

        kwargs["year_of_data"] = year_of_data
        kwargs["source_note"] = "; ".join(notes) if notes else ""

        return Demographics(**kwargs)  # type: ignore[arg-type]

    finally:
        conn.close()


def _resolve_with_fallback(
    cursor: sqlite3.Cursor,
    spec: _IndicatorSpec,
    db_city: str,
    province: str | None,
) -> tuple[float | int | None, int | None]:
    """Resolve a single indicator through the three-tier fallback chain.

    Returns
    -------
    (value, year)
        *value* is the resolved value (with unit conversion applied) or
        ``None``.  *year* is the year of the value that was used, or
        ``None``.
    """
    for indicator in spec.indicators:
        # Compute unit multiplier: indicators in 万人 need ×10000 conversion
        mul = spec.unit_mul
        if indicator in _10K_PEOPLE_INDICATORS:
            mul = 10000.0

        # 跨库口径优先级（01 优先；无优先级登记时回退无 db_id 查询）
        pref_db = _DB_PREFERENCE.get(indicator)

        # ---- Tier 1: city-level -------------------------------------------
        raw, yr = _query_indicator_value_with_year(
            cursor, indicator, db_city, pref_db
        )
        if raw is None and pref_db is not None:
            # 优先级库无数据 → 回退任意库（保留跨库兜底能力）
            raw, yr = _query_indicator_value_with_year(cursor, indicator, db_city)
        if raw is not None:
            val = raw * mul
            return (int(round(val)) if spec.is_int else val), yr

        # ---- Tier 2: provincial average ------------------------------------
        if province is not None:
            latest_yr = _latest_year_for_indicator_region(
                cursor, indicator, province, None, pref_db
            )
            if latest_yr is not None:
                avg = _compute_provincial_average(
                    cursor, indicator, province, latest_yr, pref_db
                )
                if avg is not None:
                    val = avg * mul
                    return (int(round(val)) if spec.is_int else val), latest_yr

        # ---- Tier 3: national average -------------------------------------
        latest_yr = _latest_year_for_indicator_region(
            cursor, indicator, "中国", None, pref_db
        )
        if latest_yr is not None:
            avg = _compute_national_average(
                cursor, indicator, latest_yr, pref_db
            )
            if avg is not None:
                val = avg * mul
                return (int(round(val)) if spec.is_int else val), latest_yr

    return None, None


def _latest_year_for_indicator_region(
    cursor: sqlite3.Cursor,
    indicator: str,
    region: str,
    fallback_year: int | None,
    db_id: str | None = None,
) -> int | None:
    """Return the most recent available year for *indicator* in *region*."""
    db_clause = "AND db_id = ?" if db_id is not None else ""
    params: list[object] = [indicator, region]
    if db_id is not None:
        params.append(db_id)
    cursor.execute(
        f"""
        SELECT MAX(year) FROM v_values
        WHERE indicator = ? AND region = ?
          AND value IS NOT NULL
          {db_clause}
        """,
        params,
    )
    row = cursor.fetchone()
    return row[0] if row is not None and row[0] is not None else None


# =============================================================================
# Legacy 生成器专用供热指标查询（#36/#37/#18/#21/#33）
# =============================================================================

_LEGACY_INDICATOR_IDS: dict[str, int] = {
    "primary_km": 36,       # 城市集中供热一级管网管道长度 [公里]
    "secondary_km": 37,     # 城市集中供热二级管网管道长度 [公里]
    "capacity_mw": 18,      # 城市热水供热能力 [兆瓦]
    "chp_mw": 21,           # 城市热电厂热水供热能力 [兆瓦]
    "boiler_mw": 33,        # 城市锅炉房热水供热能力 [兆瓦]
}


def query_heating_indicators(
    city: str,
    db_path: str = "data/processed/statistical-data-cnki.db",
) -> dict[str, float | None]:
    """按城市名查询 legacy 生成器所需的 CNKI 供热指标（最新年份值）。

    Parameters
    ----------
    city : str
        城市名（如 "西安"——region 表存储为 "西安市"，匹配用 LIKE）。
    db_path : str
        CNKI 数据库路径。

    Returns
    -------
    dict[str, float | None]
        ``primary_km``/``secondary_km``/``capacity_mw``/``chp_mw``/``boiler_mw``；
        指标缺失或城市不存在时对应值为 ``None``。
    """
    result = dict.fromkeys(_LEGACY_INDICATOR_IDS)
    if not Path(db_path).exists():
        return result
    con = sqlite3.connect(db_path)
    try:
        region = con.execute(
            "SELECT id FROM regions WHERE name LIKE ? AND level='市' LIMIT 1",
            (f"%{city}%",),
        ).fetchone()
        if region is None:
            return result
        rid = region[0]
        for field, iid in _LEGACY_INDICATOR_IDS.items():
            row = con.execute(
                "SELECT value FROM obs_values WHERE indicator_id=? AND region_id=?"
                " AND value IS NOT NULL ORDER BY year DESC LIMIT 1",
                (iid, rid),
            ).fetchone()
            if row is not None and row[0] is not None:
                result[field] = float(row[0])
    finally:
        con.close()
    return result
