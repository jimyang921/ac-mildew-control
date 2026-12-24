"""Recovery and command safety through HA services, state and repair issues."""

import pytest
from homeassistant.helpers import issue_registry as ir
from test_adjust import BASE, CLIMATE, call, create, deadline

from custom_components.ac_mildew_control import controller
from custom_components.ac_mildew_control.const import DOMAIN

pytestmark = pytest.mark.asyncio


async def test_recovery_leaves_a_different_fan_session_running(home, monkeypatch):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    original = deadline(hass, "mildew")
    assert await hass.config_entries.async_unload(entry.entry_id)
    await call(hass, unit.entity_id, "turn_off")
    now = original.timestamp() + 1
    await call(hass, unit.entity_id, "set_hvac_mode", hvac_mode="fan_only")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await call(hass, f"button.{BASE}_stop_mildew", "press")
    assert hass.states.is_state(unit.entity_id, "fan_only")
    assert hass.states.is_state(CLIMATE, "fan_only")
    assert deadline(hass, "mildew") is None
    assert hass.states.get(CLIMATE).attributes["last_error"] == "session_changed"
    assert ir.async_get(hass).async_get_issue(
        DOMAIN, f"{entry.entry_id}_session_changed"
    )
    await hass.config_entries.async_remove(entry.entry_id)
    assert (
        ir.async_get(hass).async_get_issue(DOMAIN, f"{entry.entry_id}_session_changed")
        is None
    )


@pytest.mark.parametrize("operation", ["start", "extend", "cancel", "setting"])
async def test_silent_write_loss_keeps_the_last_verified_state(
    home, monkeypatch, operation
):
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers.storage import Store

    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    if operation != "start":
        await call(hass, f"button.{BASE}_start_shutdown", "press")
    original = deadline(hass)
    save = Store.async_save

    async def unavailable_disk(store, data):
        if store.key != f"{DOMAIN}.{entry.entry_id}":
            await save(store, data)

    with monkeypatch.context() as patch:
        patch.setattr(Store, "async_save", unavailable_disk)
        with pytest.raises(HomeAssistantError):
            if operation == "start":
                await call(hass, CLIMATE, "turn_off")
            elif operation == "extend":
                await call(hass, CLIMATE, "adjust_timer", minutes=60)
            elif operation == "cancel":
                await call(hass, f"button.{BASE}_cancel_shutdown", "press")
            else:
                await call(hass, f"number.{BASE}_mildew_minutes", "set_value", value=13)
    assert not unit.calls
    assert deadline(hass) == original
    assert hass.states.get(CLIMATE).attributes["last_error"] == "storage_unverified"
    assert float(hass.states.get(f"number.{BASE}_mildew_minutes").state) == 120
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert deadline(hass) == original
    assert not unit.calls
    await hass.config_entries.async_remove(entry.entry_id)


async def test_stop_waits_for_off_confirmation_and_retries_only_once(home, monkeypatch):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    end = deadline(hass, "mildew").timestamp() + 0.01
    attempts = []

    async def no_reply():
        attempts.append(now)

    monkeypatch.setattr(unit, "async_turn_off", no_reply)
    for delay in [0, 10, 29, 30, 40, 59, 60, 600]:
        now = end + delay
        await entry.runtime_data.async_reconcile()
        await hass.async_block_till_done()
        attrs = hass.states.get(CLIMATE).attributes
        if delay < 60:
            assert attrs["pending_command"] == "off"
            assert attrs["command_attempts"] == (1 if delay < 30 else 2)
            assert hass.states.is_state(
                f"sensor.{BASE}_operation_status",
                "confirming" if delay < 30 else "retrying",
            )
            assert attrs["mildew_finishes_at"] is not None
    assert attempts == [end, end + 30]
    assert hass.states.is_state(f"sensor.{BASE}_operation_status", "error")
    assert attrs["last_error"] == "off_unconfirmed"
    assert attrs["pending_command"] is None
    assert hass.states.is_state(CLIMATE, "fan_only")
    assert hass.states.is_state(unit.entity_id, "fan_only")
    assert ir.async_get(hass).async_get_issue(
        DOMAIN, f"{entry.entry_id}_off_unconfirmed"
    )
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize(
    "takeover",
    ["new_mode", "cycle", "v2", "delayed_off", "reload", "late", "temperature"],
)
async def test_retry_cannot_override_a_new_operation(home, monkeypatch, takeover):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    attempts = []
    original = unit.async_turn_off

    async def ignored():
        attempts.append(now)

    monkeypatch.setattr(unit, "async_turn_off", ignored)
    await call(hass, f"button.{BASE}_stop_mildew", "press")
    assert hass.states.get(CLIMATE).attributes["pending_command"] == "off"
    if takeover == "cycle":
        await unit.async_set_hvac_mode("cool")
        await unit.async_set_hvac_mode("fan_only")
    elif takeover == "v2":
        await call(hass, CLIMATE, "set_hvac_mode", hvac_mode="cool")
    elif takeover == "new_mode":
        await call(hass, unit.entity_id, "set_hvac_mode", hvac_mode="cool")
    elif takeover == "delayed_off":
        await original()
    elif takeover == "reload":
        assert await hass.config_entries.async_reload(entry.entry_id)
    elif takeover == "late":
        now += 600
    elif takeover == "temperature":
        await call(hass, unit.entity_id, "set_temperature", temperature=25)
    await hass.async_block_till_done()
    now += 31
    await entry.runtime_data.async_reconcile()
    await hass.async_block_till_done()
    assert len(attempts) == 1
    assert hass.states.get(CLIMATE).attributes["pending_command"] is None
    assert not deadline(hass, "mildew")
    if takeover == "delayed_off":
        assert hass.states.is_state(CLIMATE, "off")
        assert not hass.states.get(CLIMATE).attributes["last_error"]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_retry_drying_after_silent_rejection_keeps_the_first_deadline(
    home, monkeypatch
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    original = unit.async_set_hvac_mode
    requests = []

    async def intermittent(mode):
        requests.append(mode)
        if len(requests) > 1:
            await original(mode)

    monkeypatch.setattr(unit, "async_set_hvac_mode", intermittent)
    await call(hass, CLIMATE, "turn_off")
    end = deadline(hass, "mildew")
    assert hass.states.is_state(unit.entity_id, "cool")
    now += 31
    await entry.runtime_data.async_reconcile()
    await hass.async_block_till_done()
    assert hass.states.is_state(unit.entity_id, "fan_only")
    assert len(requests) == 2
    assert deadline(hass, "mildew") == end
    assert hass.states.get(CLIMATE).attributes["pending_command"] is None
    assert hass.states.get(CLIMATE).attributes["last_error"] is None
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize(
    "feedback",
    ["accepted", "delayed", "denied", "separate_denied", "changed", "temperature_only"],
)
async def test_resuming_cooling_requires_feedback_before_applying_temperature(
    home, monkeypatch, feedback
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    end = deadline(hass, "mildew")
    original = unit.async_set_hvac_mode
    requests = []

    async def ignored(mode):
        requests.append(mode)

    if feedback not in ("accepted", "temperature_only"):
        monkeypatch.setattr(unit, "async_set_hvac_mode", ignored)
    if feedback == "temperature_only":
        await call(hass, CLIMATE, "set_temperature", temperature=25)
    elif feedback == "separate_denied":
        await call(hass, CLIMATE, "set_hvac_mode", hvac_mode="cool")
    else:
        await call(hass, CLIMATE, "set_temperature", temperature=25, hvac_mode="cool")
    if feedback not in ("accepted", "temperature_only"):
        assert deadline(hass, "mildew") == end
        assert ("temperature", 25) not in unit.calls
    if feedback == "delayed":
        await original("cool")
    if feedback == "changed":
        await original("dry")
    await hass.async_block_till_done()
    for _ in range(2):
        now += 31
        await entry.runtime_data.async_reconcile()
        await hass.async_block_till_done()
    if feedback in ("accepted", "delayed"):
        assert hass.states.is_state(unit.entity_id, "cool")
        assert unit.calls[-2:] == [("mode", "cool"), ("temperature", 25)]
        assert deadline(hass, "mildew") is None
    elif feedback == "changed":
        assert hass.states.is_state(unit.entity_id, "dry")
        assert len(requests) == 1 and ("temperature", 25) not in unit.calls
        assert deadline(hass, "mildew") is None
    elif feedback == "temperature_only":
        assert deadline(hass, "mildew") == end
        assert ("temperature", 25) in unit.calls
    else:
        assert deadline(hass, "mildew") == end
        assert requests == ["cool", "cool"]
        assert ("temperature", 25) not in unit.calls
        assert hass.states.get(CLIMATE).attributes["last_error"] == "mode_unconfirmed"
        monkeypatch.setattr(unit, "async_set_hvac_mode", original)
        now = end.timestamp() + 1
        await entry.runtime_data.async_reconcile()
        await hass.async_block_till_done()
        assert hass.states.is_state(unit.entity_id, "off")
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize("initial", ["Auto", "Quiet"])
async def test_optional_speed_mismatch_never_cancels_drying_or_retries(
    home, monkeypatch, initial
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    await call(hass, unit.entity_id, "set_fan_mode", fan_mode=initial)
    entry = await create(hass, unit.entity_id, preview=False)
    opts = hass.config_entries.options
    form = await opts.async_init(entry.entry_id)
    await opts.async_configure(
        form["flow_id"], {"preview": False, "drying_modes": ["cool"], "fan": "Auto"}
    )
    await hass.async_block_till_done()
    unit.calls.clear()
    await call(hass, CLIMATE, "turn_off")
    end = deadline(hass, "mildew")
    # The next device poll reports a different speed even though the mode is right.
    now += 31
    await unit.async_set_fan_mode("Quiet")
    await hass.async_block_till_done()
    now += 6
    await entry.runtime_data.async_reconcile()
    await hass.async_block_till_done()
    assert (
        hass.states.get(CLIMATE).attributes["last_error"] == "fan_setting_unconfirmed"
    )
    assert deadline(hass, "mildew") == end
    assert unit.calls.count(("fan", "Auto")) == int(initial != "Auto")
    now = end.timestamp() + 1
    await entry.runtime_data.async_reconcile()
    await hass.async_block_till_done()
    assert hass.states.is_state(unit.entity_id, "off")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_explicit_stop_supersedes_an_unconfirmed_resume(home, monkeypatch):
    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    original = unit.async_set_hvac_mode

    async def ignored_cooling(mode):
        if mode != "cool":
            await original(mode)

    monkeypatch.setattr(unit, "async_set_hvac_mode", ignored_cooling)
    await call(hass, CLIMATE, "set_temperature", hvac_mode="cool", temperature=25)
    await call(hass, f"button.{BASE}_stop_mildew", "press")
    assert hass.states.is_state(unit.entity_id, "off")
    assert hass.states.get(CLIMATE).attributes["pending_command"] is None
    assert ("temperature", 25) not in unit.calls
    await hass.config_entries.async_remove(entry.entry_id)


async def test_expired_mildew_is_checked_when_an_unconfirmed_resume_ends(
    home, monkeypatch
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    end = deadline(hass, "mildew").timestamp()
    original = unit.async_set_hvac_mode

    async def no_cooling(mode):
        if mode != "cool":
            await original(mode)

    monkeypatch.setattr(unit, "async_set_hvac_mode", no_cooling)
    now = end - 40
    await call(hass, CLIMATE, "set_temperature", hvac_mode="cool", temperature=25)
    for delay in [31, 31]:
        now += delay
        await entry.runtime_data.async_reconcile()
        await hass.async_block_till_done()
    assert hass.states.is_state(unit.entity_id, "off")
    assert ("temperature", 25) not in unit.calls
    await hass.config_entries.async_remove(entry.entry_id)


async def test_unconfirmed_shutdown_warning_survives_reload_without_command_replay(
    home, monkeypatch
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, f"switch.{BASE}_mildew", "turn_off")
    attempts = []
    original = unit.async_turn_off

    async def ignored():
        attempts.append(now)

    monkeypatch.setattr(unit, "async_turn_off", ignored)
    await call(hass, CLIMATE, "turn_off")
    for _ in range(2):
        now += 31
        await entry.runtime_data.async_reconcile()
    assert len(attempts) == 2
    for _ in range(2):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(CLIMATE).attributes["last_error"] == "off_unconfirmed"
        assert len(attempts) == 2
    await original()
    await hass.async_block_till_done()
    assert not hass.states.get(CLIMATE).attributes["last_error"]
    assert (
        ir.async_get(hass).async_get_issue(DOMAIN, f"{entry.entry_id}_off_unconfirmed")
        is None
    )
    await hass.config_entries.async_remove(entry.entry_id)


async def test_reported_fan_wins_over_an_error_returned_after_mode_changed(
    home, monkeypatch
):
    from homeassistant.exceptions import HomeAssistantError

    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    original = unit.async_set_hvac_mode

    async def applied(mode):
        await original(mode)
        raise HomeAssistantError("The acknowledgement was lost")

    monkeypatch.setattr(unit, "async_set_hvac_mode", applied)
    await call(hass, CLIMATE, "turn_off")
    assert hass.states.is_state(unit.entity_id, "fan_only")
    assert deadline(hass, "mildew") is not None
    assert not hass.states.get(CLIMATE).attributes["last_error"]
    monkeypatch.setattr(unit, "async_set_hvac_mode", original)
    await call(hass, f"button.{BASE}_stop_mildew", "press")
    assert hass.states.is_state(unit.entity_id, "off")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_scheduled_shutdown_recovers_once_from_a_temporary_service_error(
    home, monkeypatch
):
    from homeassistant.exceptions import HomeAssistantError

    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    await call(hass, CLIMATE, "turn_off")
    original = unit.async_turn_off
    attempts = []

    async def temporary_failure():
        attempts.append(now)
        if len(attempts) == 1:
            raise HomeAssistantError("Device did not respond")
        await original()

    monkeypatch.setattr(unit, "async_turn_off", temporary_failure)
    now += 7201
    await entry.runtime_data.async_reconcile()
    assert hass.states.get(CLIMATE).attributes["pending_command"] == "off"
    now += 31
    await entry.runtime_data.async_reconcile()
    await hass.async_block_till_done()
    assert hass.states.is_state(unit.entity_id, "off")
    assert len(attempts) == 2
    assert hass.states.get(CLIMATE).attributes["last_error"] is None
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize(
    "interrupt", ["source_lost", "new_owner", "return_to_original", "cancel", "reload"]
)
async def test_pending_fan_does_not_retry_after_control_is_lost(
    home, monkeypatch, interrupt
):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    original = unit.async_set_hvac_mode
    attempts = []

    async def dropped(mode):
        attempts.append(mode)

    monkeypatch.setattr(unit, "async_set_hvac_mode", dropped)
    await call(hass, CLIMATE, "turn_off")
    assert hass.states.get(CLIMATE).attributes["pending_command"] == "fan_only"
    if interrupt == "return_to_original":
        await original("dry")
        await original("cool")
    elif interrupt == "source_lost":
        unit._attr_available = False
        unit.async_write_ha_state()
        unit._attr_available = True
        unit.async_write_ha_state()
    elif interrupt == "new_owner":
        hass.states.async_set(
            "climate.legacy_room", "cool", {"source_climate": unit.entity_id}
        )
    elif interrupt == "cancel":
        await call(hass, f"button.{BASE}_cancel_mildew", "press")
    else:
        assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    for _ in range(3):
        now += 31
        await entry.runtime_data.async_reconcile()
    assert attempts == ["fan_only"]
    assert hass.states.is_state(unit.entity_id, "cool")
    assert deadline(hass, "mildew") is None
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize("language", ["en", "zh-Hant"])
async def test_repair_translations(home, language):
    from homeassistant.helpers import translation

    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    messages = await translation.async_get_translations(
        hass, language, "issues", {DOMAIN}
    )
    for key in (
        "off_unconfirmed",
        "fan_unconfirmed",
        "mode_unconfirmed",
        "session_changed",
        "storage_unverified",
        "fan_setting_unconfirmed",
        "swing_setting_unconfirmed",
    ):
        prefix = f"component.{DOMAIN}.issues.{key}"
        assert unit.entity_id in messages[f"{prefix}.title"].format(
            source=unit.entity_id
        )
        assert messages[f"{prefix}.description"]
    await hass.config_entries.async_remove(entry.entry_id)


async def test_manual_control_during_the_preflight_write_is_respected(
    home, monkeypatch
):
    from homeassistant.helpers.storage import Store

    hass, unit = home
    entry = await create(hass, unit.entity_id, preview=False)
    save = Store.async_save
    changed = False

    async def write(store, data):
        nonlocal changed
        if store.key == f"{DOMAIN}.{entry.entry_id}" and not changed:
            changed = True
            await unit.async_set_hvac_mode("dry")
            await unit.async_set_hvac_mode("cool")
        await save(store, data)

    monkeypatch.setattr(Store, "async_save", write)
    await call(hass, CLIMATE, "turn_off")
    assert changed
    assert unit.calls == [("mode", "dry"), ("mode", "cool")]
    assert not deadline(hass, "mildew")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_airflow_check_does_not_override_manual_v2_fan_choice(home, monkeypatch):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    entry = await create(hass, unit.entity_id, preview=False)
    opts = hass.config_entries.options
    form = await opts.async_init(entry.entry_id)
    await opts.async_configure(
        form["flow_id"], {"preview": False, "drying_modes": ["cool"], "fan": "Quiet"}
    )
    await hass.async_block_till_done()
    await call(hass, CLIMATE, "turn_off")
    end = deadline(hass, "mildew")
    await call(hass, CLIMATE, "set_fan_mode", fan_mode="Auto")
    now += 36
    await entry.runtime_data.async_reconcile()
    assert hass.states.get(CLIMATE).attributes["last_error"] is None
    assert hass.states.get(unit.entity_id).attributes["fan_mode"] == "Auto"
    assert deadline(hass, "mildew") == end
    await hass.config_entries.async_remove(entry.entry_id)
