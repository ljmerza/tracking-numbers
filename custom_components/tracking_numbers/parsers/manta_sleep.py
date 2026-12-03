import logging
import re
from typing import Any, cast

from bs4 import BeautifulSoup
from ..const import EMAIL_ATTR_BODY


_LOGGER = logging.getLogger(__name__)
ATTR_MANTA_SLEEP = 'manta_sleep'
EMAIL_DOMAIN_MANTA_SLEEP = 'mantasleep.com'


def parse_manta_sleep(email: dict[str, Any]) -> list[Any]:
    """Parse Manta Sleep tracking numbers."""
    tracking_numbers: list[Any] = []

    _LOGGER.debug(f"[Manta Sleep] Starting parser")

    soup = BeautifulSoup(email[EMAIL_ATTR_BODY], 'html.parser')

    link_urls = [cast("str | None", link.get('href')) for link in soup.find_all('a')]
    for link in link_urls:
        if not link:
            continue
        match = re.search('trackingnumber=(.*?)$', link)
        if match and match.group(1) not in tracking_numbers:
            tracking_numbers.append(match.group(1))

    _LOGGER.debug(f"[Manta Sleep] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
