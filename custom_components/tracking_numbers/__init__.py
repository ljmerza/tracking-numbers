"""The Tracking Numbers integration."""
from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .config_flow import CONNECTION_KEYS
from .const import CONF_SCAN_INTERVAL, DOMAIN
from .coordinator import TrackingNumbersConfigEntry, TrackingNumbersCoordinator
from .services import async_setup_services

PLATFORMS: list[Platform] = [Platform.SENSOR]

# This integration can only be set up from config entries
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Tracking Numbers component."""
    async_setup_services(hass)
    return True


async def async_migrate_entry(
    hass: HomeAssistant, entry: TrackingNumbersConfigEntry
) -> bool:
    """Move older entries to the current data and options layout."""
    if entry.version > 1:
        # Written by a newer version of the integration that we don't understand
        return False

    if entry.minor_version < 2:
        # Before 1.2 the setup form saved everything to data and scan_interval set
        # the polling interval. Keep the login in data, move the scan settings to
        # options (anything already set in options wins) and drop scan_interval.
        data = {key: value for key, value in entry.data.items() if key in CONNECTION_KEYS}
        options = {
            key: value for key, value in entry.data.items() if key not in CONNECTION_KEYS
        }
        options.update(entry.options)
        options.pop(CONF_SCAN_INTERVAL, None)
        hass.config_entries.async_update_entry(
            entry, data=data, options=options, minor_version=2
        )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: TrackingNumbersConfigEntry) -> bool:
    """Set up Tracking Numbers from a config entry."""
    coordinator = TrackingNumbersCoordinator(hass, entry)

    # Fetch initial data
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator

    # Set up platforms
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Register options update listener
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: TrackingNumbersConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: TrackingNumbersConfigEntry) -> None:
    """Clear this entry's repair issues when it's deleted."""
    prefix = f"carrier_auth_failed_{entry.entry_id}_"
    for domain, issue_id in list(ir.async_get(hass).issues):
        if domain == DOMAIN and issue_id.startswith(prefix):
            ir.async_delete_issue(hass, DOMAIN, issue_id)


async def async_reload_entry(hass: HomeAssistant, entry: TrackingNumbersConfigEntry) -> None:
    """Reload config entry when options change."""
    # Reauth and reconfigure only change data and reload the entry themselves,
    # reloading here too would log in to IMAP twice
    if entry.options == entry.runtime_data.options:
        return
    await hass.config_entries.async_reload(entry.entry_id)
