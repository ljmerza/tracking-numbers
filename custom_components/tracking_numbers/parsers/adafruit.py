import logging
import re
from typing import Any

from bs4 import BeautifulSoup
from ..const import EMAIL_ATTR_BODY


_LOGGER = logging.getLogger(__name__)
ATTR_ADAFRUIT = 'adafruit'
EMAIL_DOMAIN_ADAFRUIT = 'adafruit.com'


def parse_adafruit(email: dict[str, Any]) -> list[Any]:
    """Parse Adafruit tracking numbers."""
    tracking_numbers: list[Any] = []

    _LOGGER.debug(f"[Adafruit] Starting parser")

    matches = re.findall(r'Delivery Confirmation ID is (.*?) ', email[EMAIL_ATTR_BODY])
    for tracking_number in matches:
        if tracking_number not in tracking_numbers:
            tracking_numbers.append(tracking_number)

    _LOGGER.debug(f"[Adafruit] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
