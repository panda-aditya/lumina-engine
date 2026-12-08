/**
 * types.ts
 *
 * TypeScript mirrors of the backend's Pydantic models (backend/schemas.py).
 * Keep the two in sync field for field.
 */

export interface ValuationRequest {
  cik?: string;
  /** null = the median next-year growth of companies of the same size, recent growth and
   * (with sentiment_mode "apply") market valuation. */
  near_term_growth: number | null;
  /** null = the company's current FCF margin, or, if it isn't FCF-positive, the median
   * margin five years later for companies like it. */
  target_fcf_margin: number | null;
  terminal_growth: number;
  /** null = 5, 7 or 10 years depending on growth. */
  projection_years?: number | null;
  treat_sbc_as_expense: boolean;
  n_trials?: number;
  /** "apply": the market multiple informs the default growth; "inform": shown only. */
  sentiment_mode?: SentimentMode;
}

export type SentimentMode = "apply" | "inform";

/** The part of the request the ControlPanel controls. */
export type AssumptionInputs = Pick<
  ValuationRequest,
  "near_term_growth" | "target_fcf_margin" | "terminal_growth" | "treat_sbc_as_expense" | "sentiment_mode"
>;

export type AssumptionSource = "user" | "base_rate" | "current" | "adaptive" | "default";

export interface AppliedAssumptions {
  near_term_growth: number;
  near_term_growth_source: AssumptionSource;
  target_fcf_margin: number;
  target_fcf_margin_source: AssumptionSource;
  terminal_growth: number;
  projection_years: number;
  projection_years_source: AssumptionSource;
  treat_sbc_as_expense: boolean;
  n_trials: number;
}

export interface CompanyDefaults {
  near_term_growth: number;
  target_fcf_margin: number;
  target_fcf_margin_source: "current" | "base_rate";
  projection_years: number;
}

export interface WACCBreakdown {
  wacc: number;
  cost_of_equity: number;
  cost_of_debt_pre_tax: number;
  cost_of_debt_after_tax: number;
  risk_free_rate: number;
  beta: number;
  reported_beta: number;
  equity_risk_premium: number;
  debt_weight: number;
  equity_weight: number;
}

export interface CompanyMetrics {
  recent_revenue_growth: number | null;
  historical_revenue_cagr: number;
  growth_anchor: number;
  growth_volatility: number;
  current_fcf_margin: number | null;
  fcf_basis: "cfo_capex_sbc" | "cfo_capex" | "nopat_proxy" | "unavailable";
  rule_of_40: number | null;
}

export interface FanChartPoint {
  percentile: string;
  value_per_share: number;
}

export interface MonteCarloSummary {
  n_trials: number;
  n_valid: number;
  growth_sd: number;
  margin_sd: number;
  beta_sd: number;
  terminal_growth_sd: number;
}

export interface ConfigStatus {
  alpha_vantage_configured: boolean;
  fred_configured: boolean;
}

export interface DemoModeFlags {
  financials: boolean;
  market_data: boolean;
  risk_free_rate: boolean;
  market_data_reason: string | null;
  financials_reason: string | null;
}

export interface PipelineBreakdown {
  base_revenue: number;
  base_fiscal_year: number;
  final_year_revenue: number;
  starting_fcf_margin: number;
  final_year_fcf: number;
  projection_years: number;
  pv_fcf: number;
  /** FCF margin in the terminal value: the final year's, plus the growth spending that growth at the
   * terminal rate no longer needs. */
  terminal_fcf_margin: number;
  /** Share of revenue spent on growth today (after-tax operating margin − FCF margin). */
  reinvestment: number;
  /** The annual revenue growth that spending funded. */
  reinvestment_growth: number;
  terminal_value: number;
  pv_terminal: number;
  terminal_value_share: number;
  enterprise_value: number;
  cash_and_investments: number;
  total_debt: number;
  minority_interest: number;
  balance_sheet_as_of: string | null;
  /** Can be below zero; value per share is then shown as 0, with a data note. */
  equity_value: number;
  diluted_shares: number;
  shares_source: "sec_diluted" | "sec_cover_page" | "market_data";
  shares_as_of: string | null;
}

export interface ValuationCrossCheck {
  gordon_growth_value_per_share: number;
  exit_multiple_value_per_share: number;
  exit_multiple_assumed: number;
  current_market_enterprise_value: number;
  current_market_ev_revenue_multiple: number;
}

export interface MarketExpectations {
  /** Forecast length the implied figures are solved on: at least 10 years. */
  window_years: number;
  /** Next-year revenue growth, fading to terminal growth over window_years, at which value equals the price. */
  implied_near_term_growth: number | null;
  /** Average annual revenue growth over window_years on that implied path. */
  implied_revenue_growth: number | null;
  /** Average annual revenue growth over window_years in the base case. */
  model_revenue_growth: number;
  /** FCF margin by year window_years at which value equals the price. */
  implied_target_margin: number | null;
}

export interface HistoricalFinancials {
  fiscal_years: number[];
  period_ends: string[];
  revenue: number[];
  operating_income: (number | null)[];
  free_cash_flow: (number | null)[];
  fcf_margin: (number | null)[];
  historical_revenue_cagr: number;
}

export interface TrajectoryPoint {
  year_label: string;
  revenue: number;
  free_cash_flow: number | null;
  is_projected: boolean;
}

export interface SensitivityPoint {
  wacc: number;
  terminal_growth: number;
  value_per_share: number;
}

export interface Sensitivities {
  near_term_growth: number;
  target_fcf_margin: number;
  terminal_growth: number;
  /** Through the cost of equity. */
  equity_risk_premium: number;
}

/** The market's price of risk: Damodaran's implied ERP, nowcast to today. */
export interface EquityRiskPremium {
  constant: number;
  published: number | null;
  published_as_of: string | null;
  nowcast: number | null;
  as_of: string | null;
  /** True when the nowcast is the premium in the discount rate. */
  applied: boolean;
}

export interface RegimeReading {
  series: string;
  label: string;
  unit: string;
  value: number;
  as_of: string;
  /** Share of trading days since 2009 with a lower value (0-1). */
  percentile: number | null;
  reading: string;
}

export interface MarketSignals {
  mode: SentimentMode;
  public_float: number | null;
  public_float_as_of: string | null;
  float_to_revenue: number | null;
  growth_without_market: number;
  growth_with_market: number | null;
  applied: boolean;
  /** The filed float isn't used: over 300x the largest revenue (or over $10 trillion), most often a
   * scaling mistake in the filing. Absent from snapshots published before it existed. */
  float_ignored?: boolean;
  equity_risk_premium: EquityRiskPremium;
  /** Context only: these didn't improve forecasts, so they change nothing. */
  regime: RegimeReading[];
}

export interface ValuationResponse {
  ticker: string;
  company_name: string | null;
  company_current_price: number;
  price_as_of_date: string | null;
  demo_mode: DemoModeFlags;
  assumptions: AppliedAssumptions;
  company_defaults: CompanyDefaults;
  wacc: WACCBreakdown;
  metrics: CompanyMetrics;
  base_case_value_per_share: number;
  implied_margin_of_safety: number;
  fan_chart: FanChartPoint[];
  monte_carlo: MonteCarloSummary;
  pipeline: PipelineBreakdown;
  cross_check: ValuationCrossCheck;
  market_expectations: MarketExpectations;
  historical_financials: HistoricalFinancials;
  trajectory: TrajectoryPoint[];
  sensitivity_grid: SensitivityPoint[];
  sensitivities: Sensitivities;
  market_signals: MarketSignals;
  data_warnings: string[];
}
