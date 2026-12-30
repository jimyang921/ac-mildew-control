"""Run config flows, entity services and lifecycle in a disposable HA Core instance.

The only appliance here is an in-memory ClimateEntity. Never use an existing HA
configuration, read API tokens, start a frontend, or connect to a real device.
"""

from types import MappingProxyType

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

DOMAIN = "ac_mildew_control"
SOURCE = "climate.office_unit"
CLIMATE = "climate.ac_mildew_control_office"
DRYING = "binary_sensor.ac_mildew_control_office_drying"
ENABLED = "switch.ac_mildew_control_office_mildew"
DURATION = "number.ac_mildew_control_office_mildew_minutes"
OPTIONS = {
    "preview": True,
    "drying_modes": ["cool", "dry", "auto"],
    "fan": "Quiet",
    "swing": "off",
}
pytestmark = pytest.mark.asyncio


async def install(hass, *, preview=True):
    entry = config_entries.ConfigEntry(
        domain=DOMAIN,
        title="Office",
        version=1,
        minor_version=1,
        source=config_entries.SOURCE_USER,
        data={"key": "office", "source": SOURCE, "name": "Office"},
        options={**OPTIONS, "preview": preview},
        unique_id=er.async_get(hass).async_get(SOURCE).id,
        discovery_keys=MappingProxyType({}),
        subentries_data=(),
    )
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    return entry


async def call(hass, entity, service, **data):
    await hass.services.async_call(
        entity.split(".", 1)[0],
        service,
        data,
        target={"entity_id": entity},
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_preview_lifecycle(home):
    """Exercise all six platforms without sending a command to the appliance."""
    hass, unit = home
    legacy = "climate.office_ac"
    hass.states.async_set(legacy, "cool", {"source_climate": SOURCE})
    original = hass.states.get(legacy)
    entry = await install(hass)
    registry = er.async_get(hass)

    def identities():
        return {
            row.entity_id: row.id
            for row in er.async_entries_for_config_entry(registry, entry.entry_id)
        }

    ids = identities()
    assert (
        registry.async_get_entity_id("climate", DOMAIN, f"{entry.entry_id}_climate")
        == CLIMATE
    )
    device_ids = {registry.async_get(entity).device_id for entity in ids}
    assert len(device_ids) == 1 and None not in device_ids
    assert {
        CLIMATE,
        DRYING,
        ENABLED,
        DURATION,
        "sensor.ac_mildew_control_office_operation_status",
        "number.ac_mildew_control_office_shutdown_minutes",
        "sensor.ac_mildew_control_office_mildew_remaining",
        "sensor.ac_mildew_control_office_shutdown_remaining",
        "sensor.ac_mildew_control_office_mildew_timer",
        "sensor.ac_mildew_control_office_shutdown_timer",
        "button.ac_mildew_control_office_start_shutdown",
        "button.ac_mildew_control_office_cancel_shutdown",
        "button.ac_mildew_control_office_stop_mildew",
        "button.ac_mildew_control_office_cancel_mildew",
        "button.ac_mildew_control_office_pause_resume",
        "button.ac_mildew_control_office_increase_timer",
        "button.ac_mildew_control_office_decrease_timer",
        "number.ac_mildew_control_office_adjust_step_minutes",
        "number.ac_mildew_control_office_mildew_threshold_minutes",
    } == ids.keys()
    assert hass.states.is_state(CLIMATE, "cool")
    assert hass.states.is_state(ENABLED, "on")
    assert float(hass.states.get(DURATION).state) == 120
    await call(hass, CLIMATE, "set_temperature", temperature=26)
    assert hass.states.get(CLIMATE).attributes["temperature"] == 26
    await call(hass, DURATION, "set_value", value=30)
    await call(hass, "button.ac_mildew_control_office_start_shutdown", "press")
    assert entry.runtime_data.busy
    assert (
        float(
            hass.states.get("sensor.ac_mildew_control_office_shutdown_remaining").state
        )
        == 60
    )
    await call(hass, "button.ac_mildew_control_office_pause_resume", "press")
    await call(hass, "button.ac_mildew_control_office_pause_resume", "press")
    await call(hass, "button.ac_mildew_control_office_cancel_shutdown", "press")
    assert not entry.runtime_data.busy
    await call(hass, CLIMATE, "turn_off")
    assert hass.states.is_state(CLIMATE, "off")
    assert hass.states.is_state(DRYING, "on")
    assert (
        float(hass.states.get("sensor.ac_mildew_control_office_mildew_remaining").state)
        == 30
    )
    await call(hass, CLIMATE, "turn_off")
    assert hass.states.is_state(DRYING, "on")
    await call(hass, "button.ac_mildew_control_office_stop_mildew", "press")
    assert hass.states.is_state(DRYING, "off")
    await call(hass, ENABLED, "turn_off")
    await call(hass, CLIMATE, "set_hvac_mode", hvac_mode="cool")
    await call(hass, CLIMATE, "turn_off")
    assert hass.states.is_state(DRYING, "off")
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is config_entries.ConfigEntryState.NOT_LOADED
    assert hass.states.is_state(CLIMATE, "unavailable")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert identities() == ids
    assert hass.states.is_state(ENABLED, "off")
    assert float(hass.states.get(DURATION).state) == 30
    assert await hass.config_entries.async_remove(entry.entry_id) == {
        "require_restart": False
    }
    await hass.async_block_till_done()
    assert not identities()
    assert all(hass.states.get(entity) is None for entity in ids)
    assert hass.states.get(legacy) is original
    assert hass.states.is_state(SOURCE, "cool")
    assert unit.calls == []


async def test_flow_ownership_and_duplicate(home):
    """Select the raw source and ensure a V1 owner prevents real control."""
    hass, unit = home
    hass.states.async_set("climate.office_ac", "cool", {"source_climate": SOURCE})
    flow = hass.config_entries.flow
    user = {"name": "Office", "source": SOURCE}
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    assert result["step_id"] == "user"
    result = await flow.async_configure(result["flow_id"], user)
    assert result["step_id"] == "settings_mode"
    active = {"preview": False, "dry_auto": True, "fan": "Quiet", "swing": "off"}
    result = await flow.async_configure(result["flow_id"], active)
    assert result["errors"]["preview"] == "legacy_owner"
    result = await flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.options["preview"] is True
    assert entry.data["source_registry_id"] == er.async_get(hass).async_get(SOURCE).id
    result = await flow.async_init(DOMAIN, context={"source": "user"}, data=user)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    options = hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(result["flow_id"], active)
    assert result["errors"]["preview"] == "legacy_owner"
    options.async_abort(result["flow_id"])
    await hass.config_entries.async_remove(entry.entry_id)
    assert unit.calls == []


async def test_active_dispatch_and_delayed_stop(home):
    """Real HA services target only the in-memory unit, including stop guards."""
    hass, unit = home
    entry = await install(hass, preview=False)
    await call(hass, CLIMATE, "turn_off")
    assert hass.states.is_state(SOURCE, "fan_only")
    assert hass.states.is_state(CLIMATE, "off")
    assert hass.states.is_state(DRYING, "on")
    assert ("fan", "Quiet") in unit.calls
    assert ("swing", "off") in unit.calls
    before = list(unit.calls)
    await call(hass, CLIMATE, "turn_off")
    assert unit.calls == before
    await call(hass, SOURCE, "set_hvac_mode", hvac_mode="cool")
    assert hass.states.is_state(DRYING, "off")
    await call(hass, "button.ac_mildew_control_office_stop_mildew", "press")
    assert hass.states.is_state(SOURCE, "cool")
    await call(hass, CLIMATE, "turn_off")
    await call(hass, "button.ac_mildew_control_office_stop_mildew", "press")
    assert hass.states.is_state(SOURCE, "off")
    assert not entry.runtime_data.busy
    await hass.config_entries.async_remove(entry.entry_id)


async def test_deadlines_across_reload_and_pause(home, monkeypatch):
    """Use absolute wall time to simulate both deadlines expiring while unloaded."""
    from custom_components.ac_mildew_control import controller

    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await install(hass, preview=False)
    await call(
        hass, "number.ac_mildew_control_office_shutdown_minutes", "set_value", value=5
    )
    await call(hass, DURATION, "set_value", value=30)
    await call(hass, "button.ac_mildew_control_office_start_shutdown", "press")

    async def restart_after(seconds):
        nonlocal now
        old = entry.runtime_data
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert not old._listeners and old._cancel_tick is None
        now += seconds
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.runtime_data is not old

    await restart_after(301)
    assert hass.states.is_state(SOURCE, "fan_only")
    assert hass.states.is_state(DRYING, "on")
    assert (
        float(
            hass.states.get("sensor.ac_mildew_control_office_shutdown_remaining").state
        )
        == 0
    )

    now += 60
    await call(hass, "button.ac_mildew_control_office_pause_resume", "press")
    await restart_after(7200)
    assert hass.states.is_state(SOURCE, "fan_only")
    assert hass.states.get(CLIMATE).attributes["mildew_state"] == "paused"
    assert (
        float(hass.states.get("sensor.ac_mildew_control_office_mildew_remaining").state)
        == 29
    )

    await call(hass, "button.ac_mildew_control_office_pause_resume", "press")
    await restart_after(29 * 60 + 1)
    assert hass.states.is_state(SOURCE, "off")
    assert hass.states.is_state(DRYING, "off")
    assert not entry.runtime_data.busy
    assert unit.calls.count(("mode", "off")) == 1
    await restart_after(3600)
    assert unit.calls.count(("mode", "off")) == 1
    await hass.config_entries.async_remove(entry.entry_id)


async def test_yaml_setup_is_explained_and_creates_nothing(home):
    """Rooms come from the UI, so YAML only leaves a repair notice."""
    from homeassistant.helpers import issue_registry as ir
    from homeassistant.setup import async_setup_component

    hass, unit = home
    await async_setup_component(hass, DOMAIN, {DOMAIN: {"source": SOURCE}})
    await hass.async_block_till_done()
    assert not hass.config_entries.async_entries(DOMAIN)
    assert ir.async_get(hass).async_get_issue(
        "homeassistant", f"config_entry_only_{DOMAIN}"
    )
    assert not unit.calls
