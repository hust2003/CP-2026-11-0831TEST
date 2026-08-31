"""Tests for multi_source.py (教材§8 多热源并网运行)."""

from contracts.scenario import AggregatorConfig
from thermanexus.analysis.multi_source import (
    MultiSourceOperationResult,
    SourceDispatchResult,
    analyze_multi_source_operation,
)


class TestAnalyzeMultiSourceOperation:
    """Tests for analyze_multi_source_operation()."""

    def test_none_config(self):
        """Test with None config → returns empty result."""
        result = analyze_multi_source_operation(None, ["chp", "gas_boiler"])
        assert result.operation_mode == "none"
        assert len(result.dispatch) == 0

    def test_parallel_mode(self):
        """Test parallel mode dispatch."""
        config = AggregatorConfig(
            operation_mode="parallel",
            base_load_source_ids=["chp"],
            peak_source_ids=["gas_boiler"],
        )
        result = analyze_multi_source_operation(config, ["chp", "gas_boiler"])
        assert result.operation_mode == "parallel"
        assert len(result.dispatch) == 2

    def test_isolated_mode(self):
        """Test isolated mode dispatch."""
        config = AggregatorConfig(
            operation_mode="isolated",
            base_load_source_ids=["chp"],
            peak_source_ids=["gas_boiler"],
        )
        result = analyze_multi_source_operation(config, ["chp", "gas_boiler"])
        assert result.operation_mode == "isolated"

    def test_combined_mode(self):
        """Test combined mode dispatch."""
        config = AggregatorConfig(
            operation_mode="combined",
            base_load_source_ids=["chp"],
            peak_source_ids=["gas_boiler"],
        )
        result = analyze_multi_source_operation(config, ["chp", "gas_boiler"])
        assert result.operation_mode == "combined"

    def test_base_load_first(self):
        """Test base-load sources listed first."""
        config = AggregatorConfig(
            operation_mode="parallel",
            base_load_source_ids=["chp"],
            peak_source_ids=["gas_boiler"],
        )
        result = analyze_multi_source_operation(config, ["chp", "gas_boiler"])
        assert result.dispatch[0].is_base_load is True
        assert result.dispatch[1].is_base_load is False

    def test_notes_generated(self):
        """Test analysis notes are generated."""
        config = AggregatorConfig(
            operation_mode="parallel",
            base_load_source_ids=["chp"],
            peak_source_ids=["gas_boiler"],
        )
        result = analyze_multi_source_operation(config, ["chp", "gas_boiler"])
        assert len(result.notes) > 0

    def test_missing_sources_ignored(self):
        """Test sources not in source_ids are ignored."""
        config = AggregatorConfig(
            operation_mode="parallel",
            base_load_source_ids=["chp", "missing_source"],
            peak_source_ids=["gas_boiler"],
        )
        result = analyze_multi_source_operation(config, ["chp", "gas_boiler"])
        # missing_source not in source_ids → ignored
        assert len(result.dispatch) == 2
