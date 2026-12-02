"""The caveats `catalogue` lists, and `query` attaches for the views a query used (R7.5).

Wording agreed with Jeff (docs/decisions.md, task 3a). Fixed caveats are below; two more are
worked out from the data by the functions at the end.
"""

from dataclasses import dataclass
from datetime import date

from arcadehub.catalogue.views import VIEWS_BY_NAME

ALL = "all"
BUSINESS_TIME_ZONE = "Europe/London"


@dataclass(frozen=True)
class Caveat:
    scope: str  # a v_* view name, or "all"
    text: str


FIXED_CAVEATS: tuple[Caveat, ...] = (
    Caveat(
        ALL,
        "Null means the platform didn't give the metric, not zero. "
        "Metrics named in below_threshold were withheld by Meta for small counts.",
    ),
    Caveat(
        ALL,
        "spend_gbp and amount_net_gbp are ex-VAT; amount_gross_gbp and fees_gbp are inc-VAT; "
        "vat_gbp is the VAT itself; conversion_value_gbp is as reported. "
        "Say so before adding or comparing net and gross figures.",
    ),
    Caveat(
        "v_reach_period",
        "Reach and frequency are per reported period. "
        "Never add them across days, periods or platforms.",
    ),
    Caveat(
        "v_content",
        "Each item's reach is its own lifetime figure. Never add reach across items.",
    ),
    Caveat("v_content", "Instagram gives no insights for media inside albums."),
    Caveat(
        "v_content_snapshots",
        "A story with only poll captures (is_final false) may be short of its final numbers.",
    ),
    Caveat(
        "v_organic_daily",
        "Instagram withholds some metrics for accounts under 100 followers; those are null.",
    ),
    Caveat(
        "v_organic_daily",
        "views and interactions are Meta's totals and include ads. metrics_json has the part "
        "from ads (views_from_ads; on Instagram also interactions_from_ads, likes_from_ads and "
        "others): subtract it for organic only.",
    ),
    Caveat(
        "v_organic_daily",
        "Instagram's profile_visits is always null: Meta stopped giving it in January 2025. "
        "Its link_clicks counts taps on the profile's contact buttons, not its website link.",
    ),
    Caveat(
        "v_organic_daily",
        "Instagram's followers is read once a day by the daily sync, so backfilled days have none.",
    ),
    Caveat(
        "v_organic_daily",
        "On both platforms, follows counts new follows only. Unfollows are in metrics_json "
        "(unfollows); subtract them for net follower growth, which is what Instagram's app shows.",
    ),
    Caveat(
        "v_reach_period",
        "Facebook Page reach comes for 1, 7 and 28 days ending each day: pick one period "
        "length. Instagram's is daily only.",
    ),
    Caveat("v_marketing_daily", "meta_ads conversions for the last 28 days may still change."),
    Caveat(
        "v_takings",
        "Bookings have no ex-VAT amount (amount_net_gbp is null), "
        "so compare till and bookings on amount_gross_gbp.",
    ),
    Caveat(
        "v_takings",
        "session_at and session_date come from Beyonk's bookings export: they're null for a "
        "booking payment whose booking isn't imported yet, and for till sales.",
    ),
    Caveat(
        "v_takings",
        "A booking can be paid on Beyonk, at the till (as MISC or a party product, such as a "
        "deposit or balance), or partly on each, so its full value can be in either source or "
        "split across both. No payment counted in both has been found. "
        "Report the two separately.",
    ),
    Caveat(
        "v_takings_items",
        "Only till sales have lines. A booking's tickets and add-ons are in v_booking_items.",
    ),
    Caveat(
        "v_bookings",
        "Bookings aren't takings: count money taken from v_takings. A booking paid at the till "
        "(paid_at_till) has no Beyonk payment; its money is in the till's takings.",
    ),
    Caveat(
        "v_bookings",
        "Cancelled bookings are kept, with cancelled true. Leave them out when counting visits "
        "or people.",
    ),
    Caveat(
        "v_bookings",
        "Group bookings by session_date for when visits happen, or by business_date for when "
        "they were made, and say which.",
    ),
    Caveat(
        "v_booking_items",
        "Booking lines have quantities but no prices: Beyonk's export doesn't give them.",
    ),
)

# The views an import source's coverage caveat goes on (R5.10).
_COVERAGE_VIEWS: dict[str, tuple[str, ...]] = {
    "beyonk": ("v_takings",),
    "sumup": ("v_takings", "v_takings_items"),
    "beyonk_bookings": ("v_bookings", "v_booking_items"),
}


def takings_coverage(source: str, covered_to: date | None) -> list[Caveat]:
    """R5.10: how far an import source's takings reach, on every view holding them."""
    if covered_to is None:
        text = f"{source} has no imports yet."
    elif source == "beyonk_bookings":
        day = covered_to.isoformat()
        text = (
            f"{source} covers bookings made up to {day}. Later bookings aren't in yet: "
            f"sessions after {day} may have more bookings than shown."
        )
    else:
        text = (
            f"{source} takings cover business dates up to {covered_to.isoformat()}. "
            "Later dates aren't in yet; they aren't zero."
        )
    views = _COVERAGE_VIEWS.get(source, ())
    return [Caveat(view, text) for view in views if source in VIEWS_BY_NAME[view].sources]


def account_time_zone(source: str, account_id: str, time_zone: str | None) -> Caveat | None:
    """R2.2: an account that reports in another time zone, or None if it matches (or is unknown).

    Scoped "all", so it is listed once and reaches every query over source data (Jeff, task 3a).
    """
    if time_zone is None or time_zone == BUSINESS_TIME_ZONE:
        return None
    return Caveat(
        ALL,
        f"{source} account {account_id} reports in {time_zone}, not {BUSINESS_TIME_ZONE}, "
        "so its days don't line up with business dates.",
    )


def for_views(caveats: tuple[Caveat, ...] | list[Caveat], views: set[str]) -> list[str]:
    """The texts of the caveats scoped to any of `views`, in catalogue order, without repeats."""
    seen: list[str] = []
    for caveat in caveats:
        if caveat.scope in views and caveat.text not in seen:
            seen.append(caveat.text)
    return seen
