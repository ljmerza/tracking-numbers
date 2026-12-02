import logging
import re
from typing import Any, cast

from bs4 import BeautifulSoup
from ..const import EMAIL_ATTR_BODY


_LOGGER = logging.getLogger(__name__)
ATTR_WESTERN_DIGITAL = 'western_digital'
EMAIL_DOMAIN_WESTERN_DIGITAL = 'wdc.com'


def parse_western_digital(email: dict[str, Any]) -> list[Any]:
    """Parse Western Digital tracking numbers."""
    tracking_numbers: list[Any] = []

    _LOGGER.debug(f"[Western Digital] Starting parser")

    soup = BeautifulSoup(email[EMAIL_ATTR_BODY], 'html.parser')
    links = [cast("str | None", link.get('href')) for link in soup.find_all('a')]
    for link in links:
        if not link:
            continue
        match = re.search('(?<=tracknum=)(.*)', link)
        if match and match.group(1) not in tracking_numbers:
            tracking_numbers.append(match.group(1))

    _LOGGER.debug(f"[Western Digital] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
