# Deployment

Lumina can run two ways:

| | GitHub Pages (static site) | Full app (backend + frontend) |
|---|---|---|
| Cost | Free | Free to run yourself |
| Tickers | A fixed list, rebuilt each weekday | Any US SEC filer |
| Assumptions | Sliders estimated in the browser from the snapshot's sensitivities | Every change recomputed by the backend |
| Keys | One free Alpha Vantage key, stored as a GitHub secret | In `backend/.env`; or each visitor's own (below) |

## GitHub Pages

The workflow [`.github/workflows/pages.yml`](../.github/workflows/pages.yml) does three things:

1. installs the backend from its hash-pinned lockfile and runs it once (`backend/scripts/build_snapshots.py`) to value each ticker at default assumptions, in both market-signal modes. The equity risk premium (Damodaran's spreadsheet) and FRED series need no key;
2. builds the frontend as a static site that reads those snapshots (`NEXT_PUBLIC_STATIC_SNAPSHOTS=1`);
3. publishes it.

If a ticker's price can't be had on a build (the day's calls are spent, or a provider is down), the site keeps the price, price date and beta it published for that ticker last time, and values it again with today's filings and model, so a model change still reaches every company. The run shows a warning listing those tickers. The workflow reads the published snapshots from the site itself (`PREVIOUS_SNAPSHOTS_URL`); one that doesn't match the current format is not used.

It runs on every push to `main`, each weekday at 22:17 UTC (after the US close, to refresh prices), and on demand from the Actions tab.

### One-time setup

1. **Make the repository public**, or use a paid GitHub plan. GitHub Pages is free only for public repositories. To make it public: Settings → General → Danger Zone → Change visibility.
2. **Settings → Pages → Build and deployment → Source: GitHub Actions.**
3. **Get a free Alpha Vantage key** at <https://www.alphavantage.co/support/#api-key>. Add it under Settings → Secrets and variables → Actions → New repository secret, named `ALPHA_VANTAGE_API_KEY`. Without it the site publishes only the demo company, clearly marked as demo data.
4. Optional:
   - a secret `SEC_USER_AGENT` such as `Your Name you@example.com`: SEC asks automated clients for a contact address;
   - a variable `SNAPSHOT_TICKERS` such as `AAPL MSFT NVDA COST`. The free key allows 25 calls a day. Each ticker uses one: its monthly price series, which gives the latest close and, with the S&P 500's series (one more call a build), the company's beta. That is about 20 tickers. The default list is in `build_snapshots.py`.
5. **Merge to `main`**, or run the workflow from the Actions tab. The site appears at `https://<user>.github.io/<repository>/`.

### Custom domain

The live site is served at <https://lumina.adityapanda.dev/>. To serve it at a subdomain of your own:

1. At your domain's DNS provider, add a `CNAME` record: name `lumina` (the subdomain), value `<user>.github.io`. On Cloudflare, set it to **DNS only** (grey cloud): GitHub has to see the record itself to issue the HTTPS certificate.
2. Settings → Pages → Custom domain: enter the full name (`lumina.adityapanda.dev`) and save. GitHub checks the DNS record, then issues a certificate; once it has, tick **Enforce HTTPS**.
3. Run the workflow again (Actions → Deploy site → Run workflow), or push to `main`. `actions/configure-pages` now reports an empty base path, so the site is built for the domain's root instead of `/<repository>/`. Until that build is published, the old one is served under `/<repository>/` on the new domain, and the `github.io` address keeps redirecting to it.

The workflow deploys with GitHub Actions, so the domain is kept in the repository's Pages settings; a `CNAME` file in the repository is not used. Optionally, verify the domain under your account's Settings → Pages, so no other repository can claim the subdomain.

### Building it locally

From `backend/`:

```bash
ALPHA_VANTAGE_API_KEY=... python -m scripts.build_snapshots AAPL MSFT
```

Then from `frontend/`:

```bash
NEXT_PUBLIC_STATIC_SNAPSHOTS=1 NEXT_PUBLIC_BASE_PATH=/lumina-engine npm run build
```

Serve `frontend/out` under `/lumina-engine/` to view it. (The live site is served from its domain's root, with an empty base path; CI and this local build test it under a path, which also covers a fork deployed without a custom domain.) `npm run smoke` serves it and runs the browser smoke test that CI runs. For that test, `python -m scripts.build_snapshots --demo` is enough: it needs no key.

## Full app

See [setup.md](setup.md). Keys go in `backend/.env`:

- `ALPHA_VANTAGE_API_KEY` (free) for prices;
- `FRED_API_KEY` is optional: without it FRED's public CSV is used;
- SEC needs no key.

### Visitors' own keys

If the backend has no Alpha Vantage key (or its daily budget is spent), the control panel offers a field for a visitor's own free key. How it is handled:

- The browser keeps it in `sessionStorage`, so it is forgotten when the tab closes. It never goes in `localStorage`, the URL or the request body.
- The browser sends it with each valuation request in the `X-Alpha-Vantage-Key` header.
- The backend checks its format and uses it for that request's market-data call only. It never stores or logs it; a test checks both. The quote it fetches is stored like any other, so other visitors benefit.
- Keys are redacted from any logged error by the backend's log filter.

The field doesn't appear on the GitHub Pages site, which has no backend.
