"""Tests for the shared delivery date extraction."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from custom_components.tracking_numbers.const import (
    EMAIL_ATTR_BODY,
    EMAIL_ATTR_DATE,
    EMAIL_ATTR_SUBJECT,
)
from custom_components.tracking_numbers.parsers.delivery_date import (
    _resolve,
    extract_delivery_dates,
)


def email(body: str, sent: Any = "2026-11-02T15:00:00") -> dict[str, Any]:
    """An email dict, sent on Monday 2026-11-02 unless told otherwise."""
    return {EMAIL_ATTR_SUBJECT: "", EMAIL_ATTR_BODY: body, EMAIL_ATTR_DATE: sent}


@pytest.mark.parametrize(
    ("body", "sent", "expected"),
    [
        ("Arriving tomorrow", "2026-11-02T15:00:00", {"estimated_delivery": "2026-11-03"}),
        ("Estimated delivery: 11/05/26", "2026-11-02T15:00:00", {"estimated_delivery": "2026-11-05"}),
        (
            "Arriving tomorrow",
            datetime(2026, 11, 2, 15, tzinfo=timezone.utc),
            {"estimated_delivery": "2026-11-03"},
        ),
        # A weekday in a delivered email looks back from the send date (a Wednesday)
        ("Your package was delivered Monday", "2026-11-04T15:00:00", {"delivered_date": "2026-11-02"}),
        # A December email about January is next year
        ("Arriving Jan 3", "2026-12-20T15:00:00", {"estimated_delivery": "2027-01-03"}),
        # A January email about a December delivery is last year
        ("Delivered on Dec 30", "2027-01-02T15:00:00", {"delivered_date": "2026-12-30"}),
        ("Estimated delivery Feb 30", "2026-11-02T15:00:00", {}),
        ("Estimated to arrive in 1-3 days", "2026-11-02T15:00:00", {"estimated_delivery": "2026-11-05"}),
        # Two business days from a Friday skips the weekend
        ("Arrives in 2 business days", "2026-11-06T15:00:00", {"estimated_delivery": "2026-11-10"}),
        ("Estimated delivery: Oct 14 - Oct 17", "2026-10-01T15:00:00", {"estimated_delivery": "2026-10-17"}),
        ("Arriving Oct 5-13", "2026-10-01T15:00:00", {"estimated_delivery": "2026-10-13"}),
        ("Arriving Feb 27-31", "2026-02-01T15:00:00", {"estimated_delivery": "2026-02-27"}),
        ("Arriving Oct 14 to soon", "2026-10-01T15:00:00", {"estimated_delivery": "2026-10-14"}),
        # "will be delivered" is a promise, not a delivery
        (
            "Your order will be delivered on Friday",
            "2026-11-02T15:00:00",
            {"estimated_delivery": "2026-11-06"},
        ),
        # Delivered with no date, or a date after the email, means the send date
        ("Your package was delivered.", "2026-11-02T15:00:00", {"delivered_date": "2026-11-02"}),
        ("Your package was delivered Nov 20", "2026-11-02T15:00:00", {"delivered_date": "2026-11-02"}),
        ("Your package is out for delivery", "2026-11-02T15:00:00", {"estimated_delivery": "2026-11-02"}),
    ],
)
def test_extract_delivery_dates(body: str, sent: Any, expected: dict[str, str]) -> None:
    """Each wording resolves against the email's send date."""
    assert extract_delivery_dates(email(body, sent)) == expected


def test_unreadable_send_date_uses_today() -> None:
    """A send date that isn't ISO falls back to today."""
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert extract_delivery_dates(email("Arriving tomorrow", "not a date")) == {
        "estimated_delivery": tomorrow
    }


def test_unreadable_body() -> None:
    """A body the HTML parser chokes on gives no dates instead of an error."""
    with patch(
        "custom_components.tracking_numbers.parsers.delivery_date.BeautifulSoup",
        side_effect=ValueError("bad markup"),
    ):
        assert extract_delivery_dates(email("Arriving tomorrow")) == {}


def test_resolve_unknown_match() -> None:
    """A match without any of the date groups resolves to nothing."""
    match = re.match(r"(?P<other>x)", "x")
    assert match is not None
    assert _resolve(match, date(2026, 11, 2), past=False) is None


def test_relative_dates_use_the_users_timezone() -> None:
    """02:00 UTC on Nov 3 is still Nov 2 in New York, so tomorrow is Nov 3."""
    sent = "2026-11-03T02:00:00"
    assert extract_delivery_dates(email("Arriving tomorrow", sent)) == {
        "estimated_delivery": "2026-11-04"
    }
    assert extract_delivery_dates(
        email("Arriving tomorrow", sent), ZoneInfo("America/New_York")
    ) == {"estimated_delivery": "2026-11-03"}
