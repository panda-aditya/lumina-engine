# Contributing to Lumina Engine

Thanks for your interest — this started as a solo quantitative finance portfolio project, so the workflow below is intentionally lightweight.

## Getting started
1. Fork the repo and clone your fork.
2. Follow [docs/setup.md](docs/setup.md) to get both the backend and frontend running locally.
3. Create a branch: `git checkout -b feature/short-description` or `fix/short-description`.

## Before opening a pull request
- **Backend:** from `backend/`, with `requirements-dev.txt` installed: `pytest`, `ruff check .` and `ruff format --check .` must all be clean. New logic, especially anything touching the valuation math, ships with a regression test. Parser changes need a golden-file test against a recorded filing (`scripts/record_sec_fixtures.py`) with expected values taken from the 10-K.
- **Frontend:** from `frontend/`: `npm test`, `npm run lint` and `npm run build` must all be clean.
- If you change `backend/schemas.py`, update `frontend/types.ts` and `docs/api.md` in the same PR.
- New data sources go in `backend/providers/` as an `HttpProvider` subclass that returns data or raises `ProviderError`, never demo data. Store what it returns in `backend/store/` with the date it became public, add an ingestion job in `jobs/ingest.py`, and test it with a fake HTTP function (see `tests/test_providers.py`); tests never use the network.
- Schema changes are a new entry at the end of `MIGRATIONS` in `store/schema.py`; never edit an existing one.
- Changes to the forecast (growth anchor, fade, margins, Monte Carlo spreads) are measured, not asserted. Re-run `python -m evaluation.backtest` and put the change in MAE and P10–P90 coverage against [the published baseline](docs/evaluation-baseline.md) in the PR. Never edit `evaluation/universe_2018.csv` to improve a result.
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
Open a GitHub issue with: what you expected, what happened instead, and, for anything valuation-related, the ticker and assumption values you used (the response's `assumptions` object has them all), since the model's output is highly assumption-sensitive.

## Scope
This is a general-purpose operating-company DCF tool. It's intentionally not trying to value banks, REITs or insurers, which need different frameworks. Planned work is in [docs/audit-and-sentiment-roadmap.md](docs/audit-and-sentiment-roadmap.md).
