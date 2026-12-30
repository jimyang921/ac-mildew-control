"""Expose one climate per AC Mildew Control entry, forwarding writes through its controller."""

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    HVACAction,
    HVACMode,
)
from homeassistant.components.climate import ClimateEntityFeature as Feature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_SUPPORTED_FEATURES, PRECISION_TENTHS
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ACEntity
from .temperature import validate_temperature

PARALLEL_UPDATES = 0  # The controller serializes operations for its own room.


# The source State mixes entity metadata, standard climate fields and vendor
# readings. Do not reintroduce hidden controls or override our virtual off state.
_RESERVED_ATTRIBUTES = frozenset(
    [
        "friendly_name",
        "icon",
        "entity_picture",
        "assumed_state",
        "restored",
        "supported_features",
        "device_class",
        "state_class",
        "unit_of_measurement",
        "attribution",
        "entity_id",
        "unique_id",
        "hvac_mode",
        "hvac_modes",
        "hvac_action",
        "temperature",
        "temperature_unit",
        "min_temp",
        "max_temp",
        "target_temp_step",
        "target_temp_low",
        "target_temp_high",
        "current_temperature",
        "humidity",
        "current_humidity",
        "min_humidity",
        "max_humidity",
        "target_humidity_step",
        "fan_mode",
        "fan_modes",
        "preset_mode",
        "preset_modes",
        "swing_mode",
        "swing_modes",
        "swing_horizontal_mode",
        "swing_horizontal_modes",
    ]
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the climate platform."""
    async_add_entities([ACClimate(entry.runtime_data)])


def _mirror(key: str, default: Any = None) -> property:
    """Read the latest State instead of caching the first capabilities seen."""
    return property(lambda entity: entity._source.get(key, default))


class ACClimate(ACEntity, ClimateEntity):
    """The climate interface hides only controller-owned drying from clients."""

    ac_domain = "climate"

    _attr_name = None
    _attr_precision = PRECISION_TENTHS

    def __init__(self, controller) -> None:
        super().__init__(controller, "climate")

    @property
    def _source(self):
        state = self.control.state
        return state.attributes if state is not None else {}

    @property
    def native_temperature_unit(self) -> str:
        # Source State and outbound climate services both use HA's display units.
        return self.hass.config.units.temperature_unit

    @property
    def min_temp(self) -> float:
        return self._source.get("min_temp", super().min_temp)

    @property
    def max_temp(self) -> float:
        return self._source.get("max_temp", super().max_temp)

    native_current_temperature = _mirror("current_temperature")
    native_target_temperature = _mirror("temperature")
    native_target_temperature_low = _mirror("target_temp_low")
    native_target_temperature_high = _mirror("target_temp_high")
    target_temperature_step = _mirror("target_temp_step")
    current_humidity = _mirror("current_humidity")
    target_humidity = _mirror("humidity")
    min_humidity = _mirror("min_humidity", 30)
    max_humidity = _mirror("max_humidity", 99)
    target_humidity_step = _mirror("target_humidity_step")
    fan_mode = _mirror("fan_mode")
    fan_modes = _mirror("fan_modes")
    swing_mode = _mirror("swing_mode")
    swing_modes = _mirror("swing_modes")
    swing_horizontal_mode = _mirror("swing_horizontal_mode")
    swing_horizontal_modes = _mirror("swing_horizontal_modes")
    preset_mode = _mirror("preset_mode")
    preset_modes = _mirror("preset_modes")

    @property
    def hvac_modes(self) -> list[HVACMode]:
        return [
            HVACMode(m) for m in self._source.get("hvac_modes") or () if m in HVACMode
        ]

    @property
    def hvac_mode(self) -> HVACMode | None:
        if self.control.drying:
            return HVACMode.OFF
        state = self.control.state
        return HVACMode(state.state) if state and state.state in HVACMode else None

    @property
    def hvac_action(self) -> HVACAction | None:
        if self.control.drying:
            return HVACAction.OFF
        action = self._source.get("hvac_action")
        return HVACAction(action) if action in HVACAction else None

    @property
    def supported_features(self) -> Feature:
        attrs = self._source
        supported = Feature(attrs.get(ATTR_SUPPORTED_FEATURES, 0))
        # Never manufacture a two-setpoint device from a single temperature.
        available = Feature.TARGET_TEMPERATURE | Feature.TARGET_HUMIDITY
        if "target_temp_low" in attrs and "target_temp_high" in attrs:
            available |= Feature.TARGET_TEMPERATURE_RANGE
        if self.fan_modes:
            available |= Feature.FAN_MODE
        if self.preset_modes:
            available |= Feature.PRESET_MODE
        if self.swing_modes:
            available |= Feature.SWING_MODE
        if self.swing_horizontal_modes:
            available |= Feature.SWING_HORIZONTAL_MODE
        power = supported & (Feature.TURN_ON | Feature.TURN_OFF)
        if HVACMode.OFF in self.hvac_modes:
            power |= Feature.TURN_OFF
            if any(m != HVACMode.OFF for m in self.hvac_modes):
                power |= Feature.TURN_ON
        return (supported & available) | power

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        vendor = {
            key: value
            for key, value in self._source.items()
            if key not in _RESERVED_ATTRIBUTES
        }
        return {**vendor, **self.control.attributes}

    async def async_adjust_timer(self, minutes: int, timer: str = "current") -> None:
        """Shift the countdown for the targeted room."""
        await self.control.async_adjust_timer(minutes, timer)

    async def async_start_shutdown(self, minutes: int | None = None) -> None:
        """Start or restart the shutdown countdown, by default with the saved time."""
        await self.control.async_start_shutdown(minutes)

    async def async_cancel_timer(self, timer: str = "current") -> None:
        """Drop a countdown and leave the unit running as it is."""
        await self.control.async_cancel_timer(timer)

    async def async_stop_mildew(self) -> None:
        await self.control.async_button("stop_mildew")

    async def async_turn_on(self) -> None:
        await self.control.async_turn_on()

    async def async_turn_off(self) -> None:
        await self.control.async_mode("off")

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self.control.async_mode(str(hvac_mode))

    async def async_set_temperature(self, **kwargs: Any) -> None:
        # HA may include a target selector in kwargs. Never redirect to that target.
        if kwargs.get("hvac_mode") == HVACMode.OFF:
            await self.async_turn_off()
            return
        if (
            "temperature" in kwargs
            and self.supported_features & Feature.TARGET_TEMPERATURE
        ):
            data = {"temperature": kwargs["temperature"]}
        elif (
            "target_temp_low" in kwargs
            and "target_temp_high" in kwargs
            and self.supported_features & Feature.TARGET_TEMPERATURE_RANGE
        ):
            data = {k: kwargs[k] for k in ("target_temp_low", "target_temp_high")}
        else:
            raise ServiceValidationError(
                "Unsupported temperature target for this climate"
            )
        validate_temperature(self._source, data)
        if (mode := kwargs.get("hvac_mode")) is not None:
            if mode not in self.hvac_modes:
                raise ServiceValidationError("Unsupported HVAC mode for this climate")
            data["hvac_mode"] = str(mode)
        await self.control.async_command("set_temperature", data)

    async def async_set_humidity(self, humidity: int) -> None:
        await self.control.async_command("set_humidity", {"humidity": humidity})

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self.control.async_command("set_fan_mode", {"fan_mode": fan_mode})

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self.control.async_command(
            "set_preset_mode", {"preset_mode": preset_mode}
        )

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        await self.control.async_command("set_swing_mode", {"swing_mode": swing_mode})

    async def async_set_swing_horizontal_mode(self, swing_horizontal_mode: str) -> None:
        await self.control.async_command(
            "set_swing_horizontal_mode",
            {"swing_horizontal_mode": swing_horizontal_mode},
        )
