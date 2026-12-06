"""
evaluation/universe.py

The fixed evaluation universe: a seeded random sample of 300 US non-financial
operating companies with at least $1B of revenue in 2018, chosen from SEC
data alone. The rule was set before any backtest was run:

1. Revenue of at least $1B in SEC's CY2018 XBRL frame, for any of the
   parser's revenue tags at the time (`REVENUE_TAGS`; the largest value per
   filer).
2. Based in the US: the frame's location and the filer's business address
   are a US state or DC.
3. Not financial: an SIC code outside 6000-6799 (finance, insurance, real
   estate), which the model isn't designed for.
4. A domestic operating company: files 10-K/10-Q reports, not 20-F/40-F.
5. Candidates are shuffled with a fixed seed (2018) and taken in that order
   until 300 qualify, which is a simple random sample of every qualifying
   company.

Choosing on 2018 data and forecasting only from each company's 2018 fiscal
year onward keeps companies that were later acquired, delisted or went
bankrupt (no survivorship bias), and the choice uses nothing that wasn't
public when the first forecast was made.

Usage (from backend/):
    python -m evaluation.universe     # writes evaluation/universe_2018.csv and .json
"""

from __future__ import annotations

import csv
import json
import logging
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from providers.base import ProviderError

logger = logging.getLogger("evaluation.universe")

EVALUATION_DIR = Path(__file__).resolve().parent
UNIVERSE_CSV = EVALUATION_DIR / "universe_2018.csv"
SELECTION_JSON = EVALUATION_DIR / "universe_2018.json"
HOLDOUT_CSV = EVALUATION_DIR / "universe_2018_holdout.csv"
HOLDOUT_JSON = EVALUATION_DIR / "universe_2018_holdout.json"

SELECTION_PERIOD = "CY2018"
# The parser's revenue tags when the universe was drawn, fixed here so that
# later parser changes don't change the recorded rule.
REVENUE_TAGS = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueGoodsNet",
    "SalesRevenueServicesNet",
)
MIN_REVENUE = 1e9
SAMPLE_SIZE = 300
SEED = 2018
# A second sample by the same rule, drawn after the main universe's confirm
# half was used: new model changes are confirmed on it.
HOLDOUT_SIZE = 150
HOLDOUT_SEED = 2027

US_STATES = frozenset(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
    "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
)
FINANCIAL_SIC = range(6000, 6800)
FOREIGN_FORMS = frozenset({"20-F", "20-F/A", "40-F", "40-F/A"})
DOMESTIC_FORMS = frozenset({"10-K", "10-K/A", "10-KT", "10-K405", "10-Q", "10-Q/A"})


class SECSource(Protocol):
    def frame(self, tag: str, period: str, unit: str = "USD", taxonomy: str = "us-gaap") -> list[dict[str, Any]]: ...

    def submissions(self, cik: str) -> dict[str, Any]: ...


@dataclass(frozen=True)
class Candidate:
    cik: str
    name: str
    loc: str
    revenue: float
    tag: str
    period_end: str


@dataclass(frozen=True)
class UniverseMember:
    cik: str
    name: str
    sic: int
    sic_description: str
    state: str
    revenue_2018: float
    revenue_tag: str
    period_end: str
    """End of the fiscal year SEC matched to calendar 2018: the first forecast origin."""
    tickers: str
    """Space-separated current tickers; empty for companies no longer listed."""


@dataclass
class SelectionLog:
    rule: dict[str, Any]
    candidates: int = 0
    examined: int = 0
    selected: int = 0
    excluded: Counter = field(default_factory=Counter)

    def as_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "candidates": self.candidates,
            "examined": self.examined,
            "selected": self.selected,
            "excluded": dict(sorted(self.excluded.items())),
        }


def revenue_candidates(
    frames: dict[str, Sequence[dict[str, Any]]], min_revenue: float = MIN_REVENUE
) -> list[Candidate]:
    """Filers with revenue >= `min_revenue` in any tag's frame (largest value
    per filer, ties to the earlier tag), sorted by CIK."""
    best: dict[str, Candidate] = {}
    for tag in REVENUE_TAGS:
        for row in frames.get(tag, ()):
            try:
                cik, value = str(row["cik"]).zfill(10), float(row["val"])
            except (KeyError, TypeError, ValueError):
                continue
            if cik not in best or value > best[cik].revenue:
                best[cik] = Candidate(
                    cik, str(row.get("entityName") or ""), str(row.get("loc") or ""), value, tag, str(row.get("end"))
                )
    return sorted((c for c in best.values() if c.revenue >= min_revenue), key=lambda c: c.cik)


def located_in_us(loc: str) -> bool:
    return loc.startswith("US-") and loc[3:] in US_STATES


def exclusion_reason(submissions: dict[str, Any]) -> str | None:
    """Why a filer doesn't qualify (None if it does), from its submissions record."""
    if submissions.get("entityType") not in (None, "", "operating"):
        return "not_operating_company"
    business = (submissions.get("addresses") or {}).get("business") or {}
    if business.get("stateOrCountry") not in US_STATES:
        return "not_us"
    try:
        sic = int(submissions.get("sic") or 0)
    except (TypeError, ValueError):
        sic = 0
    if not sic:
        return "no_sic_code"
    if sic in FINANCIAL_SIC:
        return "financial"
    forms = set((submissions.get("filings") or {}).get("recent", {}).get("form") or ())
    if forms & FOREIGN_FORMS:
        return "foreign_filer"
    if not forms & DOMESTIC_FORMS:
        return "no_10k_10q"
    return None


def select_universe(
    sec: SECSource, size: int = SAMPLE_SIZE, seed: int = SEED, exclude: frozenset[str] = frozenset()
) -> tuple[list[UniverseMember], SelectionLog]:
    """`exclude`: CIKs already used (the main universe, when drawing the
    holdout), skipped without counting toward `size`."""
    log = SelectionLog(
        rule={
            "period": SELECTION_PERIOD,
            "min_revenue_usd": MIN_REVENUE,
            "revenue_tags": list(REVENUE_TAGS),
            "excluded_sic": [FINANCIAL_SIC.start, FINANCIAL_SIC.stop - 1],
            "sample_size": size,
            "seed": seed,
            **({"excluded_ciks": len(exclude)} if exclude else {}),
        }
    )
    frames: dict[str, Sequence[dict[str, Any]]] = {}
    for tag in REVENUE_TAGS:
        try:
            frames[tag] = sec.frame(tag, SELECTION_PERIOD)
        except ProviderError as exc:
            if exc.reason != "not_found":  # a tag nobody used that year has no frame
                raise
    candidates = revenue_candidates(frames)
    log.candidates = len(candidates)
    order = np.random.default_rng(seed).permutation(len(candidates))

    members: list[UniverseMember] = []
    for index in order:
        if len(members) >= size:
            break
        candidate = candidates[int(index)]
        if candidate.cik in exclude:
            continue
        log.examined += 1
        if not located_in_us(candidate.loc):
            log.excluded["not_us"] += 1
            continue
        try:
            submissions = sec.submissions(candidate.cik)
        except ProviderError as exc:
            logger.warning("Submissions for CIK %s unavailable: %s", candidate.cik, exc)
            log.excluded["submissions_unavailable"] += 1
            continue
        reason = exclusion_reason(submissions)
        if reason:
            log.excluded[reason] += 1
            continue
        business = submissions["addresses"]["business"]
        members.append(
            UniverseMember(
                cik=candidate.cik,
                name=str(submissions.get("name") or candidate.name),
                sic=int(submissions["sic"]),
                sic_description=str(submissions.get("sicDescription") or ""),
                state=str(business.get("stateOrCountry")),
                revenue_2018=candidate.revenue,
                revenue_tag=candidate.tag,
                period_end=candidate.period_end,
                tickers=" ".join(submissions.get("tickers") or ()),
            )
        )
    log.selected = len(members)
    return sorted(members, key=lambda m: m.cik), log


# --- Files ---------------------------------------------------------------------

_COLUMNS = [f.name for f in fields(UniverseMember)]


def write_universe(members: Iterable[UniverseMember], log: SelectionLog, csv_path: Path, json_path: Path) -> None:
    with csv_path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=_COLUMNS)
        writer.writeheader()
        for member in members:
            writer.writerow(asdict(member))
    json_path.write_text(json.dumps(log.as_dict(), indent=2) + "\n")


def load_universe(path: Path = UNIVERSE_CSV) -> list[UniverseMember]:
    with path.open(newline="") as fh:
        return [
            UniverseMember(
                cik=row["cik"].zfill(10),
                name=row["name"],
                sic=int(row["sic"]),
                sic_description=row["sic_description"],
                state=row["state"],
                revenue_2018=float(row["revenue_2018"]),
                revenue_tag=row["revenue_tag"],
                period_end=row["period_end"],
                tickers=row["tickers"],
            )
            for row in csv.DictReader(fh)
        ]


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    from providers.sec import SECProvider
    from settings import Settings

    parser = argparse.ArgumentParser(
        prog="python -m evaluation.universe", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--force", action="store_true", help="Overwrite an existing universe file")
    parser.add_argument(
        "--holdout",
        action="store_true",
        help=f"Draw the holdout universe ({HOLDOUT_SIZE} companies, seed {HOLDOUT_SEED}, none from the main one)",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    csv_path, json_path = (HOLDOUT_CSV, HOLDOUT_JSON) if args.holdout else (UNIVERSE_CSV, SELECTION_JSON)
    if csv_path.exists() and not args.force:
        print(f"{csv_path.name} already exists. The universe is fixed; pass --force to rebuild it.")
        return 1
    sec = SECProvider(Settings.from_env().sec_user_agent)
    if args.holdout:
        main_ciks = frozenset(m.cik for m in load_universe())
        members, log = select_universe(sec, HOLDOUT_SIZE, HOLDOUT_SEED, exclude=main_ciks)
    else:
        members, log = select_universe(sec)
    write_universe(members, log, csv_path, json_path)
    print(json.dumps(log.as_dict(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
