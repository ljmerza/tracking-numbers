import logging
import re
from typing import Any

from bs4 import BeautifulSoup
from ..const import EMAIL_ATTR_BODY


_LOGGER = logging.getLogger(__name__)
ATTR_GAMESTOP = 'gamestop'
EMAIL_DOMAIN_GAMESTOP = 'gamestop.com'


def parse_gamestop(email: dict[str, Any]) -> list[Any]:
    """Parse gamestop tracking numbers."""
    _LOGGER.debug(email)
    tracking_numbers: list[Any] = []

    matches = re.findall(r'tracking_numbers=([0-9]+)', email[EMAIL_ATTR_BODY])

    for tracking_number in matches:
        if tracking_number not in tracking_numbers:
            tracking_numbers.append(tracking_number)

    return tracking_numbers
