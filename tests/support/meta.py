"""Synthetic Meta responses and bundles for tests (tests/fixtures/meta, never real data)."""

import json
from datetime import date
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parents[1] / "fixtures" / "meta"
PAGE_ID = "111"
IG_ID = "222"
SYSTEM_TOKEN = "SYSTEM-TOKEN-SYNTHETIC"
PAGE_TOKEN = "PAGE-TOKEN-SYNTHETIC"


def fixture(name: str) -> dict[str, Any]:
    body: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return body


def response(kind: str, body: dict[str, Any], day: date | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": kind, "request": f"GET synthetic {kind}", "body": body}
    if day is not None:
        out["date"] = day.isoformat()
    return out


def bundle(
    account_id: str, date_from: date, date_to: date, responses: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "mapping_version": 1,
        "account_id": account_id,
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "responses": responses,
    }


def page_bundle(date_from: date, date_to: date) -> dict[str, Any]:
    return bundle(
        PAGE_ID,
        date_from,
        date_to,
        [
            response("daily", fixture("page_daily")),
            response("views_by:is_from_ads", fixture("page_views_by_is_from_ads")),
            response("views_by:is_from_followers", fixture("page_views_by_is_from_followers")),
            response("reach:day", fixture("page_reach_day")),
            response("reach:week", fixture("page_reach_week")),
            response("reach:days_28", fixture("page_reach_days_28")),
        ],
    )


def ig_day(day: date) -> list[dict[str, Any]]:
    return [
        response("totals", fixture("ig_totals"), day),
        response("by_surface", fixture("ig_by_surface"), day),
        response("follows", fixture("ig_follows"), day),
    ]
