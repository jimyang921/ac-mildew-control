"""Distinguish managed drying from ordinary fan-only operation."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ACEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Report controller-owned drying on the room device."""
    async_add_entities([Drying(entry.runtime_data, "drying")])


class Drying(ACEntity, BinarySensorEntity):
    """Mirror whether the unit is currently being dried."""

    ac_domain = "binary_sensor"

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    @property
    def available(self) -> bool:
        return super().available and self.control.mildew_controls_available

    @property
    def is_on(self) -> bool:
        return self.control.drying
