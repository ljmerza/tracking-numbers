import logging
from typing import Any, cast

from bs4 import BeautifulSoup, Tag
from ..const import EMAIL_ATTR_BODY


_LOGGER = logging.getLogger(__name__)
ATTR_GUITAR_CENTER = 'guitar_center'
EMAIL_DOMAIN_GUITAR_CENTER = 'guitarcenter.com'


def parse_guitar_center(email: dict[str, Any]) -> list[Any]:
    """Parse Guitar Center tracking numbers."""
    tracking_numbers: list[Any] = []

    _LOGGER.debug(f"[Guitar Center] Starting parser")

    soup = BeautifulSoup(email[EMAIL_ATTR_BODY], 'html.parser')
    elements = [element for element in soup.find_all('td')]
    for element in elements:
        if 'Tracking:' in element.text:
            tracking_link = cast(Tag, element.find("a", recursive=False))
            tracking_number = tracking_link.text
            if tracking_number not in tracking_numbers:
                tracking_numbers.append(tracking_number)

    _LOGGER.debug(f"[Guitar Center] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
