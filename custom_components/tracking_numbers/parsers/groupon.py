import logging
import re
from typing import Any, cast

from bs4 import BeautifulSoup
from ..const import EMAIL_ATTR_BODY


_LOGGER = logging.getLogger(__name__)
ATTR_GROUPON = 'groupon'
EMAIL_DOMAIN_GROUPON = 'groupon.com'


def parse_groupon(email: dict[str, Any]) -> list[Any]:
    """Parse groupon tracking numbers."""
    tracking_numbers: list[Any] = []

    _LOGGER.debug(f"[Groupon] Starting parser")

    soup = BeautifulSoup(email[EMAIL_ATTR_BODY], 'html.parser')
    elements = soup.find_all('a')
    for element in elements:
        link = cast("str | None", element.get('href'))
        if not link:
            continue
        if 'track_order' in link:
            tracking_number = element.text
            if tracking_number != 'here' and tracking_number and tracking_number not in tracking_numbers:
                tracking_numbers.append(tracking_number)

    _LOGGER.debug(f"[Groupon] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
