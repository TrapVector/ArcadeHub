from datetime import UTC, datetime, timedelta, timezone

import pytest

from arcadehub.clock import FixedClock, SystemClock


def test_system_clock_is_timezone_aware_utc() -> None:
    assert SystemClock().now().tzinfo is UTC


def test_fixed_clock_returns_its_instant_in_utc() -> None:
    bst = timezone(timedelta(hours=1))
    clock = FixedClock(datetime(2026, 7, 1, 9, 0, tzinfo=bst))
    assert clock.now() == datetime(2026, 7, 1, 8, 0, tzinfo=UTC)
    assert clock.now().tzinfo is UTC


def test_fixed_clock_refuses_naive_datetimes() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FixedClock(datetime(2026, 7, 1, 9, 0))  # noqa: DTZ001


def test_r2_4_an_injected_clock_fixes_now_and_today() -> None:
    # R2.4: "now" and "today" come from an injectable clock; lint bans the alternatives
    # (tests/lint/test_architecture_rules.py).
    clock = FixedClock(datetime(2026, 10, 25, 1, 30, tzinfo=UTC))
    assert clock.now() == datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
    assert clock.now() == clock.now()
