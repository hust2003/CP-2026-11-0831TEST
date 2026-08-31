"""thermanexus.analysis.economics 财务指标（S10 T2）——payback/IRR/NPV 两口径。

所有数值均为手工验证：

- ``irr([-1000, 550, 605])``：设 x = 1/(1+r)，605x² + 550x − 1000 = 0
  → x = 0.90909… → r = 0.1 **精确**。
- ``npv([-1000, 550, 605], 0.05)`` = −1000 + 550/1.05 + 605/1.05²
  = −1000 + 523.8095 + 548.7528 = 72.5624。
- 动态回收期 @10%：折现后 [-1000, 500, 500] → 第 2 年末归零 → 2.0 年。
- 静态回收期 [-1000, 550, 605]：1 + 450/605 = 1.7438 年（线性插值）。
- PVIFA(5%, 30) = (1 − 1.05⁻³⁰)/0.05 = (1 − 0.231377)/0.05 = 15.372451。
"""

import pytest

from thermanexus.analysis.economics import (
    FinancialMetrics,
    build_cashflow_stream,
    discounted_payback_period,
    full_financial_metrics,
    incremental_cashflow_stream,
    irr,
    npv,
    payback_period,
    retrofit_financial_metrics,
)


class TestNPV:
    def test_npv_hand_computed(self):
        # -1000 + 523.8095 + 548.7528 = 72.5624
        assert npv([-1000, 550, 605], 0.05) == pytest.approx(72.5624, rel=1e-4)

    def test_npv_zero_at_irr(self):
        assert npv([-1000, 550, 605], 0.10) == pytest.approx(0.0, abs=1e-9)

    def test_npv_single_flow_is_undiscounted_first(self):
        assert npv([-100], 0.05) == pytest.approx(-100.0)


class TestIRR:
    def test_irr_closed_form_ten_percent(self):
        # 精确解 r = 0.1（见模块 docstring 手算）
        assert irr([-1000, 550, 605]) == pytest.approx(0.1, rel=1e-9)

    def test_irr_self_consistency(self):
        cashflows = [-100, 30, 40, 50, 60]
        r = irr(cashflows)
        assert abs(npv(cashflows, r)) < 1e-6

    def test_irr_no_sign_change_raises(self):
        with pytest.raises(ValueError, match="sign"):
            irr([-100.0, -50.0, -10.0])

    def test_irr_negative_guess_still_converges(self):
        assert irr([-1000, 550, 605], guess=0.9) == pytest.approx(0.1, rel=1e-6)


class TestPayback:
    def test_payback_hand_computed(self):
        # 累计：-1000 → -450 → +155；插值 1 + 450/605 = 1.7438 年
        assert payback_period([-1000, 550, 605]) == pytest.approx(1 + 450 / 605, rel=1e-9)

    def test_payback_exact_year(self):
        # 累计第 5 年末恰好归零 → 5.0 年
        assert payback_period([-50.0] + [10.0] * 30) == pytest.approx(5.0)

    def test_payback_never_recovered(self):
        assert payback_period([-1000, 100, 100]) is None

    def test_payback_immediate(self):
        assert payback_period([10.0, -5.0]) == pytest.approx(0.0)

    def test_payback_zero_flow_period_skipped(self):
        # 零流量期无插值分母——跳期守卫（回归：S10 审查发现的除零崩溃，
        # payback_period([-1e-10, 0.0, 5.0]) 曾 ZeroDivisionError）
        assert payback_period([-1e-10, 0.0, 5.0]) == pytest.approx(1.0)
        assert payback_period([-100.0, 0.0, 150.0]) == pytest.approx(1 + 100 / 150)
        assert payback_period([-100.0, 0.0]) is None


class TestDiscountedPayback:
    def test_discounted_payback_hand_computed(self):
        # @10%：折现 [-1000, 500, 500] → 第 2 年末 = 0 → 2.0 年
        assert discounted_payback_period([-1000, 550, 605], 0.10) == pytest.approx(2.0)

    def test_discounted_payback_never_recovered(self):
        assert discounted_payback_period([-1000, 100, 100], 0.10) is None


class TestCashflowStreams:
    def test_build_full_stream(self):
        stream = build_cashflow_stream(capex_cny=100.0, opex_annual_cny=5.0)
        assert len(stream) == 31  # 第 0 期 + 30 年
        assert stream[0] == pytest.approx(-100.0)
        assert all(v == pytest.approx(-5.0) for v in stream[1:])

    def test_build_full_stream_salvage(self):
        stream = build_cashflow_stream(capex_cny=100.0, opex_annual_cny=5.0, salvage_cny=20.0)
        assert stream[-1] == pytest.approx(15.0)  # −5 + 20

    def test_incremental_stream(self):
        baseline = {"capex_cny": 0.0, "opex_annual_cny": 30.0}
        retrofit = {"capex_cny": 50.0, "opex_annual_cny": 20.0}
        stream = incremental_cashflow_stream(retrofit, baseline)
        assert stream[0] == pytest.approx(-50.0)  # 增量投资
        assert all(v == pytest.approx(10.0) for v in stream[1:])  # 年省费用


class TestCalibers:
    def test_full_caliber_npv(self):
        # 全量口径：CF0 = -100，年成本 5 × 30 年 → NPV < 0（无收益侧）
        m = full_financial_metrics({"capex_cny": 100.0, "opex_annual_cny": 5.0}, 0.05)
        assert m.caliber == "full"
        assert m.npv_cny == pytest.approx(-100.0 - 5.0 * 15.372451, rel=1e-4)
        assert m.irr is None  # 纯成本流无符号变化
        assert m.payback_years is None

    def test_incremental_vs_do_nothing(self):
        # 改造增量口径：CF0 = -50，年省 10 × 30 年
        baseline = {"capex_cny": 0.0, "opex_annual_cny": 30.0}
        retrofit = {"capex_cny": 50.0, "opex_annual_cny": 20.0}
        m = retrofit_financial_metrics(retrofit, baseline, 0.05)
        assert m.caliber == "incremental"
        assert m.total_investment_cny == pytest.approx(50.0)
        assert m.annual_net_cny == pytest.approx(10.0)
        # 静态回收期 = 50/10 = 5.0 年
        assert m.payback_years == pytest.approx(5.0)
        # NPV @5% = -50 + 10 × PVIFA(5%,30) = -50 + 153.7245 = 103.72
        assert m.npv_cny == pytest.approx(-50.0 + 10.0 * 15.372451, rel=1e-4)
        # IRR：50 = 10·PVIFA(r,30) → r ≈ 19.9%（PVIFA(20%,30) ≈ 4.978 < 5）
        assert m.irr is not None and 0.19 < m.irr < 0.20
        # 动态回收期 > 静态（折现拉长回收）
        assert m.discounted_payback_years is not None
        assert m.discounted_payback_years > m.payback_years

    def test_incremental_missing_key_raises(self):
        with pytest.raises(ValueError, match="opex_annual_cny"):
            retrofit_financial_metrics(
                {"capex_cny": 1.0}, {"capex_cny": 0.0, "opex_annual_cny": 1.0}, 0.05
            )

    def test_metrics_dataclass_fields(self):
        m = full_financial_metrics({"capex_cny": 1.0, "opex_annual_cny": 0.1}, 0.05)
        assert isinstance(m, FinancialMetrics)
        assert m.horizon_years == 30
