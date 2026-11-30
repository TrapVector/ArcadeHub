"""Which sources the sync job can run, and in what order its tasks pick them.

Adding a source adds its line here; it never changes another source's code (R1.3).
The `arcadehub-sync` job runs one Cloud Run task per entry in SCHEDULED, and a test
checks the deploy workflow's `--tasks` matches.
"""

import httpx

from arcadehub.sources.bank_holidays.client import HttpBankHolidaysClient
from arcadehub.sources.bank_holidays.source import BankHolidaysSource
from arcadehub.sync.source import Source

# Task N of the daily job runs SCHEDULED[N]. Append only, so indexes stay put.
SCHEDULED: tuple[str, ...] = ("bank_holidays",)
SOURCES: tuple[str, ...] = SCHEDULED


def build_source(name: str, http: httpx.Client) -> Source:
    if name == "bank_holidays":
        return BankHolidaysSource(HttpBankHolidaysClient(http))
    raise ValueError(f"unknown source {name!r}")
