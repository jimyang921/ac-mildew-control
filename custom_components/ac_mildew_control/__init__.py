"""AC Mildew Control, one independent config entry per source climate."""

import probatio
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import service
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, MAX_MINUTES, MILDEW, PLATFORMS, SHUTDOWN
from .controller import Controller, storage
from .sources import is_proxy, resolve_source


def _signed_minutes(value: object) -> int:
    """Validate box input without rounding fractional minutes or accepting booleans."""
    if (
        type(value) not in (int, float)
        or not 0 < abs(value) < MAX_MINUTES
        or int(value) != value
    ):
        raise probatio.Invalid(
            "Use a nonzero whole number of minutes between -1439 and 1439"
        )
    return int(value)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register one action for the integration's own climate entities."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "adjust_timer",
        entity_domain=Platform.CLIMATE,
        schema={
            probatio.Required("minutes"): _signed_minutes,
            probatio.Optional("timer", default="current"): probatio.In(
                ("current", SHUTDOWN, MILDEW)
            ),
        },
        func="async_adjust_timer",
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    source = resolve_source(hass, entry.data)
    if not source or not source.startswith("climate.") or is_proxy(hass, source):
        raise ConfigEntryNotReady(
            "The original climate entity is missing or is a proxy"
        )
    entry.runtime_data = controller = Controller(hass, entry, source)
    await controller.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Only remove state belonging to the deleted AC Mildew Control entry."""
    await storage(hass, entry).async_remove()
