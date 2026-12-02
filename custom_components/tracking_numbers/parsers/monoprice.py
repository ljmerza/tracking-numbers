import logging
import re
from typing import Any, cast

from bs4 import BeautifulSoup
from ..const import EMAIL_ATTR_BODY


_LOGGER = logging.getLogger(__name__)
ATTR_MONOPRICE = 'monoprice'
EMAIL_DOMAIN_MONOPRICE = 'monoprice.com'


def parse_monoprice(email: dict[str, Any]) -> list[Any]:
    """Parse Monoprice tracking numbers."""
    tracking_numbers: list[Any] = []

    _LOGGER.debug(f"[Monoprice] Starting parser")

    soup = BeautifulSoup(email[EMAIL_ATTR_BODY], 'html.parser')
    links = [cast("str | None", element.get('href')) for element in soup.find_all('a')]
    for link in links:
        if not link:
            continue
        match = re.search('TRK=(.*?)&', link)
        if match and match.group(1) not in tracking_numbers:
            tracking_numbers.append(match.group(1))

    _LOGGER.debug(f"[Monoprice] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
