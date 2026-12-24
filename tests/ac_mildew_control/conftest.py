"""Run config flows, entity services and lifecycle in a disposable HA Core instance.

The only appliance here is an in-memory ClimateEntity. Never use an existing HA
configuration, read API tokens, start a frontend, or connect to a real device.
"""

from pathlib import Path
from typing import ClassVar

import pytest_asyncio
from homeassistant import bootstrap, config_entries, loader
from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.components.climate.const import DATA_COMPONENT
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

DOMAIN = "ac_mildew_control"
SOURCE = "climate.office_unit"


class OfficeUnit(ClimateEntity):
    """Respond to the actual climate service handlers without physical I/O."""

    _attr_unique_id = "ac-test-office-unit"
    _attr_name = "Office Unit"
    _attr_should_poll = False
    _attr_hvac_modes: ClassVar = [
        HVACMode.OFF,
        HVACMode.AUTO,
        HVACMode.COOL,
        HVACMode.DRY,
        HVACMode.FAN_ONLY,
    ]
    _attr_hvac_mode = HVACMode.COOL
    _attr_fan_modes: ClassVar = ["Auto", "Quiet"]
    _attr_fan_mode = "Auto"
    _attr_swing_modes: ClassVar = ["both", "off"]
    _attr_swing_mode = "both"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_target_temperature = 24
    _attr_supported_features = (
        ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
        | ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.SWING_MODE
    )

    def __init__(self):
        self.calls = []

    async def async_set_hvac_mode(self, hvac_mode):
        self.calls.append(("mode", hvac_mode))
        self._attr_hvac_mode = HVACMode(hvac_mode)
        self.async_write_ha_state()

    async def async_turn_off(self):
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_turn_on(self):
        await self.async_set_hvac_mode(HVACMode.AUTO)

    async def async_set_temperature(self, **kwargs):
        self.calls.append(("temperature", kwargs["temperature"]))
        self._attr_native_target_temperature = kwargs["temperature"]
        self.async_write_ha_state()

    async def async_set_fan_mode(self, fan_mode):
        self.calls.append(("fan", fan_mode))
        self._attr_fan_mode = fan_mode
        self.async_write_ha_state()

    async def async_set_swing_mode(self, swing_mode):
        self.calls.append(("swing", swing_mode))
        self._attr_swing_mode = swing_mode
        self.async_write_ha_state()


@pytest_asyncio.fixture
async def home(tmp_path):
    """Load only HA base registries, the synthetic climate and our component."""
    components = tmp_path / "custom_components"
    components.mkdir()
    (components / DOMAIN).symlink_to(
        Path(__file__).resolve().parents[2] / "custom_components" / DOMAIN,
        target_is_directory=True,
    )
    hass = HomeAssistant(str(tmp_path))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    try:
        assert DOMAIN in await loader.async_get_custom_components(hass)
        assert await bootstrap.async_load_base_functionality(hass)
        assert await async_setup_component(hass, "climate", {})
        await hass.async_start()
        unit = OfficeUnit()
        await hass.data[DATA_COMPONENT].async_add_entities([unit])
        await hass.async_block_till_done()
        assert unit.entity_id == SOURCE
        yield hass, unit
    finally:
        await hass.async_stop(force=True)
