"""_gis_filter_water 测试（P2-C）。"""

from thermanexus.forge.topology_candidate import _gis_filter_water


class TestGisFilterWater:
    def test_valid_geometry_passes(self):
        """有效几何通过过滤。"""
        # Beijing ~1 km segment.
        assert _gis_filter_water([(39.9, 116.4), (39.90001, 116.40001)]) is True

    def test_single_point_fails(self):
        """单点几何失败（长度不足）。"""
        assert _gis_filter_water([(39.9, 116.4)]) is False

    def test_empty_fails(self):
        """空几何失败。"""
        assert _gis_filter_water([]) is False

    def test_degenerate_segment_fails(self):
        """零长度分段失败。"""
        assert _gis_filter_water(
            [(39.9, 116.4), (39.9, 116.4)]
        ) is False

    def test_multi_segment_passes(self):
        """多段有效几何通过。"""
        assert _gis_filter_water([
            (39.9, 116.4),
            (39.9001, 116.4001),
            (39.9002, 116.4002),
        ]) is True
