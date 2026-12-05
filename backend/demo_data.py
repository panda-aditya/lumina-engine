"""
demo_data.py

Clearly flagged synthetic data, used when a live source has never been
available for a request. The demo financials and the demo market data
describe the same fictional company ("Demo SaaS Co."), so the consistency
guard in valuation_service.py can always switch both together.
"""

from __future__ import annotations

from models import BalanceSheet, FinancialHistory, MarketSnapshot

DEMO_RISK_FREE_RATE = 0.042  # a typical recent 10-year Treasury yield
DEMO_SHARES = 333_000_000
DEMO_PRICE = 118.50


def demo_financial_history(reason: str = "fetch_failed") -> FinancialHistory:
    """Synthetic financials shaped like a mid-growth public SaaS company,
    scaled to match `demo_market_snapshot()`."""
    revenue = [362.3e6, 603.5e6, 1_029.0e6, 1_675.1e6, 2_128.4e6, 2_684.0e6]
    op_margin = [-0.02, -0.01, -0.02, -0.03, -0.01, 0.02]
    cfo_margin = [0.15, 0.18, 0.25, 0.25, 0.31, 0.32]
    sbc_ratio = [0.12, 0.13, 0.16, 0.21, 0.22, 0.21]
    return FinancialHistory(
        fiscal_years=list(range(2020, 2026)),
        revenue=revenue,
        is_demo_data=True,
        period_ends=[f"{y}-12-31" for y in range(2020, 2026)],
        operating_income=[r * m for r, m in zip(revenue, op_margin, strict=True)],
        operating_cash_flow=[r * m for r, m in zip(revenue, cfo_margin, strict=True)],
        capex=[r * 0.04 for r in revenue],
        stock_based_comp=[r * s for r, s in zip(revenue, sbc_ratio, strict=True)],
        balance_sheet=BalanceSheet(as_of="2025-12-31", cash_and_investments=3.2e9, total_debt=0.75e9),
        diluted_shares=DEMO_SHARES,
        shares_as_of="2025-12-31",
        shares_source="sec_diluted",
        company_name="Demo SaaS Co.",
        demo_reason=reason,
    )


def demo_market_snapshot(reason: str = "no_api_key") -> MarketSnapshot:
    return MarketSnapshot(
        price=DEMO_PRICE,
        market_cap=DEMO_PRICE * DEMO_SHARES,
        shares_outstanding=DEMO_SHARES,
        beta=1.15,
        is_demo_data=True,
        demo_reason=reason,
    )
