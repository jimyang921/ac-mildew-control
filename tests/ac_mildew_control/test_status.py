"""Dashboard state and timer details in a single HA enum sensor."""

import pytest
from test_adjust import BASE, CLIMATE, call, create

STATUS = f"sensor.{BASE}_operation_status"
pytestmark = pytest.mark.asyncio


async def test_status_distinguishes_manual_fan_from_drying_and_tracks_timer(home):
    hass, unit = home
    await create(hass, unit.entity_id, preview=False)
    assert hass.states.is_state(STATUS, "cool")
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    assert hass.states.is_state(STATUS, "shutdown_pending")
    assert hass.states.get(STATUS).attributes["actual_hvac_mode"] == "cool"
    await call(hass, f"button.{BASE}_pause_resume", "press")
    assert hass.states.get(STATUS).attributes["shutdown_state"] == "paused"
    await call(hass, CLIMATE, "turn_off")
    assert hass.states.is_state(CLIMATE, "off")
    assert hass.states.is_state(STATUS, "mildew")
    await call(hass, f"button.{BASE}_cancel_mildew", "press")
    assert hass.states.is_state(STATUS, "fan_only")
    # The coil has not been dried yet, so turning off starts drying again.
    await call(hass, CLIMATE, "turn_off")
    assert hass.states.is_state(STATUS, "mildew")
    await call(hass, f"button.{BASE}_stop_mildew", "press")
    assert hass.states.is_state(STATUS, "off")
    hass.states.async_remove(unit.entity_id)
    await hass.async_block_till_done()
    assert hass.states.is_state(STATUS, "unavailable")
