"""Backfill chunks (spec R1.4) and trailing windows (R1.2)."""

from datetime import date

import pytest

from arcadehub.core.sync_dates import day_chunks, trailing_window, year_chunks

D = date.fromisoformat


def test_r1_4_day_chunks_cover_the_range_in_order_without_gaps_or_overlap() -> None:
    assert day_chunks(D("2026-01-01"), D("2026-01-10"), 4) == [
        (D("2026-01-01"), D("2026-01-04")),
        (D("2026-01-05"), D("2026-01-08")),
        (D("2026-01-09"), D("2026-01-10")),
    ]


def test_one_day_is_one_chunk() -> None:
    assert day_chunks(D("2026-03-29"), D("2026-03-29"), 30) == [(D("2026-03-29"), D("2026-03-29"))]


def test_r1_4_year_chunks_split_at_new_year() -> None:
    assert year_chunks(D("2026-06-01"), D("2028-02-29")) == [
        (D("2026-06-01"), D("2026-12-31")),
        (D("2027-01-01"), D("2027-12-31")),
        (D("2028-01-01"), D("2028-02-29")),
    ]


@pytest.mark.parametrize("chunker", [lambda a, b: day_chunks(a, b, 7), year_chunks])
def test_a_backwards_range_is_refused(chunker: object) -> None:
    assert callable(chunker)
    with pytest.raises(ValueError, match="after"):
        chunker(D("2026-02-01"), D("2026-01-01"))


def test_chunk_size_must_be_positive() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        day_chunks(D("2026-01-01"), D("2026-01-02"), 0)


def test_r1_2_trailing_window_ends_yesterday() -> None:
    assert trailing_window(D("2026-11-30"), 28) == (D("2026-11-02"), D("2026-11-29"))
    assert trailing_window(D("2026-03-01"), 1) == (D("2026-02-28"), D("2026-02-28"))


def test_trailing_window_must_be_positive() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        trailing_window(D("2026-11-30"), 0)
