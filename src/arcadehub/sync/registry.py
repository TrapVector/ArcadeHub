"""Which sources the sync job can run, and in what order its tasks pick them.

Adding a source adds its line here; it never changes another source's code (R1.3).
The `arcadehub-sync` job runs one Cloud Run task per entry in SCHEDULED, and a test
checks the deploy workflow's `--tasks` matches.
"""

import httpx

from arcadehub.adapters.secrets import MissingSecretError, Secret, Secrets
from arcadehub.sources.bank_holidays.client import HttpBankHolidaysClient
from arcadehub.sources.bank_holidays.source import BankHolidaysSource
from arcadehub.sources.instagram.source import instagram_source
from arcadehub.sources.meta.client import GraphClient, HttpGraphClient, MissingTokenClient
from arcadehub.sources.meta_page.source import meta_page_source
from arcadehub.sync.source import Source

# Task N of the daily job runs SCHEDULED[N]. Append only, so indexes stay put.
SCHEDULED: tuple[str, ...] = ("bank_holidays", "meta_page", "instagram")
SOURCES: tuple[str, ...] = SCHEDULED


def _meta_client(http: httpx.Client, secrets: Secrets) -> GraphClient:
    """The Graph client, or one that fails the run with a clear reason if there's no token."""
    try:
        return HttpGraphClient(http, secrets.get(Secret.META_TOKEN))
    except MissingSecretError:
        return MissingTokenClient()


def build_source(name: str, http: httpx.Client, secrets: Secrets) -> Source:
    if name == "bank_holidays":
        return BankHolidaysSource(HttpBankHolidaysClient(http))
    if name == "meta_page":
        return meta_page_source(_meta_client(http, secrets))
    if name == "instagram":
        return instagram_source(_meta_client(http, secrets))
    raise ValueError(f"unknown source {name!r}")
