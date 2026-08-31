"""Task 2 — C16/C17 在投资 LP 注册表激活。"""

from thermanexus.optimization.constraints import (
    INVESTMENT_CONSTRAINTS,
    OPERATION_CONSTRAINTS,
)


def test_legacy_constraints_in_both_lists():
    for name in ("legacy_temp", "legacy_network"):
        assert name in INVESTMENT_CONSTRAINTS, f"{name} missing from INVESTMENT_CONSTRAINTS"
        assert name in OPERATION_CONSTRAINTS, f"{name} missing from OPERATION_CONSTRAINTS"
