import logging
import re
from typing import Any, cast

from bs4 import BeautifulSoup
from ..const import EMAIL_ATTR_BODY

_LOGGER = logging.getLogger(__name__)
ATTR_TIMELESS = 'timeless'
EMAIL_DOMAIN_TIMLESS = 'timelessha.com'


def parse_timeless(email: dict[str, Any]) -> list[Any]:
    """Parse timeless tracking numbers."""
    tracking_numbers: list[Any] = []

    _LOGGER.debug(f"[Timeless] Starting parser")

    soup = BeautifulSoup(email[EMAIL_ATTR_BODY], 'html.parser')
    elements = soup.find_all('a')
    for element in elements:
        link = cast("str | None", element.get('href'))
        if not link:
            continue
        match = re.search(r'TrackConfirmAction\.action\?tLabels=(.*?)$', link)
        if match and match.group(1) not in tracking_numbers:
            tracking_numbers.append(match.group(1))

    _LOGGER.debug(f"[Timeless] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
