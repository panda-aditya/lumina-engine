# Contributing to Lumina Engine

Thanks for your interest — this started as a solo quantitative finance portfolio project, so the workflow below is intentionally lightweight.

## Getting started
1. Fork the repo and clone your fork.
2. Follow [docs/setup.md](docs/setup.md) to get both the backend and frontend running locally.
3. Create a branch: `git checkout -b feature/short-description` or `fix/short-description`.

## Before opening a pull request
- **Backend:** run `pytest test_valuation.py -v` from `backend/` — all 23 tests must pass. New logic (especially anything touching the valuation math) should ship with a regression test, not just a passing existing suite — that's how most of the fixes in [CHANGELOG.md](CHANGELOG.md) were caught in the first place.
- **Frontend:** run `npm run build` and `npm run lint` from `frontend/` — both must be clean.
- Keep functions type-hinted (Python) / typed (TypeScript). Backend modules follow PEP 257 docstrings.

## Commit messages
Conventional, short, imperative:
```
feat: add exit-multiple cross-check to DCF
fix: correct GLOBAL_QUOTE parsing for live price
docs: add API examples for /api/config
test: add regression test for margin floor logic
```

## Reporting issues
Open a GitHub issue with: what you expected, what happened instead, and — for anything valuation-related — the ticker and slider values you used, since the model's output is highly assumption-sensitive.

## Scope
This is a general-purpose operating-company DCF tool. It's intentionally not trying to value banks, REITs, or insurers (different frameworks entirely), and SaaS-style KPI sliders (churn, NRR) are best treated as general growth-quality dials for non-SaaS tickers rather than literal reported figures.
