"""An appliance must not be left running after an outage, refusal or lost command."""

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from test_adjust import BASE, CLIMATE, call, create, deadline

from custom_components.ac_mildew_control import controller
from custom_components.ac_mildew_control.const import DOMAIN

pytestmark = pytest.mark.asyncio


class Clock:
    """Shift the controller relative to real State timestamps, which cannot be faked."""

    def __init__(self, monkeypatch):
        self.offset = 0
        real = controller.time
        monkeypatch.setattr(controller, "time", lambda: real() + self.offset)


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch)


def online(unit, value):
    unit._attr_available = value
    unit.async_write_ha_state()


def attrs(hass):
    return hass.states.get(CLIMATE).attributes


async def tick(hass, entry):
    await entry.runtime_data.async_reconcile()
    await hass.async_block_till_done()


async def restart(hass, entry, clock, *, seconds=0, change=None):
    """Reload with new source timestamps, before HA has finished starting."""
    assert await hass.config_entries.async_unload(entry.entry_id)
    attributes = dict(hass.states.get("climate.office_unit").attributes)
    clock.offset += seconds
    hass.set_state(CoreState.starting)
    unit = hass.data["climate"].get_entity("climate.office_unit")
    online(unit, False)
    if change:
        unit._attr_hvac_mode = change
    assert attributes
    online(unit, True)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()


# 1. Drying across an outage


@pytest.mark.parametrize("overdue", [False, True])
async def test_drying_survives_an_outage(home, clock, overdue):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    end = deadline(hass, "mildew")
    online(unit, False)
    await hass.async_block_till_done()
    if overdue:
        clock.offset = 7201
        await tick(hass, entry)
        assert ("mode", "off") not in unit.calls
    online(unit, True)
    await hass.async_block_till_done()
    if not overdue:
        assert hass.states.is_state(CLIMATE, "off")
        assert hass.states.is_state(f"binary_sensor.{BASE}_drying", "on")
        assert deadline(hass, "mildew") == end
        clock.offset = 7201
        await tick(hass, entry)
    assert hass.states.is_state(unit.entity_id, "off")
    assert unit.calls == [("mode", "fan_only"), ("mode", "off")]
    assert not attrs(hass)["control_issues"]
    # The mode used before drying is still the one to resume.
    await call(hass, CLIMATE, "turn_on")
    assert unit.calls[-1] == ("mode", "cool")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_paused_drying_stays_paused_after_an_outage(home, clock):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    await call(hass, f"button.{BASE}_pause_resume", "press")
    online(unit, False)
    await hass.async_block_till_done()
    online(unit, True)
    await hass.async_block_till_done()
    clock.offset = 7201
    await tick(hass, entry)
    assert attrs(hass)["mildew_state"] == "paused"
    assert unit.calls == [("mode", "fan_only")]
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize("found", ["cool", "off", "cool_then_fan"])
async def test_outage_does_not_claim_a_different_operation(home, clock, found):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    online(unit, False)
    await hass.async_block_till_done()
    unit._attr_hvac_mode = "off" if found == "off" else "cool"
    online(unit, True)
    if found == "cool_then_fan":
        # Both reports arrive before the queued refresh runs.
        unit._attr_hvac_mode = "fan_only"
        unit.async_write_ha_state()
    await hass.async_block_till_done()
    clock.offset = 7201
    await tick(hass, entry)
    assert unit.calls == [("mode", "fan_only")]
    assert deadline(hass, "mildew") is None
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize("seconds", [60, 7201])
async def test_drying_survives_a_home_assistant_restart(home, clock, seconds):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    end = deadline(hass, "mildew")
    await restart(hass, entry, clock, seconds=seconds)
    if seconds == 60:
        assert deadline(hass, "mildew") == end
        assert hass.states.is_state(CLIMATE, "off")
        clock.offset = 7201
        await tick(hass, entry)
    assert hass.states.is_state(unit.entity_id, "off")
    assert unit.calls == [("mode", "fan_only"), ("mode", "off")]
    assert not attrs(hass)["control_issues"]
    await hass.config_entries.async_remove(entry.entry_id)


# 2. Shutdown timer expiring during an outage


@pytest.mark.parametrize("gap", ["source", "restart"])
@pytest.mark.parametrize("mildew", [True, False])
async def test_missed_shutdown_runs_on_reconnection(home, clock, gap, mildew):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    if not mildew:
        await call(hass, f"switch.{BASE}_mildew", "turn_off")
    clock.offset = -7200
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    if gap == "restart":
        await restart(hass, entry, clock, seconds=7200)
    else:
        online(unit, False)
        await hass.async_block_till_done()
        clock.offset = 0
        await tick(hass, entry)
        assert not unit.calls
        online(unit, True)
        await hass.async_block_till_done()
    assert unit.calls == [("mode", "fan_only" if mildew else "off")]
    assert hass.states.is_state(CLIMATE, "off")
    assert attrs(hass)["shutdown_state"] == "idle"
    assert not attrs(hass)["control_issues"]
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize("gap", ["source", "restart"])
async def test_missed_shutdown_of_a_new_mode_warns(home, clock, gap):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    clock.offset = -7200
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    if gap == "restart":
        await restart(hass, entry, clock, seconds=7200, change="dry")
    else:
        online(unit, False)
        await hass.async_block_till_done()
        clock.offset = 0
        unit._attr_hvac_mode = "dry"
        online(unit, True)
        await hass.async_block_till_done()
    assert not unit.calls
    assert hass.states.is_state(CLIMATE, "dry")
    assert attrs(hass)["control_issues"] == ["shutdown_skipped"]
    assert ir.async_get(hass).async_get_issue(
        DOMAIN, f"{entry.entry_id}_shutdown_skipped"
    )
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    assert not attrs(hass)["control_issues"]
    await hass.config_entries.async_remove(entry.entry_id)


# 3. Fan mode refused


@pytest.mark.parametrize("scheduled", [True, False])
@pytest.mark.parametrize("failure", ["silent", "error"])
async def test_refused_fan_mode_falls_back_to_off(
    home, clock, monkeypatch, scheduled, failure
):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    original = unit.async_set_hvac_mode
    refused = []

    async def no_fan(mode):
        if mode != "fan_only":
            await original(mode)
            return
        refused.append(mode)
        if failure == "error":
            raise HomeAssistantError("Fan mode refused")

    monkeypatch.setattr(unit, "async_set_hvac_mode", no_fan)
    if scheduled:
        await call(hass, f"button.{BASE}_start_shutdown", "press")
        clock.offset = 3601
        await tick(hass, entry)
    else:
        await call(hass, CLIMATE, "turn_off")
    for _ in range(3):
        clock.offset += 31
        await tick(hass, entry)
    assert 1 <= len(refused) <= 2
    assert unit.calls == [("mode", "off")]
    assert hass.states.is_state(CLIMATE, "off")
    assert deadline(hass, "mildew") is None
    # Say that the coil was not dried, without presenting the unit as faulty.
    assert attrs(hass)["control_issues"] == ["drying_skipped"]
    assert hass.states.is_state(f"sensor.{BASE}_operation_status", "off")
    monkeypatch.setattr(unit, "async_set_hvac_mode", original)
    await call(hass, unit.entity_id, "set_hvac_mode", hvac_mode="cool")
    await call(hass, CLIMATE, "turn_off")
    assert hass.states.is_state(f"binary_sensor.{BASE}_drying", "on")
    assert not attrs(hass)["control_issues"]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_fallback_leaves_a_changed_setting_alone(home, clock, monkeypatch):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)

    async def ignored(mode):
        pass

    monkeypatch.setattr(unit, "async_set_hvac_mode", ignored)
    await call(hass, CLIMATE, "turn_off")
    await call(hass, unit.entity_id, "set_temperature", temperature=26)
    for _ in range(3):
        clock.offset += 31
        await tick(hass, entry)
    assert unit.calls == [("temperature", 26)]
    assert attrs(hass)["pending_command"] is None
    assert attrs(hass)["control_issues"] == ["fan_unconfirmed"]
    await hass.config_entries.async_remove(entry.entry_id)


# 4. Off pressed before a start is reported


@pytest.mark.parametrize("stage", ["idle", "drying"])
@pytest.mark.parametrize("reports", ["both", "off_lost", "start_lost"])
async def test_off_overrides_a_start_that_is_not_reported_yet(
    home, clock, monkeypatch, stage, reports
):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    if stage == "drying":
        await call(hass, CLIMATE, "turn_off")
    else:
        await call(hass, f"switch.{BASE}_mildew", "turn_off")
        await call(hass, CLIMATE, "turn_off")
    unit.calls.clear()
    original = unit.async_set_hvac_mode
    sent = []

    async def accepted(mode="on"):
        sent.append(str(mode))

    async def accepted_off():
        sent.append("off")

    monkeypatch.setattr(unit, "async_set_hvac_mode", accepted)
    monkeypatch.setattr(unit, "async_turn_on", accepted)
    monkeypatch.setattr(unit, "async_turn_off", accepted_off)
    await call(hass, CLIMATE, "turn_on")
    await call(hass, CLIMATE, "turn_off")
    assert sent == ["cool" if stage == "drying" else "on", "off"]
    if reports != "start_lost":
        await original("cool")
        await hass.async_block_till_done()
    if reports == "off_lost":
        clock.offset += 31
        await tick(hass, entry)
        assert sent[2:] == ["off"]
    await original("off")
    await hass.async_block_till_done()
    for _ in range(3):
        clock.offset += 31
        await tick(hass, entry)
    assert len(sent) == (3 if reports == "off_lost" else 2)
    assert hass.states.is_state(CLIMATE, "off")
    assert attrs(hass)["pending_command"] is None
    assert not attrs(hass)["control_issues"]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_off_after_an_unreported_start_yields_to_another_mode(
    home, clock, monkeypatch
):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, f"switch.{BASE}_mildew", "turn_off")
    await call(hass, CLIMATE, "turn_off")
    original = unit.async_set_hvac_mode
    sent = []

    async def accepted(mode="off"):
        sent.append(str(mode))

    monkeypatch.setattr(unit, "async_set_hvac_mode", accepted)
    monkeypatch.setattr(unit, "async_turn_off", accepted)
    await call(hass, CLIMATE, "set_hvac_mode", hvac_mode="cool")
    await call(hass, CLIMATE, "turn_off")
    await original("dry")
    await hass.async_block_till_done()
    for _ in range(3):
        clock.offset += 31
        await tick(hass, entry)
    assert sent == ["cool", "off"]
    assert hass.states.is_state(CLIMATE, "dry")
    assert attrs(hass)["control_issues"] == ["off_unconfirmed"]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_repeated_off_is_not_forwarded_to_a_stopped_unit(home):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, f"switch.{BASE}_mildew", "turn_off")
    await call(hass, CLIMATE, "turn_off")
    await call(hass, CLIMATE, "turn_off")
    assert unit.calls == [("mode", "off")]
    await hass.config_entries.async_remove(entry.entry_id)


# 5. Storage failure


@pytest.mark.parametrize("scheduled", [True, False])
@pytest.mark.parametrize("failure", ["error", "silent"])
async def test_storage_failure_still_turns_the_unit_off(
    home, clock, monkeypatch, scheduled, failure
):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    if scheduled:
        await call(hass, f"button.{BASE}_start_shutdown", "press")
    save = Store.async_save

    async def broken(store, data):
        if store.key != f"{DOMAIN}.{entry.entry_id}":
            await save(store, data)
        elif failure == "error":
            raise OSError("disk full")

    monkeypatch.setattr(Store, "async_save", broken)
    if scheduled:
        clock.offset = 3601
        with pytest.raises((OSError, HomeAssistantError)):
            await entry.runtime_data.async_reconcile()
        await hass.async_block_till_done()
    else:
        await call(hass, CLIMATE, "turn_off")
    assert unit.calls == [("mode", "off")]
    assert hass.states.is_state(CLIMATE, "off")
    assert deadline(hass, "mildew") is None and deadline(hass) is None
    assert "storage_unverified" in attrs(hass)["control_issues"]
    monkeypatch.setattr(Store, "async_save", save)
    await hass.config_entries.async_remove(entry.entry_id)
