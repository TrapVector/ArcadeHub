"""What the database says about each source and account, as catalogue and query use it."""

from dataclasses import dataclass
from datetime import date, datetime

from arcadehub.core.results import Freshness


@dataclass(frozen=True)
class SourceStatus:
    source: str
    platform: str
    kind: str
    description: str
    coverage_from: date | None  # across successful runs
    coverage_to: date | None
    last_success_at: datetime | None
    last_status: str | None  # the latest run's status; None when there's no run
    last_error_type: str | None
    last_error_summary: str | None

    @property
    def freshness(self) -> Freshness:
        return Freshness(self.source, self.last_success_at)


@dataclass(frozen=True)
class AccountZone:
    source: str
    account_id: str
    time_zone: str | None
