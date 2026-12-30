"""Representative HA capability profiles, with no credentials or device I/O."""

import pytest
from homeassistant.components.climate import ClimateEntityFeature as Feature
from homeassistant.components.climate import HVACMode
from homeassistant.exceptions import ServiceValidationError
from test_adjust import BASE, CLIMATE, call, create, deadline

from custom_components.ac_mildew_control import controller

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("profile", ["local_daikin", "jci_hitachi", "mode_only"])
async def test_scheduled_drying_expiry_and_power_cycle(home, monkeypatch, profile):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    features = Feature.TARGET_TEMPERATURE
    modes = ["off", "cool", "dry", "fan_only"]
    if profile != "mode_only":
        modes += ["heat", "auto"]
        features |= Feature.TURN_ON | Feature.TURN_OFF | Feature.FAN_MODE
    if profile == "local_daikin":
        unit._attr_fan_modes = ["Quiet", "Auto", *[f"Level {i}" for i in range(1, 6)]]
        unit._attr_swing_modes = ["off", "both", "vertical", "horizontal"]
        unit._attr_extra_state_attributes = {
            "outside_temperature": 29,
            "energy_today": 2.3,
            "runtime_today": 145,
        }
        features |= Feature.SWING_MODE
        low, high, step = 10, 30, 0.5
    elif profile == "jci_hitachi":
        unit._attr_fan_modes = ["auto", "silent", "low", "medium", "high"]
        unit._attr_fan_mode = "low"
        unit._attr_preset_modes = [
            "none",
            "eco",
            "Mold Prev",
            "Eco & Mold Prev",
            "boost",
        ]
        unit._attr_preset_mode = "none"
        features |= Feature.PRESET_MODE
        low, high, step = 16, 32, 1
    else:
        low, high, step = 18, 28, 1
    unit._attr_hvac_modes = [HVACMode(mode) for mode in modes]
    unit._attr_supported_features = features
    unit._attr_min_temp = low
    unit._attr_max_temp = high
    unit._attr_target_temperature_step = step
    unit.async_write_ha_state()
    entry = await create(hass, unit.entity_id, preview=False)
    attrs = hass.states.get(CLIMATE).attributes
    assert attrs["hvac_modes"] == modes
    assert (attrs["min_temp"], attrs["max_temp"], attrs["target_temp_step"]) == (
        low,
        high,
        step,
    )
    assert ("swing_modes" in attrs) == (profile == "local_daikin")
    assert ("preset_modes" in attrs) == (profile == "jci_hitachi")
    assert ("fan_modes" in attrs) == (profile != "mode_only")
    if profile == "local_daikin":
        assert attrs["energy_today"] == 2.3
        await call(hass, CLIMATE, "set_temperature", temperature=25.5)
    else:
        with pytest.raises(ServiceValidationError):
            await call(hass, CLIMATE, "set_temperature", temperature=25.5)
        assert unit.calls == []
    await call(hass, CLIMATE, "set_hvac_mode", hvac_mode="dry")
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    for kind, expected in [("shutdown", "fan_only"), ("mildew", "off")]:
        now = deadline(hass, kind).timestamp() + 0.1
        await entry.runtime_data.async_reconcile()
        await hass.async_block_till_done()
        assert hass.states.is_state(unit.entity_id, expected)
    await call(hass, CLIMATE, "turn_on")
    assert hass.states.is_state(unit.entity_id, "dry")
    assert hass.states.is_state(f"sensor.{BASE}_operation_status", "dry")
    if profile == "mode_only":
        await call(hass, f"switch.{BASE}_mildew", "turn_off")
        await call(hass, CLIMATE, "turn_off")
        await call(hass, CLIMATE, "turn_on")
        assert hass.states.is_state(unit.entity_id, "cool")
