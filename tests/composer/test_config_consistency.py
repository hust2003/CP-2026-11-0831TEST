"""composer 与 data/config 共享默认值的一致性测试。

composer 是外部数据的唯一注入点，但本身不读 YAML——其业务默认
（价格、年代分档）与 ``data/config/scenario_defaults.yaml`` 必须同步。
本文件用测试锁定两个来源的一致性，防止再次漂移。
"""

from pathlib import Path

import yaml

from composer.constants import (
    NATIONAL_BIOMASS_PRICE,
    NATIONAL_COAL_PRICE,
    NATIONAL_FLAT_ELECTRICITY,
    NATIONAL_GAS_PRICE,
)

_DEFAULTS_PATH = Path("data/config/scenario_defaults.yaml")


def _load_defaults() -> dict:
    with open(_DEFAULTS_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def test_national_gas_price_matches_yaml() -> None:
    assert _load_defaults()["fuel_prices"][
        "natural_gas_CNY_per_MWh"
    ] == NATIONAL_GAS_PRICE


def test_national_coal_price_matches_yaml() -> None:
    assert _load_defaults()["fuel_prices"]["coal_CNY_per_MWh"] == NATIONAL_COAL_PRICE


def test_national_biomass_price_matches_yaml() -> None:
    assert _load_defaults()["fuel_prices"]["biomass_CNY_per_MWh"] == NATIONAL_BIOMASS_PRICE


def test_national_electricity_price_matches_yaml() -> None:
    assert _load_defaults()[
        "electricity_price_CNY_per_MWh"
    ] == NATIONAL_FLAT_ELECTRICITY


def test_scale_presets_mirror_yaml() -> None:
    """virtual_city 硬编码预设必须与 data/config/virtual/scale_presets.yaml 逐字一致。"""
    from composer.virtual_city import _DEFAULT_SCALE_PRESETS

    yaml_path = Path("data/config/virtual/scale_presets.yaml")
    with open(yaml_path, encoding="utf-8") as f:
        scales = yaml.safe_load(f)["scales"]

    assert scales == _DEFAULT_SCALE_PRESETS
