import logging
import re
from typing import Any, cast

from bs4 import BeautifulSoup, Tag
from ..const import EMAIL_ATTR_BODY, EMAIL_ATTR_SUBJECT


_LOGGER = logging.getLogger(__name__)
ATTR_LOWES = 'lowes'
EMAIL_DOMAIN_LOWES = 'lowes.com'

def parse_lowes(email: dict[str, Any]) -> list[Any]:
    """Parse Lowes tracking numbers."""
    tracking_numbers: list[Any] = []
    subject = email.get(EMAIL_ATTR_SUBJECT, 'N/A')

    _LOGGER.debug(f"[Lowes] Starting parser - Subject: {subject}")

    soup = BeautifulSoup(email[EMAIL_ATTR_BODY], 'html.parser')
    elements = soup.find_all('span')

    for element in elements:
        if 'Tracking #' in element.text:
          anchor = cast(Tag, element.find("a" , recursive=False))
          link = cast("str | None", anchor.get('href'))

          order_number = re.search(r'#(\d+)', email[EMAIL_ATTR_SUBJECT])
          if order_number:
              tracking_numbers.append({
                'link': link,
                'tracking_number': order_number.group(1)
              })

    _LOGGER.debug(f"[Lowes] Parser complete - Found {len(tracking_numbers)} tracking number(s)")
    return tracking_numbers
