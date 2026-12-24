"""Remaining time on AC Mildew Control's internal countdowns."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import MILDEW, SHUTDOWN
from .entity import ACEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Expose remaining minutes without polling the appliance."""
    async_add_entities(
        Remaining(entry.runtime_data, kind) for kind in (MILDEW, SHUTDOWN)
    )


class Remaining(ACEntity, SensorEntity):
    """Report the countdown independently of device connectivity."""

    ac_domain = "sensor"

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    def __init__(self, controller, kind: str) -> None:
        super().__init__(controller, f"{kind}_remaining")
        self.kind = kind

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> int:
        return self.control.remaining(self.kind)
