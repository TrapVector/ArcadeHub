"""meta_page: the Facebook Page's daily insights into fact_organic_daily and reach periods.

Per range (at most 90 days, Meta's limit for one Page insights request):
- the daily metrics in core.metric_mapping.PAGE_DAILY, in one request;
- views split by is_from_ads, and by is_from_followers, one request each;
- unique media viewers for periods of 1, 7 and 28 days ending each day, one request each.

Page insights need the Page's own token, found from the system user's (sources.meta.accounts).
`since` is the first day and `until` the day after the last; values outside the range are
left out when parsing.
"""

from datetime import date, timedelta
from typing import Any

from arcadehub.core.meta_insights import page_rows
from arcadehub.core.metric_mapping import (
    PAGE_DAILY,
    PAGE_REACH,
    PAGE_REACH_PERIODS,
    PAGE_VIEW_BREAKDOWNS,
    PAGE_VIEWS,
)
from arcadehub.sources.meta.accounts import find_accounts
from arcadehub.sources.meta.client import GraphClient
from arcadehub.sources.meta.run import Fetched, MetaOrganic
from arcadehub.sync.source import SyncContext

NAME = "meta_page"
CHUNK_DAYS = 90
LABEL = "Page insights"


def _requests() -> list[tuple[str, dict[str, str]]]:
    asks = [("daily", {"metric": ",".join(PAGE_DAILY), "period": "day"})]
    asks += [
        (f"views_by:{b}", {"metric": PAGE_VIEWS, "period": "day", "breakdown": b})
        for b in PAGE_VIEW_BREAKDOWNS
    ]
    asks += [(f"reach:{p}", {"metric": PAGE_REACH, "period": p}) for p in PAGE_REACH_PERIODS]
    return asks


def meta_page_source(client: GraphClient) -> MetaOrganic:
    def fetch(ctx: SyncContext, first: date, last: date, incremental: bool) -> Fetched:
        accounts = find_accounts(client)
        span = {"since": first.isoformat(), "until": (last + timedelta(days=1)).isoformat()}
        responses: list[dict[str, Any]] = []
        for kind, params in _requests():
            path = f"{accounts.page_id}/insights"
            body = client.get(LABEL, path, {**params, **span}, token=accounts.page_token)
            request = f"GET {path} " + " ".join(f"{k}={v}" for k, v in {**params, **span}.items())
            responses.append({"kind": kind, "request": request, "body": body})
        return Fetched(accounts.page_id, accounts.page_name, responses)

    return MetaOrganic(NAME, CHUNK_DAYS, fetch, page_rows)
