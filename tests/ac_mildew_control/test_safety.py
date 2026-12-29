"""Regression tests for delayed feedback and ownership changes, using HA Core."""

import asyncio

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from custom_components.ac_mildew_control import controller

pytestmark = pytest.mark.asyncio


async def add(hass, source, *, preview=False):
    flow = hass.config_entries.flow
    step = await flow.async_init(
        "ac_mildew_control",
        context={"source": "user"},
        data={"name": "Room", "source": source},
    )
    result = await flow.async_configure(step["flow_id"], {"preview": preview})
    await hass.async_block_till_done()
    return result["result"]


async def test_delayed_or_missing_fan_feedback(home, monkeypatch):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await add(hass, unit.entity_id)
    control = entry.runtime_data
    original = unit.async_set_hvac_mode
    requests = []

    async def slow(mode):
        requests.append(mode)

    monkeypatch.setattr(unit, "async_set_hvac_mode", slow)
    await asyncio.gather(control.async_mode("off"), control.async_mode("off"))
    assert requests == ["fan_only"]
    await control.async_button("stop_mildew")
    assert unit.calls == []
    now += 31
    await control.async_reconcile()
    assert control.busy and requests == ["fan_only", "fan_only"]
    now += 31
    await control.async_reconcile()
    # No fan after two attempts, so ask the unit to turn off instead.
    assert requests == ["fan_only", "fan_only", "off"]
    assert control.attributes["last_error"] == "drying_skipped"
    now += 31
    await control.async_reconcile()
    now += 31
    await control.async_reconcile()
    assert not control.busy
    assert requests[3:] == ["off"]
    assert control.attributes["last_error"] == "off_unconfirmed"
    await control.async_mode("off")
    assert requests[4:] == ["fan_only"]
    await original("fan_only")
    await hass.async_block_till_done()
    assert control.drying
    await control.async_button("cancel_mildew")
    assert hass.states.is_state(unit.entity_id, "fan_only")
    assert not control.busy
    await hass.config_entries.async_remove(entry.entry_id)


async def test_failed_fan_service_rolls_back_disk_and_cannot_leave_an_old_stop(
    home, monkeypatch
):
    hass, unit = home
    entry = await add(hass, unit.entity_id)
    original = unit.async_set_hvac_mode

    async def failed(mode):
        raise HomeAssistantError("No fan response")

    monkeypatch.setattr(unit, "async_set_hvac_mode", failed)
    with pytest.raises(HomeAssistantError):
        await entry.runtime_data.async_mode("off")
    assert not entry.runtime_data.busy
    assert (await controller.storage(hass, entry).async_load())["cycle"] is None
    await original("fan_only")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert not entry.runtime_data.drying
    await entry.runtime_data.async_button("stop_mildew")
    assert hass.states.is_state(unit.entity_id, "fan_only")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_new_legacy_owner_blocks_all_live_commands(home):
    hass, unit = home
    entry = await add(hass, unit.entity_id)
    control = entry.runtime_data
    hass.states.async_set(
        "climate.existing_ac", "off", {"source_climate": unit.entity_id}
    )
    for command in (
        control.async_mode("off"),
        control.async_turn_on(),
        control.async_command("set_temperature", {"temperature": 23}),
    ):
        with pytest.raises(ServiceValidationError):
            await command
    assert unit.calls == []
    assert not control.busy
    await hass.config_entries.async_remove(entry.entry_id)


async def test_rapid_manual_cooling_then_fan_releases_drying_ownership(home):
    hass, unit = home
    entry = await add(hass, unit.entity_id)
    control = entry.runtime_data
    await control.async_mode("off")
    await hass.async_block_till_done()
    assert control.drying
    await unit.async_set_hvac_mode("cool")
    await unit.async_set_hvac_mode("fan_only")
    await hass.async_block_till_done()
    assert not control.busy
    await control.async_button("stop_mildew")
    assert hass.states.is_state(unit.entity_id, "fan_only")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_source_outage_and_offline_cancellation(home, monkeypatch):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await add(hass, unit.entity_id)
    control = entry.runtime_data
    await control.async_mode("off")
    await hass.async_block_till_done()
    unit._attr_available = False
    unit.async_write_ha_state()
    await hass.async_block_till_done()
    assert control.state is None
    now += 7201
    await control.async_reconcile()
    assert control.busy and ("mode", "off") not in unit.calls
    await control.async_button("cancel_mildew")
    unit._attr_available = True
    unit.async_write_ha_state()
    await hass.async_block_till_done()
    assert not control.busy and ("mode", "off") not in unit.calls
    await hass.config_entries.async_remove(entry.entry_id)


async def test_two_rooms_preview_isolation_and_cleanup(home):
    hass, unit = home
    second = "climate.other_unit"
    hass.states.async_set(
        second, "dry", dict(hass.states.get(unit.entity_id).attributes)
    )
    a = await add(hass, unit.entity_id, preview=True)
    b = await add(hass, second, preview=True)
    await a.runtime_data.async_setting("mildew_minutes", 17)
    await a.runtime_data.async_mode("off")
    await b.runtime_data.async_setting("mildew", False)
    await b.runtime_data.async_mode("off")
    assert a.runtime_data.drying and a.runtime_data.remaining("mildew") == 17
    assert not b.runtime_data.busy
    assert b.runtime_data.settings["mildew_minutes"] == 120
    assert hass.states.is_state(second, "dry")
    await hass.config_entries.async_remove(a.entry_id)
    assert await controller.storage(hass, a).async_load() is None
    assert not er.async_entries_for_config_entry(er.async_get(hass), a.entry_id)
    assert b.runtime_data.state.state == "off"
    assert not unit.calls
    await hass.config_entries.async_remove(b.entry_id)


async def test_options_reload_does_not_replay_simulated_commands(home):
    """Switching to live control starts from real state without replaying a preview."""
    hass, unit = home
    entry = await add(hass, unit.entity_id, preview=True)
    preview = entry.runtime_data
    await preview.async_command("set_temperature", {"temperature": 29})
    await preview.async_mode("off")
    await preview.async_button("stop_mildew")
    assert preview.state.state == "off"
    assert not unit.calls
    options = hass.config_entries.options
    form = await options.async_init(entry.entry_id)
    await options.async_configure(form["flow_id"], {"preview": False})
    await hass.async_block_till_done()
    live = entry.runtime_data
    assert live is not preview and not live.preview
    assert live.state.state == "cool"
    assert live.state.attributes["temperature"] == 24
    assert not unit.calls and not live.busy
    await live.async_setting("mildew", False)
    await live.async_mode("off")
    await hass.async_block_till_done()
    assert unit.calls == [("mode", "off")]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_live_mid_cycle_preferences_apply_next_time(home):
    hass, unit = home
    entry = await add(hass, unit.entity_id)
    control = entry.runtime_data
    await control.async_mode("off")
    await control.async_setting("mildew_minutes", 55)
    await control.async_setting("mildew", False)
    assert control.remaining("mildew") == 120
    await control.async_button("pause_resume")
    await control.async_button("stop_mildew")
    assert not control.busy
    await control.async_turn_on()
    await hass.async_block_till_done()
    await control.async_mode("off")
    assert not control.busy
    assert unit.calls[-2:] == [("mode", "cool"), ("mode", "off")]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_no_shutdown_of_new_session_after_offline_expiry(home, monkeypatch):
    hass, unit = home
    start_time = controller.time() - 7200
    monkeypatch.setattr(controller, "time", lambda: start_time)
    entry = await add(hass, unit.entity_id)
    await entry.runtime_data.async_button("start_shutdown")
    await hass.config_entries.async_unload(entry.entry_id)
    start_time += 7200
    await unit.async_set_hvac_mode("dry")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert unit.calls == [("mode", "dry")]
    assert not entry.runtime_data.busy
    await hass.config_entries.async_remove(entry.entry_id)
