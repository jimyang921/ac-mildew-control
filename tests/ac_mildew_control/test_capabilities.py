"""Partial capability sets must still allow normal AC operation."""

import pytest
from homeassistant.components.climate import HVACMode
from test_adjust import BASE, CLIMATE, call, create

pytestmark = pytest.mark.asyncio


async def test_no_fan_disables_only_mildew_entities_and_recovers(home):
    hass, unit = home
    unit._attr_hvac_modes = [HVACMode.OFF, HVACMode.COOL]
    unit.async_write_ha_state()
    await create(hass, unit.entity_id, preview=False)
    ids = [
        f"{domain}.{BASE}_{key}"
        for domain, key in [
            ("number", "mildew_minutes"),
            ("button", "stop_mildew"),
            ("button", "cancel_mildew"),
            ("sensor", "mildew_remaining"),
            ("binary_sensor", "drying"),
            ("switch", "mildew"),
        ]
    ]
    assert all(hass.states.is_state(i, "unavailable") for i in ids)
    assert not hass.states.get(CLIMATE).attributes["mildew_supported"]
    assert not hass.states.get(CLIMATE).attributes["mildew_enabled"]
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    await call(hass, f"button.{BASE}_increase_timer", "press")
    assert hass.states.is_state(f"sensor.{BASE}_operation_status", "shutdown_pending")
    await call(hass, CLIMATE, "turn_off")
    assert unit.calls == [("mode", "off")]
    unit._attr_hvac_modes = [HVACMode.OFF, HVACMode.COOL, HVACMode.FAN_ONLY]
    unit.async_write_ha_state()
    await hass.async_block_till_done()
    assert all(not hass.states.is_state(i, "unavailable") for i in ids)
    assert hass.states.is_state(f"switch.{BASE}_mildew", "on")
    await call(hass, CLIMATE, "set_hvac_mode", hvac_mode="cool")
    assert hass.states.get(CLIMATE).attributes["will_dry"]


async def test_changed_resolution_after_mode_feedback_withholds_temperature(
    home, monkeypatch
):
    hass, unit = home
    unit._attr_target_temperature_step = 0.5
    unit.async_write_ha_state()
    await create(hass, unit.entity_id, preview=False)
    change = unit.async_set_hvac_mode

    async def switch(mode):
        unit._attr_target_temperature_step = 1
        await change(mode)

    monkeypatch.setattr(unit, "async_set_hvac_mode", switch)
    await call(hass, CLIMATE, "set_temperature", temperature=24.5, hvac_mode="auto")
    assert unit.calls == [("mode", "auto")]
    assert hass.states.get(CLIMATE).attributes["last_error"] == "temperature_changed"
    await call(hass, CLIMATE, "set_temperature", temperature=25)
    assert hass.states.get(CLIMATE).attributes["last_error"] is None
