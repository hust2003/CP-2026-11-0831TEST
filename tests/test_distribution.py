"""thermanexus.physics.distribution — SecondaryNetwork 纯拓扑测试。

约束构建（add_to_model）已迁入 optimization/constraints/_tree.py，
约束测试见 tests/test_constraints/test_tree.py。
"""
import pytest

from thermanexus.physics.distribution import SecondaryNetwork
from thermanexus.physics.network import PipeSegment

# ---------------------------------------------------------------------------
# SecondaryNetwork — branched topology
# ---------------------------------------------------------------------------

class TestSecondaryNetworkBranched:
    @pytest.fixture
    def branched_net(self):
        """Single-entry (branched) secondary network for 4-building zone."""
        return SecondaryNetwork(
            zone_id="zone_a",
            building_nodes=["b1", "b2", "b3"],
            entry_nodes=["substation_a"],
            pipe_defs=[
                ("substation_a", "b1", 200.0, 200.0),
                ("substation_a", "b2", 300.0, 200.0),
                ("b2", "b3", 150.0, 150.0),
            ],
        )

    def test_is_branched_true(self, branched_net):
        assert branched_net.is_branched is True

    def test_entry_nodes(self, branched_net):
        assert branched_net.entry_nodes == ["substation_a"]

    def test_nodes(self, branched_net):
        assert set(branched_net.nodes) == {"substation_a", "b1", "b2", "b3"}

    def test_pipe_segments(self, branched_net):
        assert len(branched_net.pipe_segments) == 3
        assert ("substation_a", "b1") in branched_net.pipe_segments
        seg = branched_net.pipe_segments[("substation_a", "b1")]
        assert isinstance(seg, PipeSegment)
        assert seg.length_m == pytest.approx(200.0)

    def test_parent_child_order_branched(self, branched_net):
        order = branched_net.parent_child_order()
        assert order is not None
        for parent, child in order:
            assert parent != child
        assert len(order) == 3

    def test_node_flow_balance(self, branched_net):
        balance = branched_net.node_flow_balance()
        assert "substation_a" in balance
        assert "b3" in balance


# ---------------------------------------------------------------------------
# SecondaryNetwork — dual-entry (looped) topology
# ---------------------------------------------------------------------------

class TestSecondaryNetworkDualEntry:
    @pytest.fixture
    def looped_net(self):
        """Dual-entry (looped) secondary network for redundancy."""
        return SecondaryNetwork(
            zone_id="zone_b",
            building_nodes=["b1", "b2", "b3"],
            entry_nodes=["sub_1", "sub_2"],
            pipe_defs=[
                ("sub_1", "b1", 200.0, 200.0),
                ("sub_2", "b3", 200.0, 200.0),
                ("b1", "b2", 100.0, 150.0),
                ("b2", "b3", 100.0, 150.0),
            ],
        )

    def test_is_branched_false(self, looped_net):
        assert looped_net.is_branched is False

    def test_parent_child_order_none(self, looped_net):
        assert looped_net.parent_child_order() is None

    def test_node_flow_balance_looped(self, looped_net):
        balance = looped_net.node_flow_balance()
        assert "sub_1" in balance
        assert "sub_2" in balance
        assert "b2" in balance

    def test_all_pipes_present(self, looped_net):
        assert len(looped_net.pipe_segments) == 4


# ---------------------------------------------------------------------------
# SecondaryNetwork — empty
# ---------------------------------------------------------------------------

class TestSecondaryNetworkEmpty:
    def test_empty_network(self):
        net = SecondaryNetwork(
            zone_id="empty_zone",
            building_nodes=[],
            entry_nodes=["sub_only"],
            pipe_defs=[],
        )
        assert net.is_branched is True
        assert net.nodes == ["sub_only"]
        assert len(net.pipe_segments) == 0
        assert net.parent_child_order() == []


