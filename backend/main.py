"""
main.py

FastAPI application exposing the SaaS MRR valuation engine to the Next.js
frontend. External data (SEC EDGAR / Alpha Vantage / FRED) is cached
in-memory per ticker so that slider-driven recalculations only re-run the
fast, vectorized valuation math — not the slow, rate-limited network calls.

API keys (Alpha Vantage, FRED) live in the backend's environment — via a
`.env` file (see `.env.example`) or real environment variables — not in
the request body or the frontend. A request-level override still exists
for flexibility, but the intended path is: configure the backend once,
and the frontend never needs to know a key exists at all.
"""

from __future__ import annotations

import os
import time
from typing import Optional

import numpy as np
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from api_clients import AlphaVantageClient, FREDClient, SECEdgarClient, TickerCIKClient
from financial_models import DEFAULT_EQUITY_RISK_PREMIUM, calculate_wacc
from monte_carlo import MonteCarloSimulator
from valuation_engine import (
    DEFAULT_EV_REVENUE_EXIT_MULTIPLE,
    CohortDecayModel,
    DCFValuationModel,
    MRRProjectionEngine,
    SaaSMetrics,
    compute_adaptive_projection_months,
    compute_current_operating_margin,
    compute_effective_target_margin,
    compute_historical_revenue_cagr,
    solve_implied_terminal_growth,
)

load_dotenv()  # populates os.environ from a local .env file if present; no-op otherwise

# Backend-configured defaults. A request can still override these (useful
# for testing multiple keys), but the primary, intended path is: set these
# once via .env, and every request automatically gets live data with zero
# frontend involvement.
DEFAULT_ALPHA_VANTAGE_KEY = os.environ.get("ALPHA_VANTAGE_API_KEY", "")
DEFAULT_FRED_API_KEY = os.environ.get("FRED_API_KEY", "")
DEFAULT_SEC_USER_AGENT = os.environ.get("SEC_USER_AGENT", "Lumina-Engine contact@example.com")

app = FastAPI(title="SaaS MRR Trajectory & Valuation Modeler API", version="1.0.0")

# Strict CORS: only the Next.js dev/prod origins are allowed to call this
# API. Add your deployed frontend's URL here before shipping to production.
ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# In-memory cache of external data, keyed by "TICKER:CIK". A slider drag on
# the frontend changes only valuation assumptions, not the underlying
# company's reported financials or current price, so those are cached for
# _CACHE_TTL_SECONDS to keep slider recalculations fast and to stay well
# under Alpha Vantage's/FRED's rate limits.
_CACHE_TTL_SECONDS = 300
_external_data_cache: dict[str, tuple[float, dict]] = {}

# Singleton so the 24h ticker->CIK mapping cache (see TickerCIKClient) persists
# across requests instead of re-fetching SEC's ~1MB mapping file every time.
_ticker_cik_client = TickerCIKClient(user_agent="Lumina-Engine contact@example.com")


class ValuationRequest(BaseModel):
    """Request body for a (re)valuation. Every assumption field below maps
    directly to a ControlPanel slider on the frontend."""

    cik: Optional[str] = Field(
        None,
        description=(
            "SEC 10-digit CIK. Optional — if omitted, the backend resolves it "
            "automatically from the ticker via SEC's own mapping file. Provide "
            "this manually only as an override if auto-resolution fails or "
            "picks the wrong entity (e.g. dual-listed or recently renamed tickers)."
        ),
    )
    alpha_vantage_key: Optional[str] = Field(
        None,
        description=(
            "Optional per-request override. Normally left unset — the backend "
            "uses ALPHA_VANTAGE_API_KEY from its own environment/.env file."
        ),
    )
    fred_api_key: Optional[str] = Field(
        None,
        description=(
            "Optional per-request override. Normally left unset — the backend "
            "uses FRED_API_KEY from its own environment/.env file."
        ),
    )
    sec_user_agent: Optional[str] = Field(
        None,
        description="Optional override of the backend's configured SEC_USER_AGENT.",
    )

    target_fcf_margin: float = Field(0.25, ge=-0.5, le=0.6, description="Steady-state FCF margin assumption.")
    gross_churn_annual: float = Field(0.07, ge=0.0, le=0.5, description="Annual gross logo churn.")
    terminal_growth: float = Field(0.03, ge=0.0, le=0.06, description="DCF terminal (perpetuity) growth rate.")
    expansion_revenue_annual: float = Field(0.17, ge=0.0, le=0.6, description="Annual expansion revenue rate.")
    new_logo_growth_rate_annual: float = Field(0.18, ge=-0.2, le=1.0)
    cac: float = Field(14_000.0, gt=0, description="Blended customer acquisition cost, $.")
    arpu_annual: float = Field(38_000.0, gt=0, description="Average annual revenue per customer, $.")
    gross_margin: float = Field(0.80, ge=0.0, le=1.0)
    n_trials: int = Field(5000, ge=100, le=20_000, description="Monte Carlo trial count.")
    projection_months: int = Field(60, ge=12, le=120)


class WACCBreakdown(BaseModel):
    wacc: float
    cost_of_equity: float
    cost_of_debt_after_tax: float
    risk_free_rate: float
    beta: float
    equity_risk_premium: float


class MetricsSummary(BaseModel):
    net_revenue_retention: float
    gross_logo_churn_annual: float
    cac_payback_months: float
    rule_of_40: float


class FanChartPoint(BaseModel):
    percentile: str
    value_per_share: float


class DemoModeFlags(BaseModel):
    financials: bool
    market_data: bool
    risk_free_rate: bool
    market_data_reason: Optional[str] = Field(
        None,
        description=(
            "Why market_data is demo, if it is: 'no_api_key', 'rate_limited', "
            "'invalid_response', or 'request_failed'. None if market_data is live."
        ),
    )
    financials_reason: Optional[str] = Field(
        None, description="Why financials is demo, if it is: 'fetch_failed' or 'no_usable_facts'."
    )


class PipelineBreakdown(BaseModel):
    """Intermediate values through the valuation pipeline, exposed
    specifically so the frontend can render a transparent, honest
    step-by-step breakdown instead of fabricating illustrative numbers."""

    starting_mrr: float
    final_year_arr: float
    pv_fcf: float
    pv_terminal: float
    projection_years: int = Field(
        description=(
            "The actual explicit projection horizon used, in years. Not always 5 — "
            "see compute_adaptive_projection_months() for why a genuinely "
            "high-growth company gets a longer explicit window."
        )
    )


class ValuationCrossCheck(BaseModel):
    """Two independent terminal-value methods, plus the company's own
    actual current trading multiple, reported side by side so a single
    formula's sensitivity — or a generic assumption's mismatch with how
    the market is actually pricing this specific stock right now — is
    never presented as the whole story."""

    gordon_growth_value_per_share: float
    exit_multiple_value_per_share: float
    exit_multiple_assumed: float
    current_market_ev_revenue_multiple: float = Field(
        description=(
            "The company's actual current EV/Revenue, computed directly from its "
            "real market cap and trailing revenue — not a model output. A generic "
            "exit-multiple assumption (see exit_multiple_assumed) can differ sharply "
            "from this for a specific stock the market currently prices at a premium "
            "or discount to typical comps; showing both makes that gap visible "
            "instead of silently producing a headline number that looks 'wrong'."
        )
    )
    implied_terminal_growth: Optional[float] = Field(
        None,
        description=(
            "Reverse DCF: the perpetual growth rate that would make the model's "
            "value per share equal the current market price, holding WACC and margin "
            "at their center-case values. This is the 'expectations investing' "
            "technique — rather than asserting a single fair value, it answers 'what "
            "would I need to believe for today's price to make sense,' which you can "
            "then judge against the company's own historical growth and its peers. "
            "None if no solution exists in a sane search band (e.g. the price implies "
            "a growth rate at or above WACC, where Gordon growth diverges)."
        ),
    )


class HistoricalFinancials(BaseModel):
    """The company's own reported multi-year revenue history and the CAGR
    computed from it — this is what anchors the growth projection in real,
    company-specific data (see `compute_historical_revenue_cagr()`) rather
    than a generic assumption, and what generalizes the model beyond SaaS
    to any public company with reported financials."""

    fiscal_years: list[int]
    revenue: list[float]
    historical_revenue_cagr: float


class TrajectoryPoint(BaseModel):
    """One point on the historical-plus-projected revenue trajectory,
    exposed so the frontend can chart actuals transitioning into the
    forward projection in a single connected view."""

    year_label: str
    revenue: float
    is_projected: bool


class SensitivityPoint(BaseModel):
    """One cell of the WACC x terminal-growth sensitivity grid: how much
    the headline value per share would change under a different discount
    rate / terminal growth combination, holding everything else fixed."""

    wacc: float
    terminal_growth: float
    value_per_share: float


class ValuationResponse(BaseModel):
    ticker: str
    company_current_price: float
    price_as_of_date: Optional[str] = Field(
        None,
        description=(
            "The trading day the price reflects (YYYY-MM-DD), from Alpha Vantage's "
            "GLOBAL_QUOTE. This is a daily-close endpoint, not a real-time intraday "
            "feed, especially on the free tier — this date tells you exactly how "
            "current the price actually is rather than implying tick-by-tick freshness."
        ),
    )
    demo_mode: DemoModeFlags
    wacc: WACCBreakdown
    metrics: MetricsSummary
    base_case_value_per_share: float
    fan_chart: list[FanChartPoint]
    implied_margin_of_safety: float
    pipeline: PipelineBreakdown
    cross_check: ValuationCrossCheck
    historical_financials: HistoricalFinancials
    trajectory: list[TrajectoryPoint]
    sensitivity_grid: list[SensitivityPoint]


def _compute_sensitivity_grid(
    mrr_engine: MRRProjectionEngine,
    projection_months: int,
    historical_growth_annual: float,
    target_fcf_margin: float,
    starting_fcf_margin: Optional[float],
    shares_outstanding: float,
    center_wacc: float,
    center_terminal_growth: float,
) -> list[SensitivityPoint]:
    """Computes a small grid of value-per-share outcomes across a range of
    WACC and terminal-growth combinations, holding every other assumption
    fixed. A DCF's headline number is acutely sensitive to exactly these
    two inputs (the (WACC - g) spread in the terminal value formula in
    particular), so surfacing the grid — rather than only the single
    center-case number — is what lets a reader judge how much confidence
    the headline value actually deserves.

    Each grid point re-runs the full projection (not just the discounting
    step), because terminal growth is also the fade target the revenue
    trajectory converges toward — reusing a single MRR projection across
    different terminal-growth grid points would silently ignore that
    dependency.
    """
    wacc_grid = np.linspace(max(center_wacc - 0.03, 0.03), center_wacc + 0.03, 5)
    growth_grid = np.linspace(max(center_terminal_growth - 0.02, 0.0), center_terminal_growth + 0.02, 5)

    points: list[SensitivityPoint] = []
    for g in growth_grid:
        mrr_df = mrr_engine.project(
            projection_months, terminal_growth_annual=float(g), historical_growth_annual=historical_growth_annual
        )
        dcf_model = DCFValuationModel(
            wacc=center_wacc,
            terminal_growth=float(g),
            target_fcf_margin=target_fcf_margin,
            starting_fcf_margin=starting_fcf_margin,
        )
        for w in wacc_grid:
            if w <= g:
                continue
            result = dcf_model.value(mrr_df, shares_outstanding, wacc=float(w), terminal_growth=float(g))
            points.append(SensitivityPoint(wacc=float(w), terminal_growth=float(g), value_per_share=result.value_per_share))
    return points


def _get_external_data(ticker: str, cik: str, alpha_vantage_key: str, fred_key: str, user_agent: str) -> dict:
    """Fetches (or returns cached) SEC/Alpha Vantage/FRED data for a ticker."""
    cache_key = f"{ticker}:{cik}"
    now = time.time()
    if cache_key in _external_data_cache:
        cached_at, data = _external_data_cache[cache_key]
        if now - cached_at < _CACHE_TTL_SECONDS:
            return data

    sec_client = SECEdgarClient(user_agent)
    av_client = AlphaVantageClient(alpha_vantage_key or "")
    fred_client = FREDClient(fred_key or "")

    financials = sec_client.get_financial_history(cik)
    market = av_client.get_market_snapshot(ticker)
    risk_free_rate, rf_is_demo = fred_client.get_risk_free_rate()

    data = {
        "financials": financials,
        "market": market,
        "risk_free_rate": risk_free_rate,
        "risk_free_rate_is_demo": rf_is_demo,
    }
    _external_data_cache[cache_key] = (now, data)
    return data


@app.get("/api/health")
def health() -> dict:
    """Basic liveness check."""
    return {"status": "ok"}


class ConfigStatus(BaseModel):
    alpha_vantage_configured: bool
    fred_configured: bool


@app.get("/api/config", response_model=ConfigStatus)
def config_status() -> ConfigStatus:
    """Reports whether live-data API keys are configured in the backend's
    own environment — booleans only, the actual key values are never
    returned. Lets the frontend show a real status indicator instead of
    asking the user to paste keys into the browser."""
    return ConfigStatus(
        alpha_vantage_configured=bool(DEFAULT_ALPHA_VANTAGE_KEY),
        fred_configured=bool(DEFAULT_FRED_API_KEY),
    )


@app.post("/api/valuation/{ticker}", response_model=ValuationResponse)
def compute_valuation(ticker: str, request: ValuationRequest) -> ValuationResponse:
    """Computes (or recomputes) the full valuation for a ticker.

    Called on initial dashboard load and again on every ControlPanel slider
    adjustment. External data is cached (see `_get_external_data`); only the
    vectorized valuation math re-runs on each call, keeping this endpoint
    fast enough for real-time UI updates.
    """
    ticker = ticker.upper()

    resolved_cik = request.cik
    if not resolved_cik:
        resolved_cik = _ticker_cik_client.get_cik(ticker)
        if not resolved_cik:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"Could not automatically resolve a CIK for ticker '{ticker}'. "
                    "Provide 'cik' explicitly in the request as a manual override."
                ),
            )

    # Resolve effective credentials: an explicit per-request value wins if
    # given, otherwise fall back to what's configured in the backend's own
    # environment. This is the actual fix for keys "not working" from the
    # frontend — they now live here, not in a browser field.
    effective_av_key = request.alpha_vantage_key or DEFAULT_ALPHA_VANTAGE_KEY
    effective_fred_key = request.fred_api_key or DEFAULT_FRED_API_KEY
    effective_user_agent = request.sec_user_agent or DEFAULT_SEC_USER_AGENT

    try:
        data = _get_external_data(ticker, resolved_cik, effective_av_key, effective_fred_key, effective_user_agent)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Failed to fetch external data: {exc}") from exc

    financials = data["financials"]
    market = data["market"]
    risk_free_rate = data["risk_free_rate"]

    # Guard against exactly the bug that produced a $18,000+/share "MSFT"
    # valuation in testing: SEC EDGAR succeeded (real, correctly-scaled
    # revenue) while Alpha Vantage fell back to its generic demo snapshot
    # (a share count and price shaped for a much smaller company). Dividing
    # one company's real enterprise value by a different company's demo
    # share count produces a mathematically nonsensical per-share figure —
    # not a DCF bug, a data-consistency bug. If the two sources disagree on
    # demo status, force BOTH into the same matched, internally consistent
    # demo scenario rather than silently blending two different scales.
    demo_flags = (financials.is_demo_data, market.is_demo_data)
    if any(demo_flags) and not all(demo_flags):
        # Preserve whichever source's real failure reason triggered this,
        # so the response says e.g. "rate_limited" rather than a generic
        # "no_api_key" that would be misleading if a key *is* configured.
        trigger_reason = financials.demo_reason if financials.is_demo_data else market.demo_reason
        financials = SECEdgarClient._demo_financial_history(reason=trigger_reason or "fetch_failed")
        market = AlphaVantageClient._demo_market_snapshot(reason=trigger_reason or "no_api_key")

    if not financials.revenue or financials.revenue[-1] <= 0:
        raise HTTPException(status_code=422, detail="No usable revenue data available for this CIK.")

    saas = SaaSMetrics(
        gross_logo_churn_annual=request.gross_churn_annual,
        expansion_revenue_annual=request.expansion_revenue_annual,
        cac=request.cac,
        arpu_annual=request.arpu_annual,
        new_logo_growth_rate_annual=request.new_logo_growth_rate_annual,
        gross_margin=request.gross_margin,
    )

    wacc_result = calculate_wacc(risk_free_rate, market.beta, DEFAULT_EQUITY_RISK_PREMIUM)

    starting_mrr = financials.revenue[-1] / 12
    historical_growth_annual = compute_historical_revenue_cagr(financials.revenue)
    current_operating_margin = compute_current_operating_margin(
        revenue=financials.revenue[-1],
        cost_of_revenue=financials.cost_of_revenue[-1] if financials.cost_of_revenue else 0.0,
        sga=financials.sga[-1] if financials.sga else 0.0,
        r_and_d=financials.r_and_d[-1] if financials.r_and_d else 0.0,
    )
    # The margin ramp's target should never force an ALREADY-profitable
    # company to assume its own margins decline just because the slider's
    # generic default (25%) happens to sit below where it already is —
    # see compute_effective_target_margin() for the full reasoning.
    effective_target_fcf_margin = compute_effective_target_margin(request.target_fcf_margin, current_operating_margin)

    # Extend the explicit projection horizon for genuinely high-growth
    # companies — see compute_adaptive_projection_months() for the full
    # reasoning (a standard 5-year window structurally implies a low
    # terminal trading multiple for a company still compounding fast).
    effective_projection_months = compute_adaptive_projection_months(historical_growth_annual, request.projection_months)

    cohort_model = CohortDecayModel(saas.monthly_retention)
    mrr_engine = MRRProjectionEngine(cohort_model, saas, starting_mrr)
    mrr_df = mrr_engine.project(
        effective_projection_months,
        terminal_growth_annual=request.terminal_growth,
        historical_growth_annual=historical_growth_annual,
    )

    dcf_model = DCFValuationModel(
        wacc=wacc_result.wacc,
        terminal_growth=request.terminal_growth,
        target_fcf_margin=effective_target_fcf_margin,
        starting_fcf_margin=current_operating_margin,
    )
    base_case = dcf_model.value(mrr_df, market.shares_outstanding)
    exit_multiple_value = dcf_model.value_with_exit_multiple(
        mrr_df, market.shares_outstanding, DEFAULT_EV_REVENUE_EXIT_MULTIPLE
    )

    implied_terminal_growth = solve_implied_terminal_growth(
        mrr_engine=mrr_engine,
        projection_months=effective_projection_months,
        historical_growth_annual=historical_growth_annual,
        wacc=wacc_result.wacc,
        target_fcf_margin=effective_target_fcf_margin,
        starting_fcf_margin=current_operating_margin,
        shares_outstanding=market.shares_outstanding,
        target_price=market.price,
    )

    simulator = MonteCarloSimulator(
        base_saas=saas,
        starting_mrr=starting_mrr,
        shares_outstanding=market.shares_outstanding,
        beta=market.beta,
        risk_free_rate=risk_free_rate,
        historical_growth_annual=historical_growth_annual,
        months=effective_projection_months,
        starting_fcf_margin=current_operating_margin,
    )
    mc_result = simulator.run(
        n_trials=request.n_trials,
        target_fcf_margin=effective_target_fcf_margin,
        terminal_growth_center=request.terminal_growth,
    )

    revenue_series = financials.revenue
    yoy_growth = (
        (revenue_series[-1] - revenue_series[-2]) / revenue_series[-2]
        if len(revenue_series) > 1 and revenue_series[-2]
        else 0.20
    )
    rule_of_40 = (yoy_growth + effective_target_fcf_margin) * 100

    p50 = mc_result.percentiles.get("P50", float("nan"))
    margin_of_safety = (p50 - market.price) / market.price if market.price else float("nan")

    # Historical-plus-projected trajectory: actual reported fiscal years
    # first, then the forward annual revenue from the same MRR projection
    # already computed above — a single connected view of where the
    # historical-CAGR anchor came from and where the model projects into
    # the future.
    trajectory: list[TrajectoryPoint] = [
        TrajectoryPoint(year_label=str(year), revenue=rev, is_projected=False)
        for year, rev in zip(financials.fiscal_years, financials.revenue)
        if rev > 0
    ]
    last_historical_year = financials.fiscal_years[-1] if financials.fiscal_years else 0
    annual_projection = base_case.annual_projection
    for _, row in annual_projection.iterrows():
        trajectory.append(
            TrajectoryPoint(
                year_label=f"{int(last_historical_year + row['year'])}E",
                revenue=float(row["revenue"]),
                is_projected=True,
            )
        )

    sensitivity_grid = _compute_sensitivity_grid(
        mrr_engine=mrr_engine,
        projection_months=effective_projection_months,
        historical_growth_annual=historical_growth_annual,
        target_fcf_margin=effective_target_fcf_margin,
        starting_fcf_margin=current_operating_margin,
        shares_outstanding=market.shares_outstanding,
        center_wacc=wacc_result.wacc,
        center_terminal_growth=request.terminal_growth,
    )

    return ValuationResponse(
        ticker=ticker,
        company_current_price=market.price,
        price_as_of_date=market.price_as_of_date,
        demo_mode=DemoModeFlags(
            financials=financials.is_demo_data,
            market_data=market.is_demo_data,
            risk_free_rate=data["risk_free_rate_is_demo"],
            market_data_reason=market.demo_reason,
            financials_reason=financials.demo_reason,
        ),
        wacc=WACCBreakdown(
            wacc=wacc_result.wacc,
            cost_of_equity=wacc_result.cost_of_equity,
            cost_of_debt_after_tax=wacc_result.cost_of_debt_after_tax,
            risk_free_rate=wacc_result.risk_free_rate,
            beta=wacc_result.beta,
            equity_risk_premium=wacc_result.equity_risk_premium,
        ),
        metrics=MetricsSummary(
            net_revenue_retention=saas.net_revenue_retention,
            gross_logo_churn_annual=saas.gross_logo_churn_annual,
            cac_payback_months=saas.cac_payback_months,
            rule_of_40=rule_of_40,
        ),
        base_case_value_per_share=base_case.value_per_share,
        fan_chart=[FanChartPoint(percentile=k, value_per_share=v) for k, v in mc_result.percentiles.items()],
        implied_margin_of_safety=margin_of_safety,
        pipeline=PipelineBreakdown(
            starting_mrr=starting_mrr,
            final_year_arr=float(base_case.annual_projection["revenue"].iloc[-1]),
            pv_fcf=base_case.pv_fcf,
            pv_terminal=base_case.pv_terminal,
            projection_years=effective_projection_months // 12,
        ),
        cross_check=ValuationCrossCheck(
            gordon_growth_value_per_share=base_case.value_per_share,
            exit_multiple_value_per_share=exit_multiple_value,
            exit_multiple_assumed=DEFAULT_EV_REVENUE_EXIT_MULTIPLE,
            current_market_ev_revenue_multiple=(
                (market.price * market.shares_outstanding) / financials.revenue[-1]
                if financials.revenue[-1]
                else float("nan")
            ),
            implied_terminal_growth=implied_terminal_growth,
        ),
        historical_financials=HistoricalFinancials(
            fiscal_years=financials.fiscal_years,
            revenue=financials.revenue,
            historical_revenue_cagr=historical_growth_annual,
        ),
        trajectory=trajectory,
        sensitivity_grid=sensitivity_grid,
    )
