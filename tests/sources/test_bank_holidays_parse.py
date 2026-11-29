"""GOV.UK bank-holiday parsing (spec R6.1), on a synthetic fixture shaped like the real body."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from arcadehub.sources.bank_holidays.parse import BankHolidaysFormatError, parse_bank_holidays

FIXTURE = Path(__file__).parents[1] / "fixtures" / "bank_holidays" / "govuk_bank_holidays.json"


def body() -> Any:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_r6_1_england_and_wales_dates_and_titles() -> None:
    holidays = parse_bank_holidays(FIXTURE.read_bytes())
    assert len(holidays) == 8
    assert holidays[date(2026, 5, 25)] == "Spring bank holiday"
    assert holidays[date(2026, 1, 1)] == "New Year\u2019s Day"
    # Other divisions' days aren't England and Wales bank holidays.
    assert date(2026, 1, 2) not in holidays
    assert date(2026, 3, 17) not in holidays


def test_another_division_can_be_chosen() -> None:
    holidays = parse_bank_holidays(FIXTURE.read_bytes(), division="scotland")
    assert set(holidays) == {date(2026, 1, 2), date(2026, 11, 30)}


def test_unknown_extra_fields_are_ignored() -> None:
    data = body()
    data["england-and-wales"]["events"][0]["colour"] = "red"
    data["wales-only"] = {"division": "wales-only", "events": []}
    assert len(parse_bank_holidays(json.dumps(data))) == 8


def test_a_missing_division_fails() -> None:
    data = body()
    del data["england-and-wales"]
    with pytest.raises(BankHolidaysFormatError, match="missing"):
        parse_bank_holidays(json.dumps(data))


def test_a_mislabelled_division_fails() -> None:
    data = body()
    data["england-and-wales"]["division"] = "scotland"
    with pytest.raises(BankHolidaysFormatError, match="labelled"):
        parse_bank_holidays(json.dumps(data))


def test_a_malformed_date_fails() -> None:
    data = body()
    data["england-and-wales"]["events"][0]["date"] = "01/01/2026"
    with pytest.raises(ValidationError):
        parse_bank_holidays(json.dumps(data))


def test_a_missing_field_fails() -> None:
    data = body()
    del data["england-and-wales"]["events"][0]["title"]
    with pytest.raises(ValidationError):
        parse_bank_holidays(json.dumps(data))


def test_a_date_listed_twice_fails() -> None:
    data = body()
    events = data["england-and-wales"]["events"]
    events.append(dict(events[0]))
    with pytest.raises(BankHolidaysFormatError, match="twice"):
        parse_bank_holidays(json.dumps(data))
