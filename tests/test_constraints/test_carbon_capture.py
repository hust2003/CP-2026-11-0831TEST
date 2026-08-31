"""碳捕集经济性扩展的测试。"""

import pyomo.environ as pyo


def test_carbon_capture_economics_skips_without_capture_unit():
    """Does nothing when model lacks _capture_unit."""
    m = pyo.ConcreteModel("cce_skip")
    m.T = pyo.Set(initialize=[0])

    import thermanexus.optimization.constraints._carbon_capture  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["carbon_capture_economics"](m, None, None)

    # No assertion needed — just verify it doesn't raise
