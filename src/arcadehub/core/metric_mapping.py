"""Meta's organic metric names mapped to ArcadeHub's (spec R4.2), and Meta's days.

Versioned: any change to a mapping below bumps MAPPING_VERSION, which every row stores in
`metrics_json`, so rows written under an older mapping can be found and rebuilt (R1.5).
Mapping agreed with Jeff on 2026-12-01 (docs/decisions.md, task 8). Only current metrics are
requested; one Meta rejects fails the run (spec §7), so a rename can't pass silently.

Each mapping goes from Meta's metric name to an ArcadeHub name. A name in ORGANIC_COLUMNS
is a `fact_organic_daily` column; any other is a `metrics_json` key.

Meta's days: both platforms report days that run midnight to midnight US Pacific time
(checked against the live API on 2026-12-01: daily values end at 08:00 UTC in winter).
A value's `end_time` is the midnight that ends its day.
"""

from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

MAPPING_VERSION = 1
GRAPH_API_VERSION = "v27.0"
META_TIME_ZONE = "America/Los_Angeles"
_PACIFIC = ZoneInfo(META_TIME_ZONE)

ORGANIC_COLUMNS = ("views", "interactions", "profile_visits", "link_clicks", "followers", "follows")

# Facebook Page: /{page-id}/insights, period=day, one value per day.
PAGE_DAILY: Mapping[str, str] = {
    "page_media_view": "views",
    "page_post_engagements": "interactions",
    "page_views_total": "profile_visits",
    "page_total_actions": "link_clicks",
    "page_follows": "followers",
    "page_daily_follows_unique": "follows",
    "page_daily_unfollows_unique": "unfollows",
    "page_video_views": "video_views",
}

# Facebook Page reach: unique media viewers, for periods of 1, 7 and 28 days ending each day
# (R4.1: kept per period in fact_reach_period, never added).
PAGE_REACH = "page_total_media_view_unique"
PAGE_REACH_PERIODS: Mapping[str, int] = {"day": 1, "week": 7, "days_28": 28}

# Facebook views split by a breakdown, whose values are "1" (true) and "0" (false).
# The breakdown name maps to the metrics_json keys for "1" and "0".
PAGE_VIEWS = "page_media_view"
PAGE_VIEW_BREAKDOWNS: Mapping[str, tuple[str, str]] = {
    "is_from_ads": ("views_from_ads", "views_not_from_ads"),
    "is_from_followers": ("views_from_followers", "views_from_non_followers"),
}

# Instagram: /{ig-user-id}/insights, metric_type=total_value, one request per day.
# These take no breakdown.
IG_TOTALS: Mapping[str, str] = {
    "profile_links_taps": "link_clicks",
    "replies": "replies",
    "reposts": "reposts",
    "accounts_engaged": "accounts_engaged",
}
# These are requested with breakdown=media_product_type: the total maps as named, and the
# split goes in metrics_json as `<name>_by_surface` ({"post": n, "reel": n, "ad": n, …})
# and `<name>_from_ads`, the part that came from ads.
IG_BY_SURFACE: Mapping[str, str] = {
    "views": "views",
    "total_interactions": "interactions",
    "likes": "likes",
    "comments": "comments",
    "shares": "shares",
    "saves": "saves",
}
IG_SURFACE_BREAKDOWN = "media_product_type"
IG_AD_SURFACE = "AD"
# follows_and_unfollows, breakdown=follow_type: FOLLOWER is accounts that followed,
# NON_FOLLOWER accounts that unfollowed or left Instagram.
IG_FOLLOWS = "follows_and_unfollows"
IG_FOLLOW_BREAKDOWN = "follow_type"
IG_FOLLOW_PARTS: Mapping[str, str] = {"FOLLOWER": "follows", "NON_FOLLOWER": "unfollows"}
# Reach: daily, metric_type=time_series.
IG_REACH = "reach"
# The account's follower count, read from the IG user node on each daily run.
IG_FOLLOWERS_FIELD = "followers_count"
IG_FOLLOWERS = "followers"


class MetaDayError(ValueError):
    """A value's end time isn't a Pacific midnight. Names no data."""


def meta_day(end_time: datetime) -> date:
    """The Meta day a value belongs to: the Pacific date before its `end_time` midnight."""
    if end_time.tzinfo is None:
        raise MetaDayError("a value's end_time has no time zone")
    local = end_time.astimezone(_PACIFIC)
    if local.time() != time(0, 0):
        raise MetaDayError(
            "a value's end_time isn't midnight US Pacific time, so its day is unclear"
        )
    return local.date() - timedelta(days=1)


def meta_today(now: datetime) -> date:
    """Today's date in Meta's days. Days before it are complete; it isn't."""
    if now.tzinfo is None:
        raise ValueError("expected a timezone-aware datetime")
    return now.astimezone(_PACIFIC).date()


def meta_day_bounds(day: date) -> tuple[int, int]:
    """Unix times of the Pacific midnights that start and end a Meta day (DST-aware)."""
    start = datetime.combine(day, time(0, 0), _PACIFIC)
    end = datetime.combine(day + timedelta(days=1), time(0, 0), _PACIFIC)
    return int(start.astimezone(UTC).timestamp()), int(end.astimezone(UTC).timestamp())
