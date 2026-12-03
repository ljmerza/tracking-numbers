import logging
import re
from typing import Any, cast

from bs4 import BeautifulSoup
from ..const import EMAIL_ATTR_BODY


_LOGGER = logging.getLogger(__name__)
ATTR_NEWEGG = 'newegg'
EMAIL_DOMAIN_NEWEGG = 'newegg.com'


def parse_newegg(email: dict[str, Any]) -> list[Any]:
    """Parse Newegg tracking numbers."""
    tracking_numbers: list[Any] = []

    _LOGGER.debug(f"[Newegg] Starting parser")

    soup = BeautifulSoup(email[EMAIL_ATTR_BODY], 'html.parser')

    link_urls = [cast("str | None", link.get('href')) for link in soup.find_all('a')]
    for link in link_urls:
        if not link:
            continue
        match = re.search('TrackingNumber=(.*?)&', link)
        if match and match.group(1) not in tracking_numbers:
            tracking_numbers.append(match.group(1))

    # sometimes tracking numbers are text in a link
    strongs = [link for link in soup.find_all('strong')]
    for strong in strongs:
        if not strong.get_text():
            continue
        match = re.search('Tracking Number', strong.get_text())
        if match:
            link_texts = [link.get_text() for link in
                          strong.find_all("a", recursive=False)]
            for link_text in link_texts:
                if not link_text:
                    continue
                if link_text not in tracking_numbers:
                    tracking_numbers.append(link_text)

    _LOGGER.debug(f"[Newegg] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
