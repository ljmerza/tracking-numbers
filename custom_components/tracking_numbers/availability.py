"""Log once when a status API stops answering and once when it's back."""
from __future__ import annotations

import logging


class AvailabilityLog:
    """Tracks whether one API is reachable so an outage isn't logged per request."""

    def __init__(self, logger: logging.Logger, name: str) -> None:
        self._logger = logger
        self._name = name
        self.unavailable = False

    def failed(self, reason: str) -> None:
        """A request failed: info the first time, debug while it stays down."""
        if self.unavailable:
            self._logger.debug("%s is still unavailable: %s", self._name, reason)
            return
        self.unavailable = True
        self._logger.info("%s is unavailable: %s", self._name, reason)

    def succeeded(self) -> None:
        """A request got an answer: info once if it was down."""
        if self.unavailable:
            self.unavailable = False
            self._logger.info("%s is available again", self._name)
