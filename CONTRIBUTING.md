# Contributing to Lumina Engine

Thanks for your interest — this started as a solo quantitative finance portfolio project, so the workflow below is intentionally lightweight.

## Getting started
1. Fork the repo and clone your fork.
2. Follow [docs/setup.md](docs/setup.md) to get both the backend and frontend running locally.
3. Create a branch: `git checkout -b feature/short-description` or `fix/short-description`.

## Before opening a pull request
- **Backend:** from `backend/`, with `requirements-dev.lock` installed (`pip install --require-hashes -r requirements-dev.lock`): `pytest`, `ruff check .`, `ruff format --check .` and `mypy .` must all be clean. New logic, especially anything touching the valuation math, ships with a regression test. Parser changes need a golden-file test against a recorded filing (`scripts/record_sec_fixtures.py`) with expected values taken from the 10-K.
- **Dependencies:** edit `backend/requirements.txt` (runtime) or `requirements-dev.txt` (tools), then run `./scripts/lock.sh` from `backend/` (needs [uv](https://docs.astral.sh/uv/)) and commit the regenerated `.lock` files with it. CI installs only from the lockfiles.
- **Frontend:** from `frontend/`: `npm test`, `npm run lint` and `npm run build` must all be clean. If you touch the static site, run the smoke test too ([docs/deployment.md](docs/deployment.md#building-it-locally)).
- If you change `backend/schemas.py`, update `frontend/types.ts` and `docs/api.md` in the same PR.
- New data sources go in `backend/providers/` as an `HttpProvider` subclass that returns data or raises `ProviderError`, never demo data. Store what it returns in `backend/store/` with the date it became public, add an ingestion job in `jobs/ingest.py`, and test it with a fake HTTP function (see `tests/test_providers.py`); tests never use the network.
- Schema changes are a new entry at the end of `MIGRATIONS` in `store/schema.py`; never edit an existing one.
- Changes to the forecast (growth anchor, base rates, fade, margins, Monte Carlo spreads) are measured, not asserted. Re-run `python -m evaluation.backtest` and put the change in MAE and P10–P90 coverage against the current results ([base-rates.md](docs/base-rates.md)) in the PR. Never edit `evaluation/universe_2018.csv` to improve a result.
- The confirmation half of the universe has been used once (for the base rates). The 150-company holdout (`evaluation/universe_2018_holdout.csv`) has been used once (for the market multiple). Choose between variants on the main universe (`--half dev`), and judge the final choice on fiscal years filed since, not on either again.
- A new sentiment signal has to beat the base rates with the market multiple, out of sample, before it can change a valuation. Until then it is shown for context or left out; [docs/sentiment.md](docs/sentiment.md) shows the tests.
- Refitting `base_rates.json` (`python -m jobs.base_rates --fetch --refresh`) is a model change: re-run the backtest, update the golden values in `tests/test_api.py`, and note it in the CHANGELOG. Never hand-edit the tables.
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
