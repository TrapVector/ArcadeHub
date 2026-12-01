"""Every `v_*` view and column as `catalogue` describes it (docs/mcp-api.md, `views` section).

Definitions are copied from docs/schema.md's column meanings (`doc=`, checked word for word by
tests/catalogue/test_views.py, after dropping backticks, the U marker and bare rule numbers).
Where the doc's meaning doesn't stand on its own (a key note, a cross-reference, a blank), the
column has `doc=None` and new wording, listed on the task 3a PR for Jeff.
"""

from dataclasses import dataclass
from typing import Final, Literal

type Unit = Literal[
    "GBP ex-VAT",
    "GBP inc-VAT",
    "GBP as reported",
    "count",
    "ratio",
    "percent",
    "days",
    "date (Europe/London)",
    "timestamp (UTC)",
    "flag",
    "id",
    "text",
    "json",
    "list",
]


@dataclass(frozen=True)
class ColumnDef:
    name: str
    type: str  # as Postgres's format_type shows it, timestamptz abbreviated
    unit: Unit
    definition: str
    doc: str | None  # "table.column" in docs/schema.md the definition is copied from
    untrusted: bool = False


@dataclass(frozen=True)
class ViewDef:
    name: str
    grain: str
    sources: tuple[str, ...]  # the sources whose freshness a result from this view reports
    columns: tuple[ColumnDef, ...]


_DATE: Final = "date (Europe/London)"
_TS: Final = "timestamp (UTC)"

# Agreed new wording (docs/decisions.md, task 3a).
_UNIT_ID = ColumnDef("unit_id", "text", "id", "The arcade site. Today always hemel.", None)
_SOURCE = ColumnDef(
    "source", "text", "text", "The feed the row came from. See the sources section.", None
)
_PLATFORM = ColumnDef(
    "platform",
    "text",
    "text",
    "Where the data came from, as a person would say it: "
    "meta, facebook, instagram, till, bookings or gov_uk.",
    None,
)
_ACCOUNT_ID = ColumnDef("account_id", "text", "id", "The platform's own account ID.", None)
_METRICS_JSON = ColumnDef(
    "metrics_json",
    "jsonb",
    "json",
    "Platform-specific extras, by ArcadeHub metric name. {} when none.",
    "fact_marketing_daily.metrics_json",
)
_BELOW_THRESHOLD = ColumnDef(
    "below_threshold",
    "text[]",
    "list",
    "Names of metrics withheld for small counts. {} when none.",
    "fact_marketing_daily.below_threshold",
)
_DATE_FROM = ColumnDef("date_from", "date", _DATE, "First date covered, inclusive.", None)
_DATE_TO = ColumnDef("date_to", "date", _DATE, "Last date covered, inclusive.", None)
_CREATED_AT = ColumnDef("created_at", "timestamptz", _TS, "When it was recorded.", None)

_CONTENT_SOURCES = ("meta_content", "instagram_stories")
_ORGANIC_SOURCES = ("meta_page", "instagram")


_PARTY_NOTE = "Staff don't always write it, so false doesn't mean no party."
_MENTIONS_PARTY = ColumnDef(
    "mentions_party",
    "boolean",
    "flag",
    f"Till sales only: true when any of the sale's lines has notes that mention a party. "
    f"{_PARTY_NOTE}",
    None,
)

# docs/schema.md's meanings for the booking tables, as catalogue shows them.
_BOOKING_MEANINGS: Final[dict[str, str]] = {
    "fact_booking.booking_reference": "Beyonk's booking reference. Primary key with source. "
    "Charges and refunds carry it too.",
    "fact_booking.sold_at": "When the booking was made.",
    "fact_booking.business_date": "sold_at as a Europe/London date.",
    "fact_booking.session_at": "When the session starts. Empty when Beyonk gives only its date.",
    "fact_booking.session_end_at": "When the session ends.",
    "fact_booking.session_date": "The session's Europe/London date.",
    "fact_booking.cancelled": "True when the booking was cancelled.",
    "fact_booking.channel": "How the booking was made, as Beyonk records it, for example "
    "booking_system. external is a booking entered by staff and paid at the till.",
    "fact_booking.paid_at_till": "True when channel is external: the booking's money is in the "
    "till's takings, not Beyonk's.",
    "fact_booking.experience_id": "Beyonk's ID for what was booked.",
    "fact_booking.experience_name": "What was booked, as Beyonk names it.",
    "fact_booking.ticket_count": "Tickets in the booking.",
    "fact_booking.attendee_count": "People the booking is for.",
    "fact_booking.recorded_attendees": "People checked in.",
    "fact_booking.has_voucher": "True when a voucher code was used. The code isn't kept.",
    "fact_booking.payment_gbp": "What the customer paid on Beyonk, including VAT.",
    "fact_booking.refunds_gbp": "What was paid back, as Beyonk shows it.",
    "fact_booking.balance_gbp": "Payment less refunds, as Beyonk shows it.",
    "fact_booking.customer_booking_fee_gbp": "The booking fee the customer paid, "
    "as Beyonk shows it.",
    "fact_booking.beyonk_fee_gbp": "Beyonk's fee, including VAT.",
    "fact_booking.processing_fee_gbp": "The card processing fee, including VAT.",
    "fact_booking.net_revenue_gbp": "Payment less Beyonk's and the card processor's fees, "
    "still including VAT.",
    "fact_booking.heard_about": 'The customer\'s answer to "Where did you hear about us?": '
    "Google, Local, Facebook, Instagram, Friend or TikTok, several separated by commas, "
    "or other for any other answer. Empty when not asked or not answered.",
    "fact_booking_item.booking_reference": "The booking the line belongs to, in fact_booking.",
    "fact_booking_item.line_no": "1, 2, …: ticket types in the export's column order, "
    "then add-ons in the order listed.",
    "fact_booking_item.kind": "ticket or addon.",
    "fact_booking_item.item_name": "The ticket type or add-on, as Beyonk names it.",
    "fact_booking_item.quantity": "How many of it the booking has.",
}


def _booking_column(
    name: str,
    type_: str,
    unit: Unit,
    *,
    table: str = "fact_booking",
    untrusted: bool = False,
) -> ColumnDef:
    """A booking view column whose definition is its table column's meaning in the doc."""
    doc = f"{table}.{name}"
    return ColumnDef(name, type_, unit, _BOOKING_MEANINGS[doc], doc, untrusted=untrusted)


def _content_metrics(*, as_of: bool) -> tuple[ColumnDef, ...]:
    """The lifetime metrics on v_content, and on v_content_snapshots as of each capture."""
    suffix = " As of captured_at." if as_of else ""
    doc = (lambda col: None) if as_of else (lambda col: f"fact_content.{col}")
    return (
        ColumnDef(
            "views", "bigint", "count", "Times it was shown, lifetime." + suffix, doc("views")
        ),
        ColumnDef(
            "reach",
            "bigint",
            "count",
            "Unique accounts reached by this one item, lifetime. Not addable across items."
            + suffix,
            doc("reach"),
        ),
        ColumnDef("likes", "bigint", "count", "Likes, lifetime." + suffix, None),
        ColumnDef("comments", "bigint", "count", "Comments, lifetime." + suffix, None),
        ColumnDef("shares", "bigint", "count", "Shares, lifetime." + suffix, None),
        ColumnDef("saves", "bigint", "count", "Saves, lifetime." + suffix, None),
        ColumnDef(
            "profile_visits",
            "bigint",
            "count",
            "Profile visits from this item, lifetime." + suffix,
            doc("profile_visits"),
        ),
        ColumnDef(
            "follows",
            "bigint",
            "count",
            "Follows from this item, lifetime." + suffix,
            doc("follows"),
        ),
    )


VIEWS: tuple[ViewDef, ...] = (
    ViewDef(
        "v_calendar",
        "unit, date",
        ("bank_holidays",),
        (
            _UNIT_ID,
            ColumnDef("date", "date", _DATE, "The calendar date.", None),
            ColumnDef(
                "dow", "smallint", "id", "ISO day of week: 1 Monday … 7 Sunday.", "dim_calendar.dow"
            ),
            ColumnDef("dow_name", "text", "text", "Mon … Sun.", "dim_calendar.dow_name"),
            ColumnDef(
                "week_start",
                "date",
                _DATE,
                "The Monday of its week (weeks run Monday to Sunday).",
                None,
            ),
            ColumnDef(
                "month_start",
                "date",
                _DATE,
                "The first of its month.",
                "dim_calendar.month_start",
            ),
            ColumnDef(
                "is_bank_holiday",
                "boolean",
                "flag",
                "England and Wales bank holiday, from GOV.UK's list.",
                "dim_calendar.is_bank_holiday",
            ),
            ColumnDef(
                "bank_holiday_name",
                "text",
                "text",
                "GOV.UK's title for it, when is_bank_holiday.",
                "dim_calendar.bank_holiday_name",
            ),
            ColumnDef(
                "school_period",
                "text",
                "text",
                "Hertfordshire school period: term, half_term, holiday or inset, "
                "or unknown when no entry covers the date. Never assume term.",
                None,
            ),
        ),
    ),
    ViewDef(
        "v_sources",
        "source",
        (),
        (
            _SOURCE,
            _PLATFORM,
            ColumnDef(
                "kind",
                "text",
                "text",
                "api (scheduled sync), import (CSV via hub import), webhook (pushed by the "
                "platform), or reference (public data, like bank holidays).",
                "dim_source.kind",
            ),
            ColumnDef("description", "text", "text", "One line on what the source holds.", None),
        ),
    ),
    ViewDef(
        "v_accounts",
        "source, account",
        ("meta_page", "instagram", "meta_ads"),
        (
            _UNIT_ID,
            _SOURCE,
            _PLATFORM,
            _ACCOUNT_ID,
            ColumnDef(
                "name",
                "text",
                "text",
                "The account's name on the platform.",
                "dim_account.name",
                untrusted=True,
            ),
            ColumnDef(
                "time_zone",
                "text",
                "text",
                "The account's own time zone. Null if the platform doesn't say.",
                "dim_account.time_zone",
            ),
            ColumnDef(
                "currency",
                "text",
                "text",
                "ISO 4217 code. Anything but GBP fails the run.",
                "dim_account.currency",
            ),
        ),
    ),
    ViewDef(
        "v_sync_runs",
        "run",
        (),
        (
            ColumnDef(
                "sync_run_id", "bigint", "id", "The run's ID. Later runs have higher IDs.", None
            ),
            _UNIT_ID,
            _SOURCE,
            ColumnDef(
                "run_kind",
                "text",
                "text",
                "incremental, backfill, rebuild, import, webhook or poll.",
                "sync_log.run_kind",
            ),
            ColumnDef("started_at", "timestamptz", _TS, "When the run started.", None),
            ColumnDef(
                "finished_at",
                "timestamptz",
                _TS,
                "When the run finished. Null while running.",
                None,
            ),
            ColumnDef(
                "date_from",
                "date",
                _DATE,
                "Business dates the run covered.",
                "sync_log.date_from",
            ),
            ColumnDef(
                "date_to",
                "date",
                _DATE,
                "Business dates the run covered.",
                "sync_log.date_to",
            ),
            ColumnDef("status", "text", "text", "running, success or failed.", "sync_log.status"),
            ColumnDef("rows_inserted", "integer", "count", "Fact rows the run inserted.", None),
            ColumnDef("rows_updated", "integer", "count", "Fact rows the run updated.", None),
            ColumnDef("rows_deleted", "integer", "count", "Fact rows the run deleted.", None),
            ColumnDef(
                "error_type",
                "text",
                "text",
                "A short code, for example auth_expired, rate_limited, bad_currency.",
                "sync_log.error_type",
            ),
            ColumnDef(
                "error_summary",
                "text",
                "text",
                "Plain words, never payload data or figures.",
                "sync_log.error_summary",
            ),
        ),
    ),
    ViewDef(
        "v_marketing_daily",
        "unit, source, account, date, campaign, ad group, ad",
        ("meta_ads",),
        (
            _UNIT_ID,
            _SOURCE,
            _PLATFORM,
            _ACCOUNT_ID,
            ColumnDef(
                "date",
                "date",
                _DATE,
                "The platform's calendar day.",
                "fact_marketing_daily.date",
            ),
            ColumnDef("campaign_id", "text", "id", "The platform's campaign ID.", None),
            ColumnDef(
                "campaign_name",
                "text",
                "text",
                "The campaign's latest name on the platform.",
                None,
                untrusted=True,
            ),
            ColumnDef(
                "ad_group_id",
                "text",
                "id",
                "The platform's ad group ID. Meta calls this an ad set. "
                "Null when the platform only reports by campaign.",
                None,
            ),
            ColumnDef(
                "ad_group_name",
                "text",
                "text",
                "The ad group's latest name on the platform.",
                None,
                untrusted=True,
            ),
            ColumnDef(
                "ad_id",
                "text",
                "id",
                "The platform's ad ID. Null when the platform only reports higher up.",
                None,
            ),
            ColumnDef(
                "ad_name",
                "text",
                "text",
                "The ad's latest name on the platform.",
                None,
                untrusted=True,
            ),
            ColumnDef(
                "spend_gbp",
                "numeric(18,6)",
                "GBP ex-VAT",
                "Amount spent, excluding VAT, as the platform reports it.",
                "fact_marketing_daily.spend_gbp",
            ),
            ColumnDef(
                "impressions",
                "bigint",
                "count",
                "Times the ad was shown. Meta reports this as Views (renamed Nov 2025).",
                "fact_marketing_daily.impressions",
            ),
            ColumnDef("clicks", "bigint", "count", "All clicks.", "fact_marketing_daily.clicks"),
            ColumnDef(
                "link_clicks",
                "bigint",
                "count",
                "Clicks through to the destination.",
                "fact_marketing_daily.link_clicks",
            ),
            ColumnDef(
                "conversions",
                "numeric(18,4)",
                "count",
                "Conversions as the platform counts them (can be fractional on Google).",
                None,
            ),
            ColumnDef(
                "conversion_value_gbp",
                "numeric(18,6)",
                "GBP as reported",
                "Value the platform attributes to those conversions, as reported. "
                "Its VAT treatment is as the advertiser set it up.",
                None,
            ),
            _METRICS_JSON,
            _BELOW_THRESHOLD,
        ),
    ),
    ViewDef(
        "v_reach_period",
        "one row per reported period",
        ("meta_page", "instagram", "meta_ads"),
        (
            _UNIT_ID,
            _SOURCE,
            _PLATFORM,
            _ACCOUNT_ID,
            ColumnDef(
                "level",
                "text",
                "text",
                "account, campaign, ad_group or ad.",
                "fact_reach_period.level",
            ),
            ColumnDef(
                "object_id",
                "text",
                "id",
                "The account, campaign, ad group or ad ID.",
                "fact_reach_period.object_id",
            ),
            ColumnDef(
                "period_start",
                "date",
                _DATE,
                "The period the platform's figure covers, inclusive. "
                "A daily figure has both equal.",
                "fact_reach_period.period_start",
            ),
            ColumnDef(
                "period_end",
                "date",
                _DATE,
                "The period the platform's figure covers, inclusive. "
                "A daily figure has both equal.",
                "fact_reach_period.period_end",
            ),
            ColumnDef(
                "reach",
                "bigint",
                "count",
                "Unique people or accounts reached in that period. "
                "Meta reports this as Viewers (renamed Jun 2026).",
                "fact_reach_period.reach",
            ),
            ColumnDef(
                "frequency",
                "numeric(10,4)",
                "ratio",
                "Average times each was reached, in that period.",
                "fact_reach_period.frequency",
            ),
            _BELOW_THRESHOLD,
        ),
    ),
    ViewDef(
        "v_organic_daily",
        "unit, source, account, date",
        _ORGANIC_SOURCES,
        (
            _UNIT_ID,
            _SOURCE,
            _PLATFORM,
            _ACCOUNT_ID,
            ColumnDef(
                "date",
                "date",
                _DATE,
                "The platform's calendar day.",
                "fact_organic_daily.date",
            ),
            ColumnDef(
                "views",
                "bigint",
                "count",
                "Times the account's content was shown that day.",
                "fact_organic_daily.views",
            ),
            ColumnDef(
                "interactions",
                "bigint",
                "count",
                "Likes, comments, shares, saves and replies that day.",
                "fact_organic_daily.interactions",
            ),
            ColumnDef(
                "profile_visits",
                "bigint",
                "count",
                "Visits to the Page or profile.",
                "fact_organic_daily.profile_visits",
            ),
            ColumnDef(
                "link_clicks",
                "bigint",
                "count",
                "Taps on the website or contact links on the profile.",
                "fact_organic_daily.link_clicks",
            ),
            ColumnDef(
                "followers",
                "bigint",
                "count",
                "Follower count at the end of the day. A level, not a sum: don't add across days.",
                "fact_organic_daily.followers",
            ),
            ColumnDef(
                "follows", "bigint", "count", "New follows that day.", "fact_organic_daily.follows"
            ),
            _METRICS_JSON,
            _BELOW_THRESHOLD,
        ),
    ),
    ViewDef(
        "v_content",
        "item",
        _CONTENT_SOURCES,
        (
            _UNIT_ID,
            _SOURCE,
            ColumnDef("platform", "text", "text", "facebook or instagram.", "dim_content.platform"),
            _ACCOUNT_ID,
            ColumnDef(
                "content_id",
                "text",
                "id",
                "The platform's media or post ID.",
                None,
            ),
            ColumnDef(
                "content_type",
                "text",
                "text",
                "post, reel, story or album.",
                "dim_content.content_type",
            ),
            ColumnDef("published_at", "timestamptz", _TS, "When it was published.", None),
            ColumnDef(
                "published_date",
                "date",
                _DATE,
                "published_at as a Europe/London date (no cut-off).",
                "dim_content.published_date",
            ),
            ColumnDef(
                "permalink", "text", "text", "Link to it on the platform.", "dim_content.permalink"
            ),
            ColumnDef(
                "caption",
                "text",
                "text",
                "The caption or post text.",
                "dim_content.caption",
                untrusted=True,
            ),
            ColumnDef(
                "captured_at",
                "timestamptz",
                _TS,
                "When these figures were read.",
                "fact_content.captured_at",
            ),
            *_content_metrics(as_of=False),
            _METRICS_JSON,
            _BELOW_THRESHOLD,
        ),
    ),
    ViewDef(
        "v_content_snapshots",
        "item, capture",
        _CONTENT_SOURCES,
        (
            _UNIT_ID,
            _SOURCE,
            ColumnDef("platform", "text", "text", "facebook or instagram.", "dim_content.platform"),
            ColumnDef("content_id", "text", "id", "The platform's media or post ID.", None),
            ColumnDef(
                "content_type",
                "text",
                "text",
                "post, reel, story or album.",
                "dim_content.content_type",
            ),
            ColumnDef(
                "capture_method",
                "text",
                "text",
                "daily, webhook or poll.",
                "fact_content_snapshot.capture_method",
            ),
            ColumnDef(
                "captured_at",
                "timestamptz",
                _TS,
                "When these figures were read.",
                "fact_content.captured_at",
            ),
            ColumnDef(
                "snapshot_date",
                "date",
                _DATE,
                "captured_at as a Europe/London date.",
                "fact_content_snapshot.snapshot_date",
            ),
            ColumnDef(
                "days_since_published",
                "integer",
                "days",
                "Days from the item's published date to snapshot_date. "
                "0 is the day it was published.",
                None,
            ),
            ColumnDef(
                "is_final",
                "boolean",
                "flag",
                "True for a story's webhook capture, false otherwise. "
                "A story with only poll captures is possibly short of final.",
                "fact_content_snapshot.is_final",
            ),
            *_content_metrics(as_of=True),
            _METRICS_JSON,
            _BELOW_THRESHOLD,
        ),
    ),
    ViewDef(
        "v_takings",
        "transaction",
        ("beyonk", "beyonk_bookings", "sumup"),
        (
            _UNIT_ID,
            _SOURCE,
            _PLATFORM,
            ColumnDef(
                "transaction_id",
                "text",
                "id",
                "The source's own transaction or order ID.",
                None,
            ),
            ColumnDef("kind", "text", "text", "sale or refund.", "fact_takings.kind"),
            ColumnDef(
                "sold_at",
                "timestamptz",
                _TS,
                "When it was paid (or refunded).",
                "fact_takings.sold_at",
            ),
            ColumnDef(
                "business_date",
                "date",
                _DATE,
                "sold_at as a Europe/London date. For a refund, the refund's own date.",
                "fact_takings.business_date",
            ),
            ColumnDef(
                "session_at",
                "timestamptz",
                _TS,
                "Bookings only: when the session starts, from the booking with the same "
                "booking_reference. Null until that booking is imported, or when Beyonk gives "
                "only its date.",
                None,
            ),
            ColumnDef(
                "session_date",
                "date",
                _DATE,
                "Bookings only: the session's Europe/London date, from the booking with the same "
                "booking_reference. Null until that booking is imported.",
                None,
            ),
            ColumnDef(
                "original_business_date",
                "date",
                _DATE,
                "Refunds only, when the export gives it: the business date of the sale it refunds.",
                "fact_takings.original_business_date",
            ),
            ColumnDef(
                "item_name",
                "text",
                "text",
                "Bookings: what was bought, as Beyonk names it. "
                "Null for till sales: their products are listed per line.",
                "fact_takings.item_name",
                untrusted=True,
            ),
            ColumnDef(
                "quantity",
                "integer",
                "count",
                "Items or tickets in the transaction.",
                "fact_takings.quantity",
            ),
            ColumnDef(
                "amount_net_gbp",
                "numeric(12,2)",
                "GBP ex-VAT",
                "Amount excluding VAT. Null for bookings, whose export has no ex-VAT amount. "
                "Negative for a refund.",
                "fact_takings.amount_net_gbp",
            ),
            ColumnDef(
                "amount_gross_gbp",
                "numeric(12,2)",
                "GBP inc-VAT",
                "Amount including VAT, when the export gives it. Negative for a refund.",
                "fact_takings.amount_gross_gbp",
            ),
            ColumnDef(
                "fees_gbp",
                "numeric(12,2)",
                "GBP inc-VAT",
                "Bookings only: the fees Beyonk and the card processor kept, including VAT.",
                "fact_takings.fees_gbp",
            ),
            ColumnDef(
                "booking_provider",
                "text",
                "text",
                "Till sales only: SumUp's Booking Provider, when the sale was linked to a booking.",
                "fact_takings.booking_provider",
            ),
            ColumnDef(
                "booking_reference",
                "text",
                "id",
                "The booking the row is for: for a booking payment, Beyonk's reference from the "
                "end of item_name; for a till sale, SumUp's Booking Reference. "
                "Empty when there's none.",
                "fact_takings.booking_reference",
            ),
            _MENTIONS_PARTY,
        ),
    ),
    ViewDef(
        "v_takings_items",
        "line",
        ("sumup",),
        (
            _UNIT_ID,
            _SOURCE,
            _PLATFORM,
            ColumnDef(
                "transaction_id",
                "text",
                "id",
                "The sale the line belongs to, as in v_takings.",
                None,
            ),
            ColumnDef(
                "line_no",
                "integer",
                "count",
                "1, 2, … in the export's order within the sale.",
                "fact_takings_item.line_no",
            ),
            ColumnDef("kind", "text", "text", "The sale's kind: sale or refund.", None),
            ColumnDef("sold_at", "timestamptz", _TS, "When the sale was paid (or refunded).", None),
            ColumnDef(
                "business_date", "date", _DATE, "The sale's business date, as in v_takings.", None
            ),
            ColumnDef(
                "product_id",
                "text",
                "id",
                "The source's own product ID.",
                "fact_takings_item.product_id",
            ),
            ColumnDef(
                "item_name",
                "text",
                "text",
                "Product name as the source shows it.",
                "fact_takings_item.item_name",
                untrusted=True,
            ),
            ColumnDef(
                "category",
                "text",
                "text",
                "Product category as set up on the till.",
                "fact_takings_item.category",
                untrusted=True,
            ),
            ColumnDef(
                "quantity",
                "integer",
                "count",
                "Items on the line. Negative for a refund.",
                "fact_takings_item.quantity",
            ),
            ColumnDef(
                "vat_rate",
                "numeric(5,2)",
                "percent",
                "VAT rate in percent, for example 20.00.",
                "fact_takings_item.vat_rate",
            ),
            ColumnDef(
                "amount_net_gbp",
                "numeric(12,2)",
                "GBP ex-VAT",
                "Line amount excluding VAT. Negative for a refund.",
                "fact_takings_item.amount_net_gbp",
            ),
            ColumnDef(
                "vat_gbp",
                "numeric(12,2)",
                "GBP as reported",
                "VAT on the line. Negative for a refund.",
                "fact_takings_item.vat_gbp",
            ),
            ColumnDef(
                "amount_gross_gbp",
                "numeric(12,2)",
                "GBP inc-VAT",
                "Line amount including VAT. Negative for a refund.",
                "fact_takings_item.amount_gross_gbp",
            ),
            ColumnDef(
                "item_note_mentions_party",
                "boolean",
                "flag",
                "True when the line's notes mention a party. "
                "Staff don't always write it, so false doesn't mean no party.",
                None,
            ),
        ),
    ),
    ViewDef(
        "v_bookings",
        "booking",
        ("beyonk_bookings",),
        (
            _UNIT_ID,
            _SOURCE,
            _PLATFORM,
            _booking_column("booking_reference", "text", "id"),
            _booking_column("sold_at", "timestamptz", _TS),
            _booking_column("business_date", "date", _DATE),
            _booking_column("session_at", "timestamptz", _TS),
            _booking_column("session_end_at", "timestamptz", _TS),
            _booking_column("session_date", "date", _DATE),
            _booking_column("cancelled", "boolean", "flag"),
            _booking_column("channel", "text", "text"),
            _booking_column("paid_at_till", "boolean", "flag"),
            _booking_column("experience_id", "text", "id"),
            _booking_column("experience_name", "text", "text", untrusted=True),
            _booking_column("ticket_count", "integer", "count"),
            _booking_column("attendee_count", "integer", "count"),
            _booking_column("recorded_attendees", "integer", "count"),
            _booking_column("has_voucher", "boolean", "flag"),
            _booking_column("payment_gbp", "numeric(12,2)", "GBP inc-VAT"),
            _booking_column("refunds_gbp", "numeric(12,2)", "GBP inc-VAT"),
            _booking_column("balance_gbp", "numeric(12,2)", "GBP inc-VAT"),
            _booking_column("customer_booking_fee_gbp", "numeric(12,2)", "GBP as reported"),
            _booking_column("beyonk_fee_gbp", "numeric(12,2)", "GBP inc-VAT"),
            _booking_column("processing_fee_gbp", "numeric(12,2)", "GBP inc-VAT"),
            _booking_column("net_revenue_gbp", "numeric(12,2)", "GBP inc-VAT"),
            _booking_column("heard_about", "text", "text"),
        ),
    ),
    ViewDef(
        "v_booking_items",
        "booking line",
        ("beyonk_bookings",),
        (
            _UNIT_ID,
            _SOURCE,
            _PLATFORM,
            _booking_column("booking_reference", "text", "id", table="fact_booking_item"),
            _booking_column("line_no", "integer", "count", table="fact_booking_item"),
            _booking_column("kind", "text", "text", table="fact_booking_item"),
            _booking_column("item_name", "text", "text", table="fact_booking_item", untrusted=True),
            _booking_column("quantity", "integer", "count", table="fact_booking_item"),
            ColumnDef("sold_at", "timestamptz", _TS, "When the booking was made.", None),
            ColumnDef(
                "business_date",
                "date",
                _DATE,
                "The booking's business date, as in v_bookings.",
                None,
            ),
            ColumnDef(
                "session_date", "date", _DATE, "The booking's session date, as in v_bookings.", None
            ),
            ColumnDef("cancelled", "boolean", "flag", "True when the booking was cancelled.", None),
        ),
    ),
    ViewDef(
        "v_annotations",
        "note",
        (),
        (
            ColumnDef(
                "annotation_id",
                "bigint",
                "id",
                "The note's ID. Later entries have higher IDs.",
                None,
            ),
            _UNIT_ID,
            _DATE_FROM,
            _DATE_TO,
            ColumnDef(
                "note",
                "text",
                "text",
                "The note about these dates, 1–500 characters.",  # noqa: RUF001 (the doc's en dash)
                None,
                untrusted=True,
            ),
            _CREATED_AT,
        ),
    ),
    ViewDef(
        "v_school_periods",
        "entry",
        (),
        (
            ColumnDef(
                "entry_id",
                "bigint",
                "id",
                "The entry's ID. For any date, the entry with the highest ID that covers it wins.",
                None,
            ),
            _UNIT_ID,
            _DATE_FROM,
            _DATE_TO,
            ColumnDef(
                "period",
                "text",
                "text",
                "term, half_term, holiday or inset.",
                "school_periods.period",
            ),
            ColumnDef(
                "source_note",
                "text",
                "text",
                "Where the dates came from, 1–200 characters.",  # noqa: RUF001 (the doc's en dash)
                "school_periods.source_note",
                untrusted=True,
            ),
            _CREATED_AT,
            ColumnDef(
                "superseded",
                "boolean",
                "flag",
                "True when a later entry covers all of this entry's dates.",
                None,
            ),
        ),
    ),
)

VIEWS_BY_NAME: dict[str, ViewDef] = {v.name: v for v in VIEWS}


def untrusted_columns(view: str) -> frozenset[str]:
    return frozenset(c.name for c in VIEWS_BY_NAME[view].columns if c.untrusted)
