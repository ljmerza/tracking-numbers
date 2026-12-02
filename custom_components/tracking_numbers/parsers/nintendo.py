import logging
import re
from typing import Any, cast

from bs4 import BeautifulSoup
from ..const import EMAIL_ATTR_BODY


_LOGGER = logging.getLogger(__name__)
ATTR_NINTENDO = 'nintendo'
EMAIL_DOMAIN_NINTENDO = 'nintendo.com'


def parse_nintendo(email: dict[str, Any]) -> list[Any]:
    """Parse Nintendo tracking numbers."""
    tracking_numbers: list[Any] = []

    _LOGGER.debug(f"[Nintendo] Starting parser")

    soup = BeautifulSoup(email[EMAIL_ATTR_BODY], 'html.parser')
    links = [cast("str | None", link.get('href')) for link in soup.find_all('a')]
    for link in links:
        if not link:
            continue
        match = re.search('trackNums=(.*?)$', link)
        if match and match.group(1) not in tracking_numbers:
            tracking_numbers.append(match.group(1))

    _LOGGER.debug(f"[Nintendo] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
