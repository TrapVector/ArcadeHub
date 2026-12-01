"""Meta insights responses into daily organic rows and reach periods (spec R4.1, R4.2, R4.3, R4.7).

Pure. A sync run gathers every response it fetched into one bundle, stores that bundle as
the run's raw payload (R1.5), then calls the functions here on it; `hub rebuild` calls the
same functions on stored bundles, so a rebuild can't differ from the run that stored them.

Rules applied here:
- A metric Meta returns no value for is null, never zero (R4.3). A day with no value for
  any metric isn't returned at all, so days before an account existed aren't written.
- A value of -1, Meta's mark for a count withheld as too small, is null and its name is
  listed in below_threshold (R4.7).
- A split's missing part is zero: Meta leaves out zero parts of a breakdown.
- Anything that doesn't match the shapes below raises MetaFormatError, whose message names
  the problem, never a value.

Names follow core.metric_mapping; MAPPING_VERSION goes in every row's metrics_json.
"""

import datetime as dt
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from arcadehub.core.metric_mapping import (
    IG_AD_SURFACE,
    IG_BY_SURFACE,
    IG_FOLLOW_BREAKDOWN,
    IG_FOLLOW_PARTS,
    IG_FOLLOWERS,
    IG_FOLLOWS,
    IG_REACH,
    IG_SURFACE_BREAKDOWN,
    IG_TOTALS,
    MAPPING_VERSION,
    ORGANIC_COLUMNS,
    PAGE_DAILY,
    PAGE_REACH,
    PAGE_REACH_PERIODS,
    PAGE_VIEW_BREAKDOWNS,
    PAGE_VIEWS,
    MetaDayError,
    meta_day,
)

WITHHELD = -1


class MetaFormatError(ValueError):
    """A response doesn't match Meta's documented shape. The message names no data."""


# --- Meta's response shapes --------------------------------------------------------------


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


class InsightValue(BaseModel):
    """One value of a time series. Page breakdowns add a field named after the breakdown."""

    model_config = ConfigDict(frozen=True, extra="allow")

    value: int | None = None
    end_time: datetime


class BreakdownResult(_Model):
    dimension_values: list[str]
    value: int


class Breakdown(_Model):
    dimension_keys: list[str]
    results: list[BreakdownResult] = []


class TotalValue(_Model):
    value: int | None = None
    breakdowns: list[Breakdown] = []


class Insight(_Model):
    name: str
    period: str
    values: list[InsightValue] = []
    total_value: TotalValue | None = None


class InsightsBody(_Model):
    data: list[Insight]


class IgUserBody(_Model):
    followers_count: int | None = None


# --- The bundle a run stores --------------------------------------------------------------


class BundleResponse(_Model):
    """One response. Page kinds: daily, views_by:<breakdown>, reach:<period>.
    Instagram kinds: reach, and per day totals, by_surface, follows and followers."""

    kind: str
    request: str
    date: dt.date | None = None  # Instagram's per-day requests
    body: dict[str, Any]


class Bundle(_Model):
    """What a Meta source stores as one run's raw payload."""

    mapping_version: int
    account_id: str
    date_from: date
    date_to: date  # the last day of the metrics and reach
    through: date | None = None  # later, if a follower count was read on a later day
    responses: list[BundleResponse]


# --- What comes out -----------------------------------------------------------------------


@dataclass(frozen=True)
class OrganicDay:
    date: date
    columns: dict[str, int | None]  # every ORGANIC_COLUMNS name
    metrics_json: dict[str, Any]
    below_threshold: tuple[str, ...]


@dataclass(frozen=True)
class ReachPeriod:
    period_start: date
    period_end: date
    reach: int | None
    below_threshold: tuple[str, ...]


@dataclass
class _Day:
    values: dict[str, Any] = field(default_factory=dict)
    withheld: set[str] = field(default_factory=set)

    def put(self, name: str, value: int | None) -> None:
        if value is None:
            return
        if value == WITHHELD:
            self.withheld.add(name)
            return
        if value < 0:
            raise MetaFormatError(f"{name} has a negative value other than -1")
        self.values[name] = value

    def put_split(self, name: str, split: dict[str, int]) -> None:
        if split:
            self.values[name] = split

    def build(self, day: date) -> OrganicDay:
        columns = {c: self.values.get(c) for c in ORGANIC_COLUMNS}
        extras = {k: v for k, v in sorted(self.values.items()) if k not in ORGANIC_COLUMNS}
        extras["mapping_version"] = MAPPING_VERSION
        return OrganicDay(day, columns, extras, tuple(sorted(self.withheld)))

    @property
    def empty(self) -> bool:
        return not self.values and not self.withheld


def parse_bundle(payload: Any) -> Bundle:
    try:
        return Bundle.model_validate(payload)
    except ValidationError as e:
        raise MetaFormatError(_where(e)) from None


def _where(e: ValidationError) -> str:
    first = e.errors(include_input=False, include_url=False)[0]
    where = ".".join(str(part) for part in first["loc"]) or "the top level"
    return f"{where}: {first['msg']}"


def _body(response: BundleResponse) -> InsightsBody:
    try:
        return InsightsBody.model_validate(response.body)
    except ValidationError as e:
        raise MetaFormatError(f"{response.kind} response, {_where(e)}") from None


def _day_of(value: InsightValue, metric: str) -> date:
    try:
        return meta_day(value.end_time)
    except MetaDayError as e:
        raise MetaFormatError(f"{metric}: {e}") from None


def _in(d: date, bundle: Bundle) -> bool:
    return bundle.date_from <= d <= bundle.date_to


def _days(days: dict[date, _Day], bundle: Bundle) -> list[OrganicDay]:
    last = max(bundle.date_to, bundle.through or bundle.date_to)
    return [
        d.build(day)
        for day, d in sorted(days.items())
        if not d.empty and bundle.date_from <= day <= last
    ]


# --- Facebook Page --------------------------------------------------------------------------


def page_rows(bundle: Bundle) -> tuple[list[OrganicDay], list[ReachPeriod]]:
    """A meta_page bundle's days and reach periods, within its date range."""
    days: dict[date, _Day] = {}
    reach: list[ReachPeriod] = []
    for response in bundle.responses:
        body = _body(response)
        kind = response.kind
        if kind == "daily":
            for insight in body.data:
                name = PAGE_DAILY.get(insight.name)
                if name is None:
                    continue
                for v in insight.values:
                    days.setdefault(_day_of(v, insight.name), _Day()).put(name, v.value)
        elif kind.startswith("views_by:"):
            _page_split(body, kind.removeprefix("views_by:"), days)
        elif kind.startswith("reach:"):
            reach.extend(_page_reach(body, kind.removeprefix("reach:"), bundle))
        else:
            raise MetaFormatError(f"unknown response kind {kind!r} in a meta_page bundle")
    return _days(days, bundle), reach


def _page_split(body: InsightsBody, breakdown: str, days: dict[date, _Day]) -> None:
    if breakdown not in PAGE_VIEW_BREAKDOWNS:
        raise MetaFormatError(f"unknown views breakdown {breakdown!r}")
    true_name, false_name = PAGE_VIEW_BREAKDOWNS[breakdown]
    for insight in body.data:
        if insight.name != PAGE_VIEWS:
            continue
        for v in insight.values:
            flag = (v.model_extra or {}).get(breakdown)
            if flag not in ("0", "1"):
                raise MetaFormatError(f"{PAGE_VIEWS} by {breakdown}: a value has no 0/1 flag")
            day = days.setdefault(_day_of(v, PAGE_VIEWS), _Day())
            day.put(true_name if flag == "1" else false_name, v.value)


def _page_reach(body: InsightsBody, period: str, bundle: Bundle) -> list[ReachPeriod]:
    if period not in PAGE_REACH_PERIODS:
        raise MetaFormatError(f"unknown reach period {period!r}")
    length = PAGE_REACH_PERIODS[period]
    found: list[ReachPeriod] = []
    for insight in body.data:
        if insight.name != PAGE_REACH:
            continue
        if insight.period != period:
            raise MetaFormatError(f"{PAGE_REACH} came back for {insight.period}, not {period}")
        for v in insight.values:
            end = _day_of(v, PAGE_REACH)
            if _in(end, bundle):
                found.append(_reach(end - timedelta(days=length - 1), end, v.value))
    return found


def _reach(start: date, end: date, value: int | None) -> ReachPeriod:
    if value == WITHHELD:
        return ReachPeriod(start, end, None, ("reach",))
    if value is not None and value < 0:
        raise MetaFormatError("reach has a negative value other than -1")
    return ReachPeriod(start, end, value, ())


# --- Instagram ------------------------------------------------------------------------------


def instagram_rows(bundle: Bundle) -> tuple[list[OrganicDay], list[ReachPeriod]]:
    """An instagram bundle's days and daily reach, within its date range."""
    days: dict[date, _Day] = {}
    reach: list[ReachPeriod] = []
    for response in bundle.responses:
        kind = response.kind
        if kind == "followers":
            day = _dated(response)
            try:
                user = IgUserBody.model_validate(response.body)
            except ValidationError as e:
                raise MetaFormatError(f"followers response, {_where(e)}") from None
            days.setdefault(day, _Day()).put(IG_FOLLOWERS, user.followers_count)
            continue
        body = _body(response)
        if kind == "reach":
            reach.extend(_ig_reach(body, bundle))
        elif kind == "totals":
            _ig_totals(body, days.setdefault(_dated(response), _Day()))
        elif kind == "by_surface":
            _ig_by_surface(body, days.setdefault(_dated(response), _Day()))
        elif kind == "follows":
            _ig_follows(body, days.setdefault(_dated(response), _Day()))
        else:
            raise MetaFormatError(f"unknown response kind {kind!r} in an instagram bundle")
    return _days(days, bundle), reach


def _dated(response: BundleResponse) -> date:
    if response.date is None:
        raise MetaFormatError(f"a {response.kind} response has no date")
    return response.date


def _ig_reach(body: InsightsBody, bundle: Bundle) -> list[ReachPeriod]:
    found: list[ReachPeriod] = []
    for insight in body.data:
        if insight.name != IG_REACH:
            continue
        for v in insight.values:
            day = _day_of(v, IG_REACH)
            if _in(day, bundle):
                found.append(_reach(day, day, v.value))
    return found


def _ig_totals(body: InsightsBody, day: _Day) -> None:
    for insight in body.data:
        name = IG_TOTALS.get(insight.name)
        if name is not None and insight.total_value is not None:
            day.put(name, insight.total_value.value)


def _results(total: TotalValue, breakdown: str, metric: str) -> Iterable[tuple[str, int]]:
    for b in total.breakdowns:
        if b.dimension_keys != [breakdown]:
            raise MetaFormatError(f"{metric} came back broken down by something else")
        for r in b.results:
            if len(r.dimension_values) != 1:
                raise MetaFormatError(f"{metric}: a breakdown result has no single value")
            yield r.dimension_values[0], r.value


def _ig_by_surface(body: InsightsBody, day: _Day) -> None:
    for insight in body.data:
        name = IG_BY_SURFACE.get(insight.name)
        if name is None or insight.total_value is None:
            continue
        total = insight.total_value
        day.put(name, total.value)
        split = dict(_results(total, IG_SURFACE_BREAKDOWN, insight.name))
        if total.value is not None and total.value != WITHHELD:
            day.put_split(f"{name}_by_surface", {k.lower(): v for k, v in sorted(split.items())})
            day.put(f"{name}_from_ads", split.get(IG_AD_SURFACE, 0))


def _ig_follows(body: InsightsBody, day: _Day) -> None:
    for insight in body.data:
        if insight.name != IG_FOLLOWS or insight.total_value is None:
            continue
        parts: Mapping[str, int] = dict(
            _results(insight.total_value, IG_FOLLOW_BREAKDOWN, insight.name)
        )
        if not parts:
            continue
        for key, name in IG_FOLLOW_PARTS.items():
            day.put(name, parts.get(key, 0))
