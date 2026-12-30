"""Room preferences for countdown durations and adjustment step."""

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DURATION_LIMITS, THRESHOLD
from .entity import ACEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Expose the duration preferences on the room device."""
    async_add_entities(Duration(entry.runtime_data, key) for key in DURATION_LIMITS)


class Duration(ACEntity, NumberEntity):
    """Accept whole minutes within the bounds for this setting."""

    ac_domain = "number"

    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, controller, key: str) -> None:
        super().__init__(controller, key)
        self._attr_native_min_value, self._attr_native_max_value = DURATION_LIMITS[key]

    @property
    def available(self) -> bool:
        return (
            self.key not in ("mildew_minutes", THRESHOLD)
            or self.control.mildew_controls_available
        )

    @property
    def native_value(self) -> int:
        return self.control.settings[self.key]

    async def async_set_native_value(self, value: float) -> None:
        low, high = DURATION_LIMITS[self.key]
        if not low <= value <= high or not float(value).is_integer():
            raise ServiceValidationError(f"Duration must be {low}–{high} whole minutes")
        await self.control.async_setting(self.key, int(value))
