"""
providers/damodaran.py

Aswath Damodaran's monthly implied equity risk premium for the S&P 500,
from the spreadsheet he publishes free on his NYU Stern site (September
2008 onward, updated at the start of each month). No key needed.
"""

from __future__ import annotations

import io
import warnings
from datetime import date, datetime
from typing import Any

import openpyxl

from providers.base import INVALID_RESPONSE, HttpProvider, ProviderError

SHEET = "Historical ERP"
DATE_HEADER = "Start of month"
ERP_HEADER = "ERP (T12m)"
"""The headline series: trailing-12-month cash flows, the figure he
publishes each month."""


def parse_implied_erp(data: bytes) -> list[tuple[str, float]]:
    """(first day of the month, implied ERP in percent), in date order."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # openpyxl warns about chart extensions it skips
        try:
            book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            return _read(book)
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001 - any unreadable workbook is the same failure
            raise ProviderError(INVALID_RESPONSE, f"damodaran: unreadable workbook ({type(exc).__name__})") from exc


def _read(book: Any) -> list[tuple[str, float]]:
    sheet = book[SHEET] if SHEET in book.sheetnames else book.worksheets[0]
    date_col = erp_col = None
    out: dict[str, float] = {}
    for row in sheet.iter_rows(values_only=True):
        cells = list(row)
        if date_col is None:
            labels = [str(c).strip() if c is not None else "" for c in cells]
            if DATE_HEADER in labels and ERP_HEADER in labels:
                date_col, erp_col = labels.index(DATE_HEADER), labels.index(ERP_HEADER)
            continue
        assert erp_col is not None
        when = cells[date_col] if date_col < len(cells) else None
        value = cells[erp_col] if erp_col < len(cells) else None
        if isinstance(when, datetime | date) and isinstance(value, int | float) and 0.0 < value < 0.2:
            out[when.strftime("%Y-%m-%d")] = round(float(value) * 100.0, 4)
    book.close()
    if not out:
        raise ProviderError(INVALID_RESPONSE, f"damodaran: no '{ERP_HEADER}' column in '{SHEET}'")
    return sorted(out.items())


class DamodaranProvider(HttpProvider):
    name = "damodaran"
    URL = "https://pages.stern.nyu.edu/~adamodar/pc/implprem/ERPbymonth.xlsx"

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("min_interval", 1.0)
        super().__init__(**kwargs)

    @property
    def configured(self) -> bool:
        return True

    def implied_erp(self) -> list[tuple[str, float]]:
        return parse_implied_erp(self.get_bytes(self.URL))
