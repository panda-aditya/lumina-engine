/**
 * types.ts
 *
 * TypeScript mirrors of the FastAPI backend's Pydantic request/response
 * models (see backend/main.py). Kept in exact field-for-field sync with
 * the backend so a schema change on one side is easy to spot on the other.
 */

export interface ValuationRequest {
  cik?: string;
  alpha_vantage_key?: string;
  fred_api_key?: string;
  sec_user_agent?: string;

  target_fcf_margin: number;
  gross_churn_annual: number;
  terminal_growth: number;
  expansion_revenue_annual: number;
  new_logo_growth_rate_annual: number;
  cac: number;
  arpu_annual: number;
  gross_margin: number;
  n_trials: number;
  projection_months: number;
}

export interface WACCBreakdown {
  wacc: number;
  cost_of_equity: number;
  cost_of_debt_after_tax: number;
  risk_free_rate: number;
  beta: number;
  equity_risk_premium: number;
}

export interface MetricsSummary {
  net_revenue_retention: number;
  gross_logo_churn_annual: number;
  cac_payback_months: number;
  rule_of_40: number;
}

export interface FanChartPoint {
  percentile: string;
  value_per_share: number;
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
  starting_mrr: number;
  final_year_arr: number;
  pv_fcf: number;
  pv_terminal: number;
  projection_years: number;
}

export interface ValuationCrossCheck {
  gordon_growth_value_per_share: number;
  exit_multiple_value_per_share: number;
  exit_multiple_assumed: number;
  current_market_ev_revenue_multiple: number;
  implied_terminal_growth: number | null;
}

export interface HistoricalFinancials {
  fiscal_years: number[];
  revenue: number[];
  historical_revenue_cagr: number;
}

export interface TrajectoryPoint {
  year_label: string;
  revenue: number;
  is_projected: boolean;
}

export interface SensitivityPoint {
  wacc: number;
  terminal_growth: number;
  value_per_share: number;
}

export interface ValuationResponse {
  ticker: string;
  company_current_price: number;
  price_as_of_date: string | null;
  demo_mode: DemoModeFlags;
  wacc: WACCBreakdown;
  metrics: MetricsSummary;
  base_case_value_per_share: number;
  fan_chart: FanChartPoint[];
  implied_margin_of_safety: number;
  pipeline: PipelineBreakdown;
  cross_check: ValuationCrossCheck;
  historical_financials: HistoricalFinancials;
  trajectory: TrajectoryPoint[];
  sensitivity_grid: SensitivityPoint[];
}

/** Convenience type: the subset of ValuationRequest the ControlPanel sliders control. */
export type AssumptionInputs = Pick<
  ValuationRequest,
  "target_fcf_margin" | "gross_churn_annual" | "terminal_growth"
>;
