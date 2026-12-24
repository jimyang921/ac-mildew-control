"""Power behavior through the public proxy climate and real HA service dispatch."""

import pytest
from test_adjust import BASE, CLIMATE, call, create

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("finish", ["running", "finished", "preview"])
async def test_drying_restores_only_the_pre_fan_mode_after_reload(home, finish):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=finish == "preview")
    await call(hass, CLIMATE, "turn_off")
    if finish != "running":
        await call(hass, f"button.{BASE}_stop_mildew", "press")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await call(hass, CLIMATE, "turn_on")
    assert hass.states.is_state(CLIMATE, "cool")
    assert hass.states.get(CLIMATE).attributes["mildew_state"] == "idle"
    if finish == "preview":
        assert unit.calls == []
    else:
        assert unit.calls[-1] == ("mode", "cool")


@pytest.mark.parametrize("intervention", ["disabled", "manual", "explicit"])
async def test_normal_start_uses_native_power_after_other_operation(
    home, monkeypatch, intervention
):
    hass, unit = home

    async def power():
        unit.calls.append(("power", "on"))
        await unit.async_set_hvac_mode("dry")

    monkeypatch.setattr(unit, "async_turn_on", power)
    await create(hass, unit.entity_id, preview=False)
    if intervention != "disabled":
        await call(hass, CLIMATE, "turn_off")
        if intervention == "manual":
            await call(hass, unit.entity_id, "set_hvac_mode", hvac_mode="dry")
        else:
            await call(hass, CLIMATE, "set_hvac_mode", hvac_mode="dry")
    await call(hass, f"switch.{BASE}_mildew", "turn_off")
    await call(hass, CLIMATE, "turn_off")
    await call(hass, CLIMATE, "turn_on")
    assert ("power", "on") in unit.calls
    assert hass.states.is_state(CLIMATE, "dry")
    assert hass.states.get(CLIMATE).attributes["pending_command"] is None
