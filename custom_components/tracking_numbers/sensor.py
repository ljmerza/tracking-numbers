"""Support for Tracking Numbers sensor."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, CONF_EMAIL
from .coordinator import TrackingNumbersConfigEntry, TrackingNumbersCoordinator

_LOGGER = logging.getLogger(__name__)

# The coordinator does all the fetching, so entity updates don't need limiting
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TrackingNumbersConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Tracking Numbers sensor from a config entry."""
    coordinator = entry.runtime_data

    async_add_entities([TrackingNumbersSensor(coordinator, entry)])


class TrackingNumbersSensor(CoordinatorEntity[TrackingNumbersCoordinator], SensorEntity):
    """Representation of a Tracking Numbers sensor."""

    # Device name is the email address and the entity name is "Tracking Numbers",
    # so the friendly name and entity_id stay "<email> Tracking Numbers" /
    # sensor.<email>_tracking_numbers like before has_entity_name.
    _attr_has_entity_name = True
    _attr_translation_key = "tracking_numbers"

    def __init__(
        self,
        coordinator: TrackingNumbersCoordinator,
        entry: TrackingNumbersConfigEntry,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)

        self._attr_unique_id = f"{entry.entry_id}_tracking_numbers"

        # Device info for grouping
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.data[CONF_EMAIL],
            manufacturer="Tracking Numbers Integration",
            model="Email Package Tracker",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> int:
        """Return the state of the sensor (package count)."""
        if self.coordinator.data:
            count: int = self.coordinator.data.get("count", 0)
            return count
        return 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the state attributes with flat packages array."""
        if not self.coordinator.data:
            return {
                "packages": [],
                "summary": {},
                "count": 0,
            }

        return {
            "packages": self.coordinator.data.get("packages", []),
            "summary": self.coordinator.data.get("summary", {}),
            "count": self.coordinator.data.get("count", 0),
            "last_update": self.coordinator.data.get("last_update"),
        }
