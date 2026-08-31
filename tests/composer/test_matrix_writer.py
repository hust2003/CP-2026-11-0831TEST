"""Tests for composer/matrix_writer.py — .npz + _columns.json output."""

from __future__ import annotations

import json
import tempfile

import numpy as np

from composer.matrix_writer import write_matrices


class TestMatrixWriter:
    def test_write_roundtrip(self):
        """Write arrays and verify roundtrip via np.load."""
        with tempfile.TemporaryDirectory() as tmp:
            n = 10
            centroids = np.random.rand(n, 2).astype(np.float32)
            archetype_idx = np.zeros((n, 2), dtype=np.int8)
            floor_area = np.ones(n, dtype=np.float32) * 100.0
            footprint_area = np.ones(n, dtype=np.float32) * 50.0
            is_heated = np.ones(n, dtype=bool)
            zone_id = np.zeros(n, dtype=np.int32)

            npz_path, _ = write_matrices(
                tmp, "test_city",
                centroids=centroids,
                archetype_idx=archetype_idx,
                floor_area=floor_area,
                footprint_area=footprint_area,
                is_heated=is_heated,
                zone_id=zone_id,
            )

            assert npz_path.exists()
            data = np.load(npz_path)
            assert np.allclose(data["centroids"], centroids)
            assert np.array_equal(data["archetype_idx"], archetype_idx)
            assert np.allclose(data["floor_area"], floor_area)
            assert np.array_equal(data["is_heated"], is_heated)
            assert np.array_equal(data["zone_id"], zone_id)

    def test_columns_json(self):
        """Verify _columns.json contains all array keys."""
        with tempfile.TemporaryDirectory() as tmp:
            n = 5
            centroids = np.zeros((n, 2), dtype=np.float32)
            archetype_idx = np.zeros((n, 2), dtype=np.int8)
            floor_area = np.zeros(n, dtype=np.float32)
            footprint_area = np.zeros(n, dtype=np.float32)
            is_heated = np.zeros(n, dtype=bool)
            zone_id = np.zeros(n, dtype=np.int32)

            _, columns_path = write_matrices(
                tmp, "test_city",
                centroids=centroids,
                archetype_idx=archetype_idx,
                floor_area=floor_area,
                footprint_area=footprint_area,
                is_heated=is_heated,
                zone_id=zone_id,
            )

            assert columns_path.exists()
            with open(columns_path) as f:
                columns = json.load(f)
            assert "centroids" in columns
            assert "archetype_idx" in columns
            assert "floor_area" in columns
            assert "footprint_area" in columns
            assert "is_heated" in columns
            assert "zone_id" in columns

    def test_optional_mapping_columns(self):
        """Verify demand_node_id / road_segment_id / fraction_along are
        written to .npz and _columns.json when provided."""
        with tempfile.TemporaryDirectory() as tmp:
            n = 10
            centroids = np.zeros((n, 2), dtype=np.float32)
            archetype_idx = np.zeros((n, 2), dtype=np.int8)
            floor_area = np.zeros(n, dtype=np.float32)
            footprint_area = np.zeros(n, dtype=np.float32)
            is_heated = np.zeros(n, dtype=bool)
            zone_id = np.zeros(n, dtype=np.int32)
            demand_node_id = np.arange(n, dtype=np.int32)
            road_segment_id = np.zeros(n, dtype=np.int32)
            fraction_along = np.linspace(0, 1, n, dtype=np.float32)

            npz_path, columns_path = write_matrices(
                tmp, "test_city",
                centroids=centroids,
                archetype_idx=archetype_idx,
                floor_area=floor_area,
                footprint_area=footprint_area,
                is_heated=is_heated,
                zone_id=zone_id,
                demand_node_id=demand_node_id,
                road_segment_id=road_segment_id,
                fraction_along=fraction_along,
            )

            data = np.load(npz_path)
            assert "demand_node_id" in data
            assert "road_segment_id" in data
            assert "fraction_along" in data
            assert np.array_equal(data["demand_node_id"], demand_node_id)

            with open(columns_path) as f:
                columns = json.load(f)
            assert "demand_node_id" in columns
            assert "road_segment_id" in columns
            assert "fraction_along" in columns

    def test_write_thermal_arrays_optional(self):
        """design_heat_load_kW / dhw_avg_load_kW / persons 可选写入 + roundtrip."""
        with tempfile.TemporaryDirectory() as tmp:
            n = 4
            base = dict(  # noqa: C408 — kwargs 展开写法的可读性优于字面量

                centroids=np.random.rand(n, 2).astype(np.float32),
                archetype_idx=np.zeros((n, 2), dtype=np.int8),
                floor_area=np.ones(n, dtype=np.float32) * 100.0,
                footprint_area=np.ones(n, dtype=np.float32) * 50.0,
                is_heated=np.ones(n, dtype=bool),
                zone_id=np.zeros(n, dtype=np.int32),
            )
            npz_path, _ = write_matrices(
                tmp, "test_city",
                **base,
                design_heat_load_kW=np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32),
                dhw_avg_load_kW=np.array([0.1, 0.2, 0.3, 0.4], dtype=np.float32),
                persons=np.array([10.0, 20.0, 30.0, 40.0], dtype=np.float32),
            )
            with np.load(npz_path) as data:
                assert "design_heat_load_kW" in data
                assert "dhw_avg_load_kW" in data
                assert "persons" in data
                assert data["persons"].tolist() == [10.0, 20.0, 30.0, 40.0]

    def test_write_thermal_arrays_absent(self):
        """不传热工数组时 npz 不含对应键（旧调用兼容）。"""
        with tempfile.TemporaryDirectory() as tmp:
            n = 2
            npz_path, _ = write_matrices(
                tmp, "test_city",
                centroids=np.zeros((n, 2), dtype=np.float32),
                archetype_idx=np.zeros((n, 2), dtype=np.int8),
                floor_area=np.ones(n, dtype=np.float32),
                footprint_area=np.ones(n, dtype=np.float32),
                is_heated=np.ones(n, dtype=bool),
                zone_id=np.zeros(n, dtype=np.int32),
            )
            with np.load(npz_path) as data:
                assert "design_heat_load_kW" not in data
