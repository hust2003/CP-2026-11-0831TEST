"""Task 11 — tile 多 gpkg 合并。"""


def test_layer_map_includes_legacy() -> None:
    """GPKG_TO_SOURCE_LAYER 含 legacy 图层（两层结构）。"""
    from composer.tile import GPKG_TO_SOURCE_LAYER
    assert "{city}_legacy_network.gpkg" in GPKG_TO_SOURCE_LAYER
    layers = GPKG_TO_SOURCE_LAYER["{city}_legacy_network.gpkg"]
    assert "existing_primary_pipes" in layers
    assert "existing_secondary_pipes" in layers
    assert "existing_sources" in layers
    assert "substations" in layers
