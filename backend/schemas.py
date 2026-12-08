"""
schemas.py

Request and response models for the valuation API. The TypeScript mirrors
live in frontend/types.ts; keep the two in sync field for field.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------


class ValuationRequest(BaseModel):
    """Assumptions for a (re)valuation. Leave an assumption unset (null) to
    use the company-specific default derived from its own filings; the
    response reports the value actually used and where it came from."""

    # Unknown fields (e.g. the API-key overrides older clients sent) are
    # ignored: keys are read only from the backend's own environment.
    model_config = ConfigDict(extra="ignore")

    cik: str | None = Field(
        None,
        pattern=r"^\d{1,10}$",
        description=(
            "SEC CIK, digits only. Optional: by default the backend resolves it from the ticker via SEC's "
            "own mapping file. Provide it only if auto-resolution fails or picks the wrong entity."
        ),
    )
    near_term_growth: float | None = Field(
        None,
        ge=-0.5,
        le=1.5,
        description=(
            "Year-1 revenue growth; growth fades linearly to terminal growth by the last explicit year. "
            "Default: the median next-year growth of companies of the same size and recent growth (and, with "
            "sentiment_mode 'apply', market valuation)."
        ),
    )
    target_fcf_margin: float | None = Field(
        None,
        ge=-0.5,
        le=0.8,
        description=(
            "Free cash flow margin reached in the last explicit year (the path starts at today's margin). "
            "Default: the company's current FCF margin, or, if it isn't FCF-positive, the median margin five "
            "years later for companies of its size and margin."
        ),
    )
    terminal_growth: float = Field(0.025, ge=-0.01, le=0.05, description="Perpetual growth after the explicit window.")
    projection_years: int | None = Field(
        None, ge=3, le=15, description="Explicit forecast length. Default: 5, 7 or 10 years depending on growth."
    )
    treat_sbc_as_expense: bool = Field(
        True, description="Deduct stock-based compensation from free cash flow (recommended)."
    )
    n_trials: int = Field(5000, ge=100, le=20_000, description="Monte Carlo trial count.")
    sentiment_mode: Literal["apply", "inform"] = Field(
        "apply",
        description=(
            "'apply': the market's valuation of the company (public float / revenue) informs the default "
            "near-term growth, as tested out of sample. 'inform': market signals are reported but change nothing."
        ),
    )


# ---------------------------------------------------------------------------
# Response
# ---------------------------------------------------------------------------


class DemoModeFlags(BaseModel):
    financials: bool
    market_data: bool
    risk_free_rate: bool
    market_data_reason: str | None = Field(
        None,
        description=(
            "Why market_data is demo: 'no_api_key', 'rate_limited', 'premium_endpoint', 'invalid_response', "
            "'request_failed', or a financials reason when the consistency guard switched both sources to demo. "
            "None when live."
        ),
    )
    financials_reason: str | None = Field(
        None, description="Why financials is demo: 'fetch_failed', 'no_usable_facts', or a market-data reason."
    )


AssumptionSource = Literal["user", "base_rate", "current", "adaptive", "default"]


class AppliedAssumptions(BaseModel):
    """The assumptions this response was actually computed with. The
    frontend uses these as the baseline for its instant slider preview."""

    near_term_growth: float
    near_term_growth_source: AssumptionSource
    target_fcf_margin: float
    target_fcf_margin_source: AssumptionSource
    terminal_growth: float
    projection_years: int
    projection_years_source: AssumptionSource
    treat_sbc_as_expense: bool
    n_trials: int


class CompanyDefaults(BaseModel):
    """What each assumption defaults to for this company (so the UI can
    offer a reset and show how far a user's setting is from the default).
    Near-term growth is the base rate for companies of the same size and
    recent growth; the target margin is today's margin, or the base rate
    when the company isn't FCF-positive."""

    near_term_growth: float
    target_fcf_margin: float
    target_fcf_margin_source: Literal["current", "base_rate"]
    projection_years: int


class WACCBreakdown(BaseModel):
    wacc: float
    cost_of_equity: float
    cost_of_debt_pre_tax: float
    cost_of_debt_after_tax: float
    risk_free_rate: float
    beta: float = Field(description="The beta in the cost of equity: adjusted toward 1.0, then bounded.")
    reported_beta: float = Field(description="The measured (or provider-reported) beta, before adjusting.")
    equity_risk_premium: float
    debt_weight: float
    equity_weight: float


class CompanyMetrics(BaseModel):
    recent_revenue_growth: float | None = Field(None, description="Latest fiscal year's YoY revenue growth.")
    historical_revenue_cagr: float
    growth_anchor: float = Field(
        description="Recency-weighted average YoY growth: the company's recent growth. The default near-term "
        "growth is the base rate for companies with this recent growth and size (company_defaults)."
    )
    growth_volatility: float = Field(
        description="Std. dev. of the company's YoY growth: one input of the Monte Carlo growth spread "
        "(monte_carlo.growth_sd, from base rates)."
    )
    current_fcf_margin: float | None = Field(None, description="Revenue-weighted over the last 3 fiscal years.")
    fcf_basis: str = Field(description="'cfo_capex_sbc', 'cfo_capex', 'nopat_proxy' or 'unavailable'.")
    rule_of_40: float | None = Field(None, description="(Recent growth + current FCF margin) x 100.")


class FanChartPoint(BaseModel):
    percentile: str
    value_per_share: float


class MonteCarloSummary(BaseModel):
    n_trials: int
    n_valid: int
    growth_sd: float
    margin_sd: float
    beta_sd: float
    terminal_growth_sd: float


class PipelineBreakdown(BaseModel):
    """Every intermediate value from revenue to value per share, so the UI
    can show the whole calculation (including the equity bridge)."""

    base_revenue: float = Field(description="Last reported fiscal-year revenue.")
    base_fiscal_year: int
    final_year_revenue: float
    starting_fcf_margin: float
    final_year_fcf: float
    projection_years: int
    pv_fcf: float
    terminal_fcf_margin: float = Field(
        0.0,
        description=(
            "FCF margin in the terminal value: the final year's plus the growth reinvestment that growth at the "
            "terminal rate no longer needs."
        ),
    )
    reinvestment: float = Field(
        0.0, description="Share of revenue spent on growth today (after-tax operating margin - FCF margin)."
    )
    reinvestment_growth: float = Field(0.0, description="The annual revenue growth that spending funded.")
    terminal_value: float
    pv_terminal: float
    terminal_value_share: float = Field(description="PV of terminal value / enterprise value.")
    enterprise_value: float
    cash_and_investments: float
    total_debt: float
    minority_interest: float
    balance_sheet_as_of: str | None
    equity_value: float
    diluted_shares: float
    shares_source: Literal["sec_diluted", "sec_cover_page", "market_data"]
    shares_as_of: str | None


class ValuationCrossCheck(BaseModel):
    gordon_growth_value_per_share: float
    exit_multiple_value_per_share: float
    exit_multiple_assumed: float = Field(description="Generic EV/Revenue exit multiple (a stated assumption).")
    current_market_enterprise_value: float = Field(
        description="Market cap + debt + minority interest - cash and investments."
    )
    current_market_ev_revenue_multiple: float = Field(description="Current enterprise value / last FY revenue.")


class MarketExpectations(BaseModel):
    """Reverse DCF: what today's price implies, each solved holding every
    other assumption at its applied value."""

    window_years: int = Field(
        10,
        description=(
            "Forecast length the implied figures are solved on: at least 10 years, so a price that assumes long "
            "growth isn't read as growth that must all happen in five."
        ),
    )
    implied_near_term_growth: float | None = Field(
        None,
        description=(
            "Year-1 revenue growth (fading to terminal growth over `window_years`) at which value per share "
            "equals the current price. None when no rate in [-50%, +150%] reproduces the price."
        ),
    )
    implied_revenue_growth: float | None = Field(
        None, description="Average annual revenue growth over `window_years` on that implied path."
    )
    model_revenue_growth: float = Field(
        0.0,
        description=(
            "Average annual revenue growth over `window_years` in the base case (the forecast, then terminal growth)."
        ),
    )
    implied_target_margin: float | None = Field(
        None,
        description=(
            "Target FCF margin at which value per share equals the price, over `window_years` at the applied "
            "near-term growth. None outside [-100%, +100%]."
        ),
    )


class HistoricalFinancials(BaseModel):
    fiscal_years: list[int]
    period_ends: list[str]
    revenue: list[float]
    operating_income: list[float | None]
    free_cash_flow: list[float | None]
    fcf_margin: list[float | None]
    historical_revenue_cagr: float


class TrajectoryPoint(BaseModel):
    year_label: str
    revenue: float
    free_cash_flow: float | None
    is_projected: bool


class SensitivityPoint(BaseModel):
    wacc: float
    terminal_growth: float
    value_per_share: float


class Sensitivities(BaseModel):
    """d(value per share)/d(assumption) at the base case, per 1.0 of the
    assumption (so per 1 percentage point, divide by 100). Lets the
    frontend estimate the effect of a slider move before the backend
    answers."""

    near_term_growth: float
    target_fcf_margin: float
    terminal_growth: float
    equity_risk_premium: float = Field(
        0.0, description="Through the cost of equity (beta x equity weight of the WACC)."
    )


class RegimeReading(BaseModel):
    series: str = Field(description="FRED series id.")
    label: str
    unit: str
    value: float
    as_of: str
    percentile: float | None = Field(description="Share of trading days since 2009 with a lower value (0-1).")
    reading: str = Field(description="Where today's value sits in that history, e.g. 'calm', 'normal', 'wide'.")


class EquityRiskPremium(BaseModel):
    """The market's price of risk (roadmap channel A)."""

    constant: float = Field(description="The fixed premium used without market signals.")
    published: float | None = Field(
        description="Damodaran's implied equity risk premium for the S&P 500, as last published (monthly)."
    )
    published_as_of: str | None
    nowcast: float | None = Field(
        description="The published value moved by the changes since in credit spread, 10-year yield and VIX."
    )
    as_of: str | None = Field(description="Date of the latest input to the nowcast.")
    applied: bool = Field(description="True when the nowcast is the premium in the discount rate.")


class MarketSignals(BaseModel):
    """What the market says, next to what the filings say."""

    mode: Literal["apply", "inform"]
    public_float: float | None = Field(
        description="Market value of non-affiliate shares at the latest 10-K's second fiscal quarter (USD)."
    )
    public_float_as_of: str | None
    float_to_revenue: float | None = Field(description="Public float / latest annual revenue.")
    growth_without_market: float = Field(description="Base-rate near-term growth from size and recent growth alone.")
    growth_with_market: float | None = Field(
        description="The same, also conditioned on the market multiple (None without a believable public float)."
    )
    applied: bool = Field(description="True when the market multiple set the default near-term growth.")
    float_ignored: bool = Field(
        False,
        description="True when the public float isn't used: more than 300 times the company's largest annual "
        "revenue, or more than $10 trillion, which is most often a scaling mistake in the filing (see data_warnings).",
    )
    equity_risk_premium: EquityRiskPremium
    regime: list[RegimeReading] = Field(
        description="Market regime readings, for context only: they didn't improve forecasts, so change nothing."
    )


class ValuationResponse(BaseModel):
    ticker: str
    company_name: str | None
    company_current_price: float
    price_as_of_date: str | None = Field(
        None, description="Trading day the price reflects (Alpha Vantage GLOBAL_QUOTE: latest daily close)."
    )
    demo_mode: DemoModeFlags
    assumptions: AppliedAssumptions
    company_defaults: CompanyDefaults
    wacc: WACCBreakdown
    metrics: CompanyMetrics
    base_case_value_per_share: float
    implied_margin_of_safety: float = Field(description="(base case value - price) / price.")
    fan_chart: list[FanChartPoint]
    monte_carlo: MonteCarloSummary
    pipeline: PipelineBreakdown
    cross_check: ValuationCrossCheck
    market_expectations: MarketExpectations
    historical_financials: HistoricalFinancials
    trajectory: list[TrajectoryPoint]
    sensitivity_grid: list[SensitivityPoint]
    sensitivities: Sensitivities
    market_signals: MarketSignals
    data_warnings: list[str]


class ConfigStatus(BaseModel):
    alpha_vantage_configured: bool
    fred_configured: bool


class IngestionRunInfo(BaseModel):
    job: str  # "ticker_map", "sec", "market" or "macro"
    status: str
    started_at: str
    finished_at: str | None
    items_ok: int
    items_failed: int
    detail: str | None


class DataStatus(BaseModel):
    """What the point-in-time store holds and how it is kept fresh."""

    scheduler_enabled: bool
    next_scheduled_run: str | None
    refresh_on_request: bool
    counts: dict[str, int]
    risk_free_rate_date: str | None
    alpha_vantage_calls_today: int
    alpha_vantage_daily_limit: int
    recent_runs: list[IngestionRunInfo]
