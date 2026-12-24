"""Room preference for automatic drying on shutdown."""

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import MILDEW
from .entity import ACEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the drying preference even if the source is temporarily unavailable."""
    async_add_entities([DryingSwitch(entry.runtime_data, MILDEW)])


class DryingSwitch(ACEntity, SwitchEntity):
    """Changing the preference does not interrupt a running cycle."""

    ac_domain = "switch"

    @property
    def available(self) -> bool:
        return self.control.mildew_controls_available

    @property
    def is_on(self) -> bool:
        return self.control.settings[self.key]

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.control.async_setting(self.key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.control.async_setting(self.key, False)
