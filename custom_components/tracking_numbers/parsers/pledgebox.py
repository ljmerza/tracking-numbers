import logging
import re
from typing import Any

from bs4 import BeautifulSoup
from ..const import EMAIL_ATTR_BODY, USPS_TRACKING_NUMBER_REGEX


_LOGGER = logging.getLogger(__name__)
ATTR_PLEDGEBOX = 'pledgebox'
EMAIL_DOMAIN_PLEDGEBOX = 'pledgebox.com'


def parse_pledgebox(email: dict[str, Any]) -> list[Any]:
    """Parse Pledge Box tracking numbers."""
    tracking_numbers: list[Any] = []

    _LOGGER.debug(f"[Pledgebox] Starting parser")

    soup = BeautifulSoup(email[EMAIL_ATTR_BODY], 'html.parser')
    lines = [element.text for element in soup.find_all('td')]
    for line in lines:
        if not line:
            continue
        match = re.search(r'^(\d{12})$', line)

        if match and match.group(1) not in tracking_numbers:
            tracking_numbers.append(match.group(1))

    matches = re.findall(USPS_TRACKING_NUMBER_REGEX, email[EMAIL_ATTR_BODY])
    for tracking_number in matches:
        if tracking_number not in tracking_numbers:
            tracking_numbers.append(tracking_number)

    _LOGGER.debug(f"[Pledgebox] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
