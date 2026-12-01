"""How the Meta organic sources run: fetch, store the bundle, parse it, write (R1.1 to R1.5).

Each source supplies its source name, how to fetch a range's responses, and how to turn a
bundle into rows. This module does the rest the same way for both:

- incremental: re-pull the trailing window, the last 28 complete Meta days (R1.2);
- backfill: one chunk, clamped to 1 January 2026 (R1.8) and the last complete day;
- every run stores its responses as one bundle before parsing any of them (R1.5), then
  replaces the range's rows (R1.1);
- rebuild: replay the stored bundles covering the range, oldest first, so the latest
  payload wins for each day, without calling Meta (R1.5).
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from arcadehub.core.meta_insights import (
    Bundle,
    MetaFormatError,
    OrganicDay,
    ReachPeriod,
    parse_bundle,
)
from arcadehub.core.metric_mapping import MAPPING_VERSION, META_TIME_ZONE, meta_today
from arcadehub.core.sync_dates import backfill_range, day_chunks, trailing_window
from arcadehub.db.organic import Stored, replace_organic, upsert_account
from arcadehub.db.raw_payload import payloads_covering
from arcadehub.db.sync_log import RunCounts
from arcadehub.sync.source import RunResult, SyncContext, SyncError

TRAILING_DAYS = 28

type Rows = tuple[list[OrganicDay], list[ReachPeriod]]


@dataclass(frozen=True)
class Fetched:
    """What a source fetched for a range: the account and its responses, for the bundle."""

    account_id: str
    account_name: str | None
    responses: list[dict[str, Any]]
    # The last date any response is for, when it's later than the range's last day: the
    # day Instagram's follower count is read on, which isn't complete yet.
    through: date | None = None


@dataclass  # not frozen: the Source protocol's `name` is a plain attribute
class MetaOrganic:
    name: str
    chunk_days: int
    fetch: Callable[[SyncContext, date, date, bool], Fetched]  # bool: incremental
    rows: Callable[[Bundle], Rows]
    carry_followers: bool = False

    def chunks(self, date_from: date, date_to: date) -> list[tuple[date, date]]:
        clamped = backfill_range(date_from, date_to, date_to)
        return [] if clamped is None else day_chunks(*clamped, self.chunk_days)

    def incremental(self, ctx: SyncContext) -> RunResult:
        first, last = trailing_window(meta_today(ctx.clock.now()), TRAILING_DAYS)
        return self._pull(ctx, first, last, incremental=True)

    def backfill(self, ctx: SyncContext, date_from: date, date_to: date) -> RunResult:
        last_complete = meta_today(ctx.clock.now()) - timedelta(days=1)
        clamped = backfill_range(date_from, date_to, last_complete)
        if clamped is None:
            return RunResult(None, None, RunCounts())
        return self._pull(ctx, *clamped, incremental=False)

    def _pull(self, ctx: SyncContext, first: date, last: date, *, incremental: bool) -> RunResult:
        fetched = self.fetch(ctx, first, last, incremental)
        write_to = max(last, fetched.through or last)
        payload = {
            "mapping_version": MAPPING_VERSION,
            "account_id": fetched.account_id,
            "date_from": first.isoformat(),
            "date_to": last.isoformat(),
            "through": write_to.isoformat(),
            "responses": fetched.responses,
        }
        payload_id = ctx.store_raw(
            f"{self.name} {first.isoformat()} to {last.isoformat()}", payload
        )
        days, reach = self._parse(payload)
        upsert_account(
            ctx.conn, ctx.unit_id, self.name, fetched.account_id, fetched.account_name,
            META_TIME_ZONE, ctx.clock.now(),
        )  # fmt: skip
        counts = replace_organic(
            ctx.conn, ctx.unit_id, self.name, fetched.account_id, first, write_to,
            [Stored(d, payload_id) for d in days], [Stored(r, payload_id) for r in reach],
            ctx.run_id, carry_followers=payload_id if self.carry_followers else None,
        )  # fmt: skip
        return RunResult(first, last, counts, payload_id)

    def _parse(self, payload: Any) -> Rows:
        try:
            return self.rows(parse_bundle(payload))
        except MetaFormatError as e:
            raise SyncError(
                "bad_format", f"Meta's response for {self.name} isn't in the expected format: {e}."
            ) from None

    def _carry(self, earlier: Stored[OrganicDay] | None, later: OrganicDay) -> OrganicDay:
        """A later bundle's day, keeping an earlier bundle's follower count if it has none.

        Instagram's count is in only one run's bundle; later runs re-pull the day without it.
        """
        if not self.carry_followers or earlier is None or later.columns["followers"] is not None:
            return later
        kept = earlier.row.columns["followers"]
        return replace(later, columns={**later.columns, "followers": kept})

    def rebuild(self, ctx: SyncContext, date_from: date, date_to: date) -> RunResult:
        stored = payloads_covering(ctx.conn, ctx.unit_id, self.name, date_from, date_to)
        if not stored:
            raise SyncError(
                "no_raw_payload",
                f"No stored payload for {self.name} covers those dates. "
                f"Run `hub backfill {self.name}` for them first.",
            )
        accounts = {p.payload.get("account_id") for p in stored}
        if len(accounts) != 1:
            raise SyncError(
                "meta_accounts",
                f"Stored payloads for {self.name} cover more than one account; "
                "rebuild a range that has one.",
            )
        days: dict[date, Stored[OrganicDay]] = {}
        periods: dict[tuple[date, date], Stored[ReachPeriod]] = {}
        for p in stored:  # oldest first: a later payload replaces an earlier one's days
            new_days, new_reach = self._parse(p.payload)
            for d in new_days:
                if date_from <= d.date <= date_to:
                    days[d.date] = Stored(self._carry(days.get(d.date), d), p.raw_payload_id)
            for r in new_reach:
                if date_from <= r.period_end <= date_to:
                    periods[(r.period_start, r.period_end)] = Stored(r, p.raw_payload_id)
        latest = stored[-1]
        counts = replace_organic(
            ctx.conn, ctx.unit_id, self.name, str(accounts.pop()), date_from, date_to,
            [days[d] for d in sorted(days)], [periods[k] for k in sorted(periods)],
            ctx.run_id, carry_followers=latest.raw_payload_id if self.carry_followers else None,
        )  # fmt: skip
        return RunResult(date_from, date_to, counts, latest.raw_payload_id, latest.received_at)
