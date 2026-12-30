"""Operation status and remaining time on internal countdowns."""

from typing import ClassVar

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
        [
            OperationStatus(entry.runtime_data, "operation_status"),
            Remaining(entry.runtime_data, MILDEW),
            Remaining(entry.runtime_data, SHUTDOWN),
            TimerState(entry.runtime_data, MILDEW),
            TimerState(entry.runtime_data, SHUTDOWN),
        ]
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
        return self.kind != MILDEW or self.control.mildew_controls_available

    @property
    def native_value(self) -> int:
        return self.control.remaining(self.kind)


class TimerState(ACEntity, SensorEntity):
    """Present a countdown with the states and attributes of a timer helper."""

    ac_domain = "sensor"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = ["idle", "active", "paused"]

    def __init__(self, controller, kind: str) -> None:
        super().__init__(controller, f"{kind}_timer")
        self.kind = kind

    @property
    def available(self) -> bool:
        return self.kind != MILDEW or self.control.mildew_controls_available

    @property
    def native_value(self) -> str:
        return self.control.timer(self.kind)["state"]

    @property
    def extra_state_attributes(self):
        timer = self.control.timer(self.kind)
        return {
            "finishes_at": timer["finishes_at"],
            "remaining": timer["remaining"],
            "timer_kind": self.kind,
            # Lets one dashboard card act on whichever room it shows.
            "climate_entity": self.control.entity_id("climate", "climate"),
        }


class OperationStatus(ACEntity, SensorEntity):
    """Expose modes, not inferred compressor activity. Keep warnings in details."""

    ac_domain = "sensor"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = [
        "off",
        "cool",
        "heat",
        "dry",
        "auto",
        "heat_cool",
        "fan_only",
        "mildew",
        "shutdown_pending",
        "confirming",
        "retrying",
        "error",
    ]

    @property
    def native_value(self) -> str | None:
        state = self.control.state
        if not state:
            return None
        details = self.control.attributes
        if details["pending_command"]:
            return "retrying" if details["command_attempts"] > 1 else "confirming"
        if set(details["control_issues"]) - {
            "drying_skipped",
            "fan_setting_unconfirmed",
            "swing_setting_unconfirmed",
        }:
            return "error"
        if self.control.drying:
            return "mildew"
        if details["shutdown_state"] != "idle":
            return "shutdown_pending"
        return state.state if state.state in self._attr_options else None

    @property
    def extra_state_attributes(self):
        return self.control.attributes
