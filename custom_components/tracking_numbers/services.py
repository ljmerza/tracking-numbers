"""Actions (services) for the Tracking Numbers integration."""
from __future__ import annotations

from functools import partial
import logging
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .const import (
    CONF_EMAIL,
    DOMAIN,
    SERVICE_ADD_MANUAL_TRACKING_NUMBER,
    SERVICE_REFRESH,
    SERVICE_REMOVE_TRACKING_NUMBER,
)
from .coordinator import TrackingNumbersConfigEntry, TrackingNumbersCoordinator

if TYPE_CHECKING:
    # Home Assistant 2026.10+ aliases voluptuous to probatio at runtime; type
    # against probatio there, but keep importing voluptuous so older cores work.
    import probatio as vol
else:
    import voluptuous as vol

_LOGGER = logging.getLogger(__name__)

ATTR_ENTITY_ID = "entity_id"
ATTR_TRACKING_NUMBER = "tracking_number"

SERVICE_ADD_MANUAL_SCHEMA = vol.Schema({
    vol.Required(ATTR_TRACKING_NUMBER): vol.Coerce(str),
    vol.Required(ATTR_ENTITY_ID): cv.entity_id,
    vol.Optional("link"): vol.Coerce(str),
    vol.Optional("carrier"): vol.Coerce(str),
    vol.Optional("origin"): vol.Coerce(str),
    vol.Optional("status"): vol.Coerce(str),
})

SERVICE_REMOVE_TRACKING_SCHEMA = vol.Schema({
    vol.Required(ATTR_TRACKING_NUMBER): vol.Coerce(str),
    vol.Required(ATTR_ENTITY_ID): cv.entity_id,
})

SERVICE_REFRESH_SCHEMA = vol.Schema({
    # An empty entity_id has always meant every account
    vol.Optional(ATTR_ENTITY_ID): vol.Any("", cv.entity_id),
})


def _coordinator_for_entity(hass: HomeAssistant, entity_id: str) -> TrackingNumbersCoordinator:
    """Return the coordinator behind one of this integration's sensors."""
    registry_entry = er.async_get(hass).async_get(entity_id)
    if (
        registry_entry is None
        or registry_entry.platform != DOMAIN
        or registry_entry.config_entry_id is None
    ):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entity_not_found",
            translation_placeholders={"entity_id": entity_id},
        )

    entry: TrackingNumbersConfigEntry | None = hass.config_entries.async_get_entry(
        registry_entry.config_entry_id
    )
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_loaded",
            translation_placeholders={"entity_id": entity_id},
        )
    return entry.runtime_data


def _tracking_number(call: ServiceCall) -> str:
    """The call's tracking number, stripped; raises when it's blank."""
    tracking_number = str(call.data[ATTR_TRACKING_NUMBER]).strip()
    if not tracking_number:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="tracking_number_required",
        )
    return tracking_number


async def _async_add_manual_tracking_number(hass: HomeAssistant, call: ServiceCall) -> None:
    """Add (or update) a manual tracking number."""
    coordinator = _coordinator_for_entity(hass, call.data[ATTR_ENTITY_ID])
    tracking_number = _tracking_number(call)

    await coordinator.async_add_manual_package(
        tracking_number,
        link=call.data.get("link"),
        carrier=call.data.get("carrier"),
        origin=call.data.get("origin"),
        status=call.data.get("status"),
    )
    _LOGGER.info("Added manual tracking number: %s", tracking_number)


async def _async_remove_tracking_number(hass: HomeAssistant, call: ServiceCall) -> None:
    """Remove a manual tracking number, or hide one parsed from email."""
    coordinator = _coordinator_for_entity(hass, call.data[ATTR_ENTITY_ID])
    tracking_number = _tracking_number(call)

    await coordinator.async_remove_tracking_number(tracking_number)
    _LOGGER.info("Removed tracking number: %s", tracking_number)


async def _async_refresh(hass: HomeAssistant, call: ServiceCall) -> None:
    """Re-scan email now, for one sensor's account or for all of them."""
    if entity_id := call.data.get(ATTR_ENTITY_ID):
        coordinators = [_coordinator_for_entity(hass, entity_id)]
    else:
        entries: list[TrackingNumbersConfigEntry] = hass.config_entries.async_entries(DOMAIN)
        coordinators = [
            entry.runtime_data
            for entry in entries
            if entry.state is ConfigEntryState.LOADED
        ]
        if not coordinators:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="no_loaded_entries",
            )

    # Not async_request_refresh: that's debounced and swallows a failed scan
    failed: list[TrackingNumbersCoordinator] = []
    for coordinator in coordinators:
        await coordinator.async_refresh()
        if not coordinator.last_update_success:
            failed.append(coordinator)

    if failed:
        coordinator = failed[0]
        err = coordinator.last_exception
        email = coordinator.config[CONF_EMAIL]
        if isinstance(err, ConfigEntryAuthFailed):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="refresh_auth_failed",
                translation_placeholders={"email": email},
            ) from err
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="refresh_failed",
            translation_placeholders={"email": email, "error": str(err)},
        ) from err
    _LOGGER.info("Forced refresh for tracking numbers")


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_MANUAL_TRACKING_NUMBER,
        partial(_async_add_manual_tracking_number, hass),
        schema=SERVICE_ADD_MANUAL_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_TRACKING_NUMBER,
        partial(_async_remove_tracking_number, hass),
        schema=SERVICE_REMOVE_TRACKING_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH,
        partial(_async_refresh, hass),
        schema=SERVICE_REFRESH_SCHEMA,
    )
