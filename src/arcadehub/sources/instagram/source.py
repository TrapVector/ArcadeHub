"""instagram: the Instagram account's daily insights into fact_organic_daily and reach.

Per range (at most 30 days per chunk):
- daily reach, as a time series, in one request;
- for each day, bounded by that day's Pacific midnights: the plain totals, the totals split
  by media_product_type (to keep the part from ads), and follows and unfollows;
- on incremental runs only, the account's follower count, recorded for the Meta day it's
  read on: the day after the window, read at about 21:00 Pacific time by the 05:00 London
  run. That day's other metrics come with the next run. The API keeps no daily history of
  the count, so backfilled days have none.

The account is the one linked to the Page the token sees (sources.meta.accounts).
"""

from datetime import date, timedelta
from typing import Any

from arcadehub.core.meta_insights import instagram_rows
from arcadehub.core.metric_mapping import (
    IG_BY_SURFACE,
    IG_FOLLOW_BREAKDOWN,
    IG_FOLLOWERS_FIELD,
    IG_FOLLOWS,
    IG_REACH,
    IG_SURFACE_BREAKDOWN,
    IG_TOTALS,
    meta_day_bounds,
)
from arcadehub.sources.meta.accounts import find_accounts
from arcadehub.sources.meta.client import GraphClient
from arcadehub.sources.meta.run import Fetched, MetaOrganic
from arcadehub.sync.source import SyncContext, SyncError

NAME = "instagram"
CHUNK_DAYS = 30
LABEL = "Instagram insights"
_TOTAL = {"period": "day", "metric_type": "total_value"}


def _per_day() -> list[tuple[str, dict[str, str]]]:
    return [
        ("totals", {**_TOTAL, "metric": ",".join(IG_TOTALS)}),
        (
            "by_surface",
            {**_TOTAL, "metric": ",".join(IG_BY_SURFACE), "breakdown": IG_SURFACE_BREAKDOWN},
        ),
        ("follows", {**_TOTAL, "metric": IG_FOLLOWS, "breakdown": IG_FOLLOW_BREAKDOWN}),
    ]


def _request(path: str, params: dict[str, str]) -> str:
    return f"GET {path} " + " ".join(f"{k}={v}" for k, v in params.items())


def instagram_source(client: GraphClient) -> MetaOrganic:
    def fetch(ctx: SyncContext, first: date, last: date, incremental: bool) -> Fetched:
        accounts = find_accounts(client)
        if accounts.instagram_id is None:
            raise SyncError(
                "meta_accounts",
                "Finding the Page: no Instagram account is linked to it. Link the account to "
                "the Page in Meta Business Suite.",
            )
        path = f"{accounts.instagram_id}/insights"
        responses: list[dict[str, Any]] = []

        reach = {
            "metric": IG_REACH, "period": "day", "metric_type": "time_series",
            "since": str(meta_day_bounds(first)[0]), "until": str(meta_day_bounds(last)[1]),
        }  # fmt: skip
        body = client.get(LABEL, path, reach)
        responses.append({"kind": "reach", "request": _request(path, reach), "body": body})

        day = first
        while day <= last:
            since, until = meta_day_bounds(day)
            for kind, params in _per_day():
                asked = {**params, "since": str(since), "until": str(until)}
                body = client.get(LABEL, path, asked)
                responses.append(
                    {"kind": kind, "request": _request(path, asked), "date": day.isoformat(),
                     "body": body}
                )  # fmt: skip
            day += timedelta(days=1)

        name = None
        read_on = last + timedelta(days=1)
        if incremental:
            fields = {"fields": f"{IG_FOLLOWERS_FIELD},username"}
            user = client.get("Instagram account", accounts.instagram_id, fields)
            name = user.pop("username", None)
            responses.append(
                {"kind": "followers", "request": _request(accounts.instagram_id, fields),
                 "date": read_on.isoformat(), "body": user}
            )  # fmt: skip
        return Fetched(
            accounts.instagram_id,
            name if isinstance(name, str) else None,
            responses,
            read_on if incremental else None,
        )

    return MetaOrganic(NAME, CHUNK_DAYS, fetch, instagram_rows, carry_followers=True)
