"""thermanexus.analysis.explain 的测试 — 对偶-工程解释器。"""

from thermanexus.analysis.explain import explain_binding_constraints


def _make_result(duals=None):
    return {"dual_values": duals or {}}


class TestExplainBindingConstraints:
    def test_empty_duals(self):
        result = _make_result({})
        explanations = explain_binding_constraints(result, config=None)
        assert isinstance(explanations, list)
        assert len(explanations) == 0

    def test_none_duals(self):
        result = _make_result(None)
        explanations = explain_binding_constraints(result, config=None)
        assert isinstance(explanations, list)
        assert len(explanations) == 0

    def test_binding_with_positive_dual(self):
        result = _make_result({"capacity_limit[coal_chp,0]": 42.0})
        explanations = explain_binding_constraints(result, config=None)
        assert len(explanations) >= 1
        assert any("42" in e for e in explanations)

    def test_non_binding_zero_dual(self):
        result = _make_result({"capacity_limit[coal_chp,0]": 0.0})
        explanations = explain_binding_constraints(result, config=None)
        # Zero dual -> not binding -> should be absent
        assert len(explanations) == 0

    def test_multiple_binding(self):
        result = _make_result({
            "capacity_limit[coal_chp,0]": 42.0,
            "thermal_balance[zone_0,5]": 15.0,
            "ramp[gas_boiler,3]": 0.0,
        })
        explanations = explain_binding_constraints(result, config=None)
        assert len(explanations) == 2  # only non-zero duals

    def test_output_is_list_of_strings(self):
        result = _make_result({"capacity_limit[coal_chp,0]": 10.0})
        explanations = explain_binding_constraints(result, config=None)
        for e in explanations:
            assert isinstance(e, str)
            assert len(e) > 0

    def test_no_dual_values_key(self):
        result = {}
        explanations = explain_binding_constraints(result, config=None)
        assert explanations == []
