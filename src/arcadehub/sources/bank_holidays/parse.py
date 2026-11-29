"""Parse GOV.UK's bank holidays JSON (https://www.gov.uk/bank-holidays.json).

The body has one object per division (`england-and-wales`, `scotland`,
`northern-ireland`), each with `division` and a list of `events`. Each event has
`title`, `date` (YYYY-MM-DD), `notes` and `bunting`. Unknown extra fields are ignored,
so a harmless addition on GOV.UK's side doesn't stop the sync; a missing or malformed
known field fails it.
"""

from datetime import date

from pydantic import BaseModel, ConfigDict, RootModel

ENGLAND_AND_WALES = "england-and-wales"


class BankHolidayEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    title: str
    date: date
    notes: str
    bunting: bool


class Division(BaseModel):
    model_config = ConfigDict(frozen=True)

    division: str
    events: list[BankHolidayEvent]


class BankHolidaysBody(RootModel[dict[str, Division]]):
    pass


class BankHolidaysFormatError(ValueError):
    """The body doesn't match GOV.UK's format. The message names the problem, not the data."""


def parse_bank_holidays(body: str | bytes, division: str = ENGLAND_AND_WALES) -> dict[date, str]:
    """Map each bank holiday date in one division to its GOV.UK title."""
    parsed = BankHolidaysBody.model_validate_json(body).root
    if division not in parsed:
        raise BankHolidaysFormatError(f"division {division!r} is missing")
    found = parsed[division]
    if found.division != division:
        raise BankHolidaysFormatError(
            f"division {division!r} is labelled {found.division!r} inside the body"
        )
    holidays: dict[date, str] = {}
    for event in found.events:
        if event.date in holidays:
            raise BankHolidaysFormatError(f"{event.date.isoformat()} is listed twice")
        holidays[event.date] = event.title
    return holidays
