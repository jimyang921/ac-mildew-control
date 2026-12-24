"""Exercise countdown changes via the same actions and entities used by dashboards."""

import asyncio
from datetime import datetime, timedelta

import probatio
import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector, translation
from homeassistant.helpers.storage import Store
from homeassistant.util.yaml import load_yaml_dict

from custom_components.ac_mildew_control import controller
from custom_components.ac_mildew_control.const import DOMAIN

pytestmark = pytest.mark.asyncio
BASE = "ac_mildew_control_office_unit"
CLIMATE = f"climate.{BASE}"


async def create(hass, source, *, preview=True):
    flow = hass.config_entries.flow
    step = await flow.async_init(
        DOMAIN,
        context={"source": "user"},
        data={"name": "Office", "source": source},
    )
    result = await flow.async_configure(step["flow_id"], {"preview": preview})
    await hass.async_block_till_done()
    return result["result"]


async def call(hass, entity, service, **data):
    domain = DOMAIN if service == "adjust_timer" else entity.split(".", 1)[0]
    await hass.services.async_call(
        domain, service, data, target={"entity_id": entity}, blocking=True
    )
    await hass.async_block_till_done()


def deadline(hass, kind="shutdown"):
    value = hass.states.get(CLIMATE).attributes[f"{kind}_finishes_at"]
    return datetime.fromisoformat(value) if value else None


def remaining(hass, kind="shutdown"):
    return int(float(hass.states.get(f"sensor.{BASE}_{kind}_remaining").state))


async def test_adjust_running_shutdown_preserves_fraction_and_next_duration(
    home, monkeypatch
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    initial = deadline(hass)
    now += 75.25
    await call(hass, CLIMATE, "adjust_timer", minutes=30)
    assert deadline(hass) == initial + timedelta(minutes=30)
    assert remaining(hass) == 89
    assert float(hass.states.get(f"number.{BASE}_shutdown_minutes").state) == 60
    assert not unit.calls
    await hass.config_entries.async_remove(entry.entry_id)


async def test_paused_mildew_keeps_seconds_across_reload_until_resume(
    home, monkeypatch
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    initial = deadline(hass, "mildew")
    assert unit.calls == [("mode", "fan_only")]
    now += 75.25
    await call(hass, f"button.{BASE}_pause_resume", "press")
    await call(hass, CLIMATE, "adjust_timer", minutes=-30)
    now += 6000
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert remaining(hass, "mildew") == 89
    assert deadline(hass, "mildew") is None
    assert hass.states.get(CLIMATE).attributes["mildew_state"] == "paused"
    await call(hass, f"button.{BASE}_pause_resume", "press")
    assert deadline(hass, "mildew") == initial + timedelta(seconds=4200)
    assert unit.calls == [("mode", "fan_only")]
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize("paused", [False, True])
async def test_reject_out_of_range_without_ending_or_restarting(
    home, monkeypatch, paused
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    if paused:
        await call(hass, f"button.{BASE}_pause_resume", "press")
    original = deadline(hass)
    for change in (-60, -61, 1381):
        with pytest.raises(ServiceValidationError) as error:
            await call(hass, CLIMATE, "adjust_timer", minutes=change)
        assert error.value.translation_key == "adjust_out_of_range"
        assert deadline(hass) == original and remaining(hass) == 60
    await call(hass, CLIMATE, "adjust_timer", minutes=1380)
    assert remaining(hass) == 1440
    assert (deadline(hass) is None) == paused
    assert not unit.calls
    await hass.config_entries.async_remove(entry.entry_id)


async def test_idle_expired_and_wrong_phase_are_not_adjustable(home, monkeypatch):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, CLIMATE, "adjust_timer", minutes=10)
    assert err.value.translation_key == "no_countdown"
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    await call(hass, CLIMATE, "adjust_timer", timer="shutdown", minutes=10)
    original = deadline(hass)
    assert remaining(hass) == 70
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, CLIMATE, "adjust_timer", timer="mildew", minutes=10)
    assert err.value.translation_key == "wrong_countdown"
    now += 4200
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, CLIMATE, "adjust_timer", minutes=15)
    assert err.value.translation_key == "no_countdown"
    assert deadline(hass) == original
    assert not unit.calls
    await hass.config_entries.async_remove(entry.entry_id)


async def test_service_only_accepts_signed_nonzero_whole_minutes(home):
    hass, unit = home
    entry = await create(hass, unit.entity_id)
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    original = deadline(hass)
    for data in (
        {"minutes": 0},
        {"minutes": True},
        {"minutes": 1.9},
        {"minutes": -1440},
        {"minutes": "abc"},
        {"minutes": 1, "timer": "cool"},
        {},
    ):
        with pytest.raises(probatio.Invalid):
            await call(hass, CLIMATE, "adjust_timer", **data)
        assert deadline(hass) == original
    assert not unit.calls
    await hass.config_entries.async_remove(entry.entry_id)


async def test_adjust_action_picker_and_translations(home):
    hass, unit = home
    entry = await create(hass, unit.entity_id)
    metadata = await hass.async_add_executor_job(
        load_yaml_dict, hass.config.path("custom_components", DOMAIN, "services.yaml")
    )
    action = metadata["adjust_timer"]
    target = selector.TargetSelector.CONFIG_SCHEMA(action["target"])
    for field in action["fields"].values():
        selector.selector(field["selector"])
    assert action["fields"]["minutes"]["required"]
    assert action["fields"]["timer"]["default"] == "current"
    assert target["entity"][0]["integration"] == DOMAIN
    assert target["entity"][0]["domain"] == ["climate"]
    for lang, name in [("zh-Hant", "調整倒數時間"), ("en", "Adjust countdown")]:
        strings = await translation.async_get_translations(
            hass, lang, "services", {DOMAIN}
        )
        assert strings[f"component.{DOMAIN}.services.adjust_timer.name"] == name
        errors = await translation.async_get_translations(
            hass, lang, "exceptions", {DOMAIN}
        )
        for key in ("no_countdown", "wrong_countdown", "adjust_out_of_range"):
            assert errors[f"component.{DOMAIN}.exceptions.{key}.message"]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_step_buttons_apply_to_both_countdowns_and_survive_reload(
    home, monkeypatch
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    step = f"number.{BASE}_adjust_step_minutes"
    increase = f"button.{BASE}_increase_timer"
    decrease = f"button.{BASE}_decrease_timer"
    assert float(hass.states.get(step).state) == 60
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    original = deadline(hass)
    with pytest.raises(ServiceValidationError):
        await call(hass, decrease, "press")
    assert deadline(hass) == original
    await call(hass, increase, "press")
    assert remaining(hass) == 120
    await call(hass, decrease, "press")
    assert deadline(hass) == original
    await call(hass, step, "set_value", value=15)
    assert deadline(hass) == original
    await call(hass, decrease, "press")
    assert remaining(hass) == 45
    assert not unit.calls
    await call(hass, CLIMATE, "turn_off")
    assert remaining(hass, "mildew") == 120 and remaining(hass) == 0
    await call(hass, increase, "press")
    assert remaining(hass, "mildew") == 135
    await call(hass, f"button.{BASE}_pause_resume", "press")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get(step).state) == 15
    await call(hass, decrease, "press")
    assert remaining(hass, "mildew") == 120 and not deadline(hass, "mildew")
    assert unit.calls == [("mode", "fan_only")]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_drying_uses_hour_step_and_preserves_saved_ten_minutes(home, monkeypatch):
    """A room with a saved 10-minute step must still use it after reloading."""
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    step = f"number.{BASE}_adjust_step_minutes"
    await call(hass, CLIMATE, "turn_off")
    original = deadline(hass, "mildew")
    await call(hass, f"button.{BASE}_decrease_timer", "press")
    assert deadline(hass, "mildew") == original - timedelta(hours=1)
    await call(hass, step, "set_value", value=10)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get(step).state) == 10
    assert deadline(hass, "mildew") == original - timedelta(hours=1)
    await call(hass, f"button.{BASE}_increase_timer", "press")
    assert deadline(hass, "mildew") == original - timedelta(minutes=50)
    assert unit.calls == [("mode", "fan_only")]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_source_off_and_late_adjustment_cannot_revive_shutdown(home):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    await call(hass, CLIMATE, "adjust_timer", minutes=10)
    await unit.async_set_hvac_mode("off")
    await hass.async_block_till_done()
    assert remaining(hass) == 0
    for entity, service, data in [
        (CLIMATE, "adjust_timer", {"minutes": 5}),
        (f"button.{BASE}_increase_timer", "press", {}),
        (f"button.{BASE}_decrease_timer", "press", {}),
    ]:
        with pytest.raises(ServiceValidationError) as err:
            await call(hass, entity, service, **data)
        assert err.value.translation_key == "no_countdown"
    assert not deadline(hass) and not deadline(hass, "mildew")
    assert unit.calls == [("mode", "off")]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_concurrent_changes_follow_renamed_room_and_stay_isolated(
    home, monkeypatch
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    other = "climate.guest"
    hass.states.async_set(
        other, "cool", dict(hass.states.get(unit.entity_id).attributes)
    )
    first = await create(hass, unit.entity_id)
    second = await create(hass, other)
    renamed = "climate.renamed_office"
    er.async_get(hass).async_update_entity(CLIMATE, new_entity_id=renamed)
    await hass.async_block_till_done()
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    await call(hass, "button.ac_mildew_control_guest_start_shutdown", "press")
    await asyncio.gather(
        *(call(hass, renamed, "adjust_timer", minutes=n) for n in [30, -7, 15, 1])
    )
    assert remaining(hass) == 99
    assert (
        float(
            hass.states.get("sensor.ac_mildew_control_guest_shutdown_remaining").state
        )
        == 60
    )
    await call(hass, f"button.{BASE}_pause_resume", "press")
    await call(hass, f"button.{BASE}_decrease_timer", "press")
    assert (
        remaining(hass) == 39
        and hass.states.get(renamed).attributes["shutdown_state"] == "paused"
    )
    await call(hass, renamed, "adjust_timer", minutes=-10, timer="shutdown")
    assert await hass.config_entries.async_reload(first.entry_id)
    await hass.async_block_till_done()
    assert (
        remaining(hass) == 29
        and hass.states.get(renamed).attributes["shutdown_state"] == "paused"
    )
    assert not unit.calls
    await hass.config_entries.async_remove(first.entry_id)
    await hass.config_entries.async_remove(second.entry_id)


async def test_adjustment_moves_both_deadlines_and_drops_late_shutdown_action(
    home, monkeypatch
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    await call(hass, CLIMATE, "adjust_timer", minutes=15, timer="shutdown")
    now += 3600
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert remaining(hass) == 15 and not unit.calls
    now += 900
    await entry.runtime_data.async_reconcile()
    await hass.async_block_till_done()
    assert remaining(hass) == 0 and remaining(hass, "mildew") == 120
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, CLIMATE, "adjust_timer", minutes=15, timer="shutdown")
    assert err.value.translation_key == "wrong_countdown"
    await call(hass, CLIMATE, "adjust_timer", minutes=-30, timer="mildew")
    assert remaining(hass, "mildew") == 90
    now += 5399
    await entry.runtime_data.async_reconcile()
    assert unit.calls == [("mode", "fan_only")]
    now += 1
    await entry.runtime_data.async_reconcile()
    await hass.async_block_till_done()
    assert unit.calls == [("mode", "fan_only"), ("mode", "off")]
    assert not deadline(hass, "mildew")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_manual_mode_change_then_late_adjustment_cannot_claim_new_fan_run(home):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    assert remaining(hass, "mildew") == 120
    await unit.async_set_hvac_mode("cool")
    await unit.async_set_hvac_mode("fan_only")
    try:
        await call(hass, CLIMATE, "adjust_timer", timer="mildew", minutes=5)
    except ServiceValidationError:
        pass
    await hass.async_block_till_done()
    assert remaining(hass, "mildew") == 0
    await call(hass, f"button.{BASE}_stop_mildew", "press")
    assert hass.states.is_state(unit.entity_id, "fan_only")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_shortened_timer_expires_during_storage_write(home, monkeypatch):
    """A positive fraction of a second can run out before the save finishes."""
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    now += 3539.75
    original = Store.async_save

    async def slow_save(store, data):
        nonlocal now
        if store.key == f"{DOMAIN}.{entry.entry_id}":
            now += 0.5
        await original(store, data)

    monkeypatch.setattr(Store, "async_save", slow_save)
    await call(hass, CLIMATE, "adjust_timer", timer="shutdown", minutes=-1)
    await asyncio.sleep(0)
    await hass.async_block_till_done()
    assert hass.states.is_state(unit.entity_id, "fan_only")
    assert len(unit.calls) == 1
    await hass.config_entries.async_remove(entry.entry_id)


async def test_persistence_error_keeps_original_running_deadline(home, monkeypatch):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    original = deadline(hass)
    save = Store.async_save

    async def no_disk_space(store, data):
        if store.key == f"{DOMAIN}.{entry.entry_id}":
            raise OSError("disk full")
        await save(store, data)

    with monkeypatch.context() as patch:
        patch.setattr(Store, "async_save", no_disk_space)
        with pytest.raises(OSError, match="disk full"):
            await call(hass, CLIMATE, "adjust_timer", minutes=15)
    assert deadline(hass) == original
    await call(hass, CLIMATE, "adjust_timer", minutes=-5)
    assert deadline(hass) == original - timedelta(minutes=5)
    assert not unit.calls
    await hass.config_entries.async_remove(entry.entry_id)


async def test_beta_one_countdown_without_step_survives_upgrade(home, monkeypatch):
    """Load a Beta 1 save in the disposable HA, including its exact UTC deadline."""
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    assert await hass.config_entries.async_unload(entry.entry_id)
    old_end = round(now + 6835.125, 6)
    await controller.storage(hass, entry).async_save(
        {
            "settings": {
                "shutdown_minutes": 120,
                "mildew_minutes": 120,
                "mildew": True,
            },
            "preview": False,
            "shadow": {},
            "cycle": {"kind": "shutdown", "deadline": old_end, "frozen": None},
        }
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert deadline(hass).timestamp() == old_end
    assert remaining(hass) == 114
    assert float(hass.states.get(f"number.{BASE}_adjust_step_minutes").state) == 60
    assert float(hass.states.get(f"number.{BASE}_shutdown_minutes").state) == 120
    await call(hass, f"button.{BASE}_increase_timer", "press")
    assert deadline(hass).timestamp() == old_end + 3600
    assert not unit.calls
    await hass.config_entries.async_remove(entry.entry_id)


async def test_adjust_target_is_scoped_to_v2_climates(home):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, f"button.{BASE}_start_shutdown", "press")
    original = deadline(hass)
    await call(hass, unit.entity_id, "adjust_timer", minutes=20)
    assert deadline(hass) == original
    assert not unit.calls
    await hass.config_entries.async_remove(entry.entry_id)
