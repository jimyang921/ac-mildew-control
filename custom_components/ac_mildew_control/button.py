"""Commands for the current AC Mildew Control countdown."""

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ADJUST_STEP
from .entity import ACEntity

PARALLEL_UPDATES = 0
ADJUSTMENTS = {"increase_timer": 1, "decrease_timer": -1}
BUTTONS = (
    *ADJUSTMENTS,
    "start_shutdown",
    "cancel_shutdown",
    "stop_mildew",
    "cancel_mildew",
    "pause_resume",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Expose explicit stop and cancellation as separate actions."""
    async_add_entities(CountdownButton(entry.runtime_data, key) for key in BUTTONS)


class CountdownButton(ACEntity, ButtonEntity):
    """Only cancellation is safe without a current source state."""

    ac_domain = "button"

    @property
    def available(self) -> bool:
        if (
            self.key in ("stop_mildew", "cancel_mildew")
            and not self.control.mildew_controls_available
        ):
            return False
        return self.key in ("cancel_shutdown", "cancel_mildew") or super().available

    async def async_press(self) -> None:
        if self.key in ADJUSTMENTS:
            step = self.control.settings[ADJUST_STEP]
            await self.control.async_adjust_timer(ADJUSTMENTS[self.key] * step)
            return
        await self.control.async_button(self.key)
