"""Diagnostics support for Tracking Numbers."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import (
    CONF_DHL_API_KEY,
    CONF_EMAIL,
    CONF_FEDEX_CLIENT_ID,
    CONF_FEDEX_CLIENT_SECRET,
    CONF_PASSWORD,
    CONF_TRACKINGMORE_API_KEY,
    CONF_UPS_CLIENT_ID,
    CONF_UPS_CLIENT_SECRET,
    CONF_USPS_CLIENT_ID,
    CONF_USPS_CLIENT_SECRET,
)
from .coordinator import TrackingNumbersConfigEntry

TO_REDACT_CONFIG = {
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_TRACKINGMORE_API_KEY,
    CONF_USPS_CLIENT_ID,
    CONF_USPS_CLIENT_SECRET,
    CONF_UPS_CLIENT_ID,
    CONF_UPS_CLIENT_SECRET,
    CONF_FEDEX_CLIENT_ID,
    CONF_FEDEX_CLIENT_SECRET,
    CONF_DHL_API_KEY,
}

# Tracking/order numbers and their links identify real shipments (and often
# embed the customer's order), so they never leave the instance.
TO_REDACT_PACKAGE = {
    "tracking_number",
    "link",
    "order_number",
    "order_link",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TrackingNumbersConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data or {}

    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT_CONFIG),
            "options": async_redact_data(dict(entry.options), TO_REDACT_CONFIG),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval": str(coordinator.update_interval),
            "status_provider": coordinator.status_provider,
        },
        "data": {
            "count": data.get("count", 0),
            "last_update": data.get("last_update"),
            "summary": data.get("summary", {}),
            "packages": async_redact_data(data.get("packages", []), TO_REDACT_PACKAGE),
        },
    }
