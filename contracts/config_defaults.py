"""共享配置默认常量——contracts 层的集中定义点（子项目 3 配置集中）。

本模块是纯 Python 常量模块（零 import，不依赖 Pydantic），位于依赖图根节点
``contracts/``，thermanexus、thermasim、composer 三方共享。把散落在
``contracts/scenario.py`` 等处的"魔数"默认值集中到单一来源，并显式标注与
其他配置源（forge 装配默认 ``data/config/scenario_defaults.yaml``、
``composer/constants.py``）的语义分层关系，防止"值不同"被误判为漂移。

与数据文件的关系
----------------
- ``scenario_defaults.yaml``——forge 的装配默认（用户可调旋钮，见
  ``thermanexus/forge/scenario_builder.py``）；本模块只覆盖契约层默认
  （场景 JSON 未指定时的回退值）。两者值不同时是语义分层，不是漂移。
- ``composer/constants.py``——composer 的全国基准价；燃料价常量与其同步，
  由 ``tests/composer/test_config_consistency.py`` 锁定一致性。

常量清单
--------
``SYNTHETIC_*``      合成气象默认（internal MPC 无 station 数据时的模拟默认，
                     T4 引用）
``DEFAULT_CARBON_PRICE_CNY_PER_T``   契约层"未指定"语义的碳价（0.0 = 不激活
                     碳税项；装配默认在 yaml = 80.0）
``DEFAULT_AREA_PRICE_CNY_PER_M2_YEAR``  按面积收费单价默认
``DEFAULT_COMFORT_T_MIN_C`` / ``DEFAULT_COMFORT_T_MAX_C``  室内舒适温度区间
``DEFAULT_INDOOR_SETPOINT_C``    室内设定温度（与 sim_spec 平行值）
``NATIONAL_*_PRICE*``  全国基准燃料/电价（与 yaml + composer/constants.py 同步）
"""

# ============================================================================
# 合成气象默认——internal MPC 无 station 数据时的模拟默认（T4 引用）
# ============================================================================

# 合成气象默认室外温度 [°C]——MPC 内部模拟无 station 气象数据时的回退值。
SYNTHETIC_T_OUTDOOR_C: float = 5.0

# 合成气象默认风速 [m/s]——MPC 内部模拟无 station 气象数据时的回退值。
SYNTHETIC_WIND_SPEED_M_PER_S: float = 2.0

# ============================================================================
# 碳价——契约层"未指定"语义（与 forge 装配默认分层）
# ============================================================================

# 契约层"未指定"语义：场景 JSON 未给 carbon_price 时视为"无碳税"
# （0.0 不激活 objectives.py 碳税项，见 optimization/objectives.py）。
# 注意与 forge 装配默认刻意不同——装配默认在 data/config/scenario_defaults.yaml
# = 80.0（全国碳市场均价，用户可调）。这是语义分层（契约回退 vs 装配默认），
# 不是漂移；yaml 侧注释同样指向本常量。
DEFAULT_CARBON_PRICE_CNY_PER_T: float = 0.0

# ============================================================================
# 定价默认
# ============================================================================

# 按面积收费单价 [CNY/(m²·年)]——PricingModel.area_cny_per_m2_year 回退值。
DEFAULT_AREA_PRICE_CNY_PER_M2_YEAR: float = 25.0

# ============================================================================
# 室内温度默认
# ============================================================================

# 室内舒适温度区间 [°C]——ComfortConfig 回退值（操作 LP 与 MPC 舒适约束用）。
DEFAULT_COMFORT_T_MIN_C: float = 18.0
DEFAULT_COMFORT_T_MAX_C: float = 22.0

# 室内设定温度 [°C]——BuildingArchetype.T_indoor_setpoint 回退值。
# 平行值：contracts/sim_spec.py BUILDING_TYPE_DEFAULTS.setpoint_C = 20.0
# （residential / commercial / public；industrial 例外为 16.0）。
DEFAULT_INDOOR_SETPOINT_C: float = 20.0

# ============================================================================
# 全国基准燃料/电价——与 data/config/scenario_defaults.yaml 及
# composer/constants.py 同步（tests/composer/test_config_consistency.py 锁定，
# 防止漂移；T3 消费）
# ============================================================================

# 全国天然气基准价 [CNY/MWh LHV]。
NATIONAL_GAS_PRICE_CNY: float = 300.0
# 全国生物质基准价 [CNY/MWh LHV]。
NATIONAL_BIOMASS_PRICE_CNY: float = 200.0
# 全国煤基准价 [CNY/MWh LHV]。
NATIONAL_COAL_PRICE_CNY: float = 120.0
# 全国平价电基准价 [CNY/MWh]（TOU 曲线在 composer price_deriver 中推导）。
NATIONAL_ELECTRICITY_PRICE_CNY_PER_MWH: float = 650.0
