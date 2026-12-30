"""Wet operation accumulates until the coil has been dried, across every kind of gap."""

import pytest
from homeassistant.components.climate import HVACAction, HVACMode
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.storage import Store
from test_adjust import BASE, CLIMATE, call, create

from custom_components.ac_mildew_control import controller
from custom_components.ac_mildew_control.const import DOMAIN
from custom_components.ac_mildew_control.usage import Usage

pytestmark = pytest.mark.asyncio
THRESHOLD = f"number.{BASE}_mildew_threshold_minutes"
DRYING = f"binary_sensor.{BASE}_drying"
SWITCH = f"switch.{BASE}_mildew"


class Room:
    """One unit with a clean record, and a clock that only moves when told to."""

    def __init__(self, hass, unit, monkeypatch):
        self.hass = hass
        self.unit = unit
        self.now = controller.time()
        monkeypatch.setattr(controller, "time", lambda: self.now)
        unit._attr_hvac_modes = [*unit._attr_hvac_modes, HVACMode.HEAT]

    async def start(self, *, preview=False, mode="off", options=None):
        if mode != self.unit.hvac_mode:
            await self.source(mode)
        self.unit.calls.clear()
        self.entry = await create(self.hass, self.unit.entity_id, preview=preview)
        if options:
            await self.configure(**options)
        return self

    @property
    def attrs(self):
        return self.hass.states.get(CLIMATE).attributes

    @property
    def minutes(self):
        return self.attrs["mildew_accumulated_minutes"]

    @property
    def drying(self):
        return self.hass.states.is_state(DRYING, "on")

    @property
    def record(self):
        return (self.minutes, self.attrs["mildew_time_reliable"])

    async def pass_time(self, minutes):
        self.now += minutes * 60
        await self.entry.runtime_data.async_reconcile()
        await self.hass.async_block_till_done()

    async def source(self, mode, action=None):
        """The original remote control, or the unit itself."""
        self.unit._attr_hvac_mode = HVACMode(mode)
        self.unit._attr_hvac_action = HVACAction(action) if action else None
        self.unit.async_write_ha_state()
        await self.hass.async_block_till_done()

    async def use(self, mode, minutes, action=None):
        await self.source(mode, action)
        await self.pass_time(minutes)

    async def off(self):
        await call(self.hass, CLIMATE, "turn_off")

    async def press(self, key):
        await call(self.hass, f"button.{BASE}_{key}", "press")

    async def online(self, value):
        self.unit._attr_available = value
        self.unit.async_write_ha_state()
        await self.hass.async_block_till_done()

    async def configure(self, **options):
        flow = self.hass.config_entries.options
        form = await flow.async_init(self.entry.entry_id)
        await flow.async_configure(form["flow_id"], {"preview": False, **options})
        await self.hass.async_block_till_done()
        return form

    async def reload(self):
        assert await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()

    async def restart(self, mode=None, minutes=0):
        assert await self.hass.config_entries.async_unload(self.entry.entry_id)
        self.now += minutes * 60
        self.hass.set_state(CoreState.starting)
        self.unit._attr_available = False
        self.unit.async_write_ha_state()
        if mode:
            self.unit._attr_hvac_mode = HVACMode(mode)
        self.unit._attr_available = True
        self.unit.async_write_ha_state()
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        self.hass.set_state(CoreState.running)
        self.hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await self.hass.async_block_till_done()


@pytest.fixture
def room(home, monkeypatch):
    return Room(*home, monkeypatch)


# Accumulating


async def test_short_runs_add_up_to_the_threshold(room):
    await room.start()
    await room.use("cool", 9)
    assert not room.attrs["will_dry"]
    await room.off()
    assert room.unit.calls == [("mode", "off")]
    assert room.record == (9, True)
    assert not room.attrs["control_issues"]
    await room.pass_time(600)
    await room.use("cool", 1)
    assert room.attrs["will_dry"]
    await room.off()
    assert room.drying
    await room.pass_time(121)
    assert room.unit.calls[-1] == ("mode", "off")
    assert room.record == (0, True)


async def test_cooling_and_dehumidifying_count_together_but_heating_does_not(room):
    await room.start()
    await room.use("cool", 6)
    await room.use("heat", 30)
    await room.use("dry", 3)
    assert room.minutes == 9
    await room.use("dry", 1)
    await room.off()
    assert room.drying


@pytest.mark.parametrize("counted", [True, False])
async def test_automatic_mode_follows_the_choice_without_an_action(room, counted):
    await room.start(options={"dry_auto": counted})
    await room.use("auto", 30)
    assert room.attrs["mildew_basis"] == "mode"
    assert room.minutes == (30 if counted else 0)
    await room.off()
    assert room.drying == counted


async def test_shutdown_timer_uses_the_same_threshold(room):
    await room.start()
    await call(room.hass, f"number.{BASE}_shutdown_minutes", "set_value", value=5)
    await room.source("cool")
    await room.press("start_shutdown")
    await room.pass_time(5.1)
    assert room.unit.calls == [("mode", "off")]
    await room.source("cool")
    await room.press("start_shutdown")
    await room.pass_time(5.1)
    assert room.drying


async def test_threshold_and_switch_can_change_at_any_time(room):
    await room.start()
    await room.use("cool", 5)
    await call(room.hass, THRESHOLD, "set_value", value=5)
    assert room.attrs["will_dry"]
    await call(room.hass, THRESHOLD, "set_value", value=20)
    assert not room.attrs["will_dry"]
    await call(room.hass, SWITCH, "turn_off")
    await room.pass_time(15)
    assert room.minutes == 20 and not room.attrs["will_dry"]
    await room.off()
    assert room.unit.calls == [("mode", "off")]
    await call(room.hass, SWITCH, "turn_on")
    await room.source("cool")
    await room.off()
    assert room.drying


async def test_zero_threshold_needs_some_wet_time(room):
    await room.start()
    await call(room.hass, THRESHOLD, "set_value", value=0)
    await room.use("heat", 5)
    await room.off()
    assert not room.drying
    await room.use("cool", 0.1)
    await room.off()
    assert room.drying


async def test_threshold_bounds_and_persistence(room):
    await room.start()
    state = room.hass.states.get(THRESHOLD)
    assert float(state.state) == 10
    assert (state.attributes["min"], state.attributes["max"]) == (0, 120)
    for value in (-1, 121, 2.5):
        with pytest.raises(ServiceValidationError):
            await call(room.hass, THRESHOLD, "set_value", value=value)
    await call(room.hass, THRESHOLD, "set_value", value=0)
    await room.reload()
    assert float(room.hass.states.get(THRESHOLD).state) == 0


async def test_running_unit_is_not_written_to_disk_every_minute(room, monkeypatch):
    await room.start()
    await room.source("cool")
    save, writes = Store.async_save, []

    async def counted(store, data):
        writes.append(store.key)
        await save(store, data)

    monkeypatch.setattr(Store, "async_save", counted)
    for _ in range(30):
        await room.pass_time(1)
    assert room.minutes == 30
    assert not writes


# Reported action


async def test_reported_action_replaces_the_mode(room):
    await room.start(options={"dry_auto": False})
    await room.use("auto", 60, "heating")
    assert room.minutes == 0
    await room.use("auto", 10, "cooling")
    assert room.attrs["mildew_basis"] == "action"
    await room.use("auto", 30, "idle")
    assert room.minutes == 10
    await room.off()
    assert room.drying


@pytest.mark.parametrize("action", ["idle", None])
async def test_action_that_never_cools_is_not_trusted(room, action):
    await room.start()
    await room.use("cool", 10, action)
    assert room.attrs["mildew_basis"] == "mode"
    await room.off()
    assert room.drying


async def test_action_evidence_is_remembered_until_a_running_unit_loses_it(room):
    await room.start()
    await room.use("cool", 1, "cooling")
    await room.source("off")
    await room.reload()
    assert room.attrs["mildew_basis"] == "action"
    await room.use("cool", 5, "idle")
    assert room.minutes == 1
    await room.use("cool", 5)
    assert room.attrs["mildew_basis"] == "mode"
    assert room.minutes == 6


async def test_simulated_action_is_not_evidence(room):
    await room.start(preview=True)
    await call(room.hass, CLIMATE, "set_hvac_mode", hvac_mode="cool")
    await room.pass_time(4)
    assert room.attrs["hvac_action"] == "cooling"
    assert room.attrs["mildew_basis"] == "mode"
    assert not room.entry.runtime_data.reports_action
    await room.off()
    assert not room.drying
    await call(room.hass, CLIMATE, "set_hvac_mode", hvac_mode="cool")
    await room.pass_time(6)
    await room.off()
    assert room.drying
    assert not room.unit.calls


async def test_simulation_keeps_the_real_record_apart(room):
    await room.start()
    await room.use("cool", 7)
    await room.source("off")
    await room.configure(preview=True)
    assert room.minutes == 0
    await call(room.hass, CLIMATE, "set_hvac_mode", hvac_mode="cool")
    await room.pass_time(3)
    assert room.minutes == 3
    await room.configure(preview=False)
    assert room.record == (7, True)


# When to forget and when to keep


async def test_stop_button_keeps_the_record(room):
    await room.start()
    await room.use("cool", 12)
    await room.off()
    await room.pass_time(60)
    await room.press("stop_mildew")
    assert room.unit.calls[-1] == ("mode", "off")
    await room.reload()
    assert room.record == (12, True)


async def test_continuing_after_cancel_starts_the_users_own_fan_run(room):
    await room.start()
    await room.use("cool", 12)
    await room.off()
    await room.pass_time(60)
    await room.press("cancel_mildew")
    await room.pass_time(119)
    assert room.record == (12, True)
    await room.pass_time(1)
    assert room.record == (0, True)
    await room.off()
    assert not room.drying
    assert room.unit.calls[-1] == ("mode", "off")


async def test_cooling_during_drying_continues_the_count(room):
    await room.start()
    await room.use("cool", 12)
    await room.off()
    await room.pass_time(60)
    await room.use("cool", 3)
    assert room.record == (15, True)


@pytest.mark.parametrize("modes", [["fan_only"], ["heat"], ["heat", "fan_only"]])
@pytest.mark.parametrize("enough", [True, False])
async def test_own_fan_or_heating_dries_only_if_it_lasts(room, modes, enough):
    await room.start()
    await room.use("cool", 20)
    for mode in modes:
        await room.use(mode, (120 if enough else 118) / len(modes))
    assert room.record == (0 if enough else 20, True)
    await room.off()
    assert room.drying != enough
    if enough:
        assert room.unit.calls[-1] == ("mode", "off")


@pytest.mark.parametrize("gap", ["cool", "off", "outage", "restart", "auto"])
async def test_interrupted_fan_run_starts_over(room, gap):
    await room.start(options={"dry_auto": False})
    await room.use("cool", 20)
    await room.use("fan_only", 100)
    if gap == "outage":
        await room.online(False)
        await room.online(True)
    elif gap == "restart":
        await room.restart()
    else:
        await room.source(gap)
        await room.source("fan_only")
    await room.pass_time(100)
    assert room.record == (20, True)
    await room.pass_time(20)
    assert room.record == (0, True)


async def test_idle_fan_does_not_count_as_drying_with_an_action(room):
    await room.start()
    await room.use("cool", 20, "cooling")
    await room.use("heat", 100, "heating")
    await room.use("heat", 10, "idle")
    await room.use("heat", 100, "heating")
    assert room.minutes == 20
    await room.pass_time(20)
    assert room.minutes == 0


async def test_refused_fan_keeps_the_record(room, monkeypatch):
    await room.start()
    await room.use("cool", 12)
    original = room.unit.async_set_hvac_mode

    async def no_fan(mode):
        if mode == "fan_only":
            raise HomeAssistantError("Fan mode refused")
        await original(mode)

    monkeypatch.setattr(room.unit, "async_set_hvac_mode", no_fan)
    await room.off()
    assert room.hass.states.is_state(CLIMATE, "off")
    assert room.record == (12, True)


async def test_finished_drying_is_forgotten_only_once_the_unit_is_off(
    room, monkeypatch
):
    await room.start()
    await room.use("cool", 12)
    await room.off()
    original = room.unit.async_turn_off
    sent = []

    async def ignored():
        sent.append(room.now)

    monkeypatch.setattr(room.unit, "async_turn_off", ignored)
    for minutes in (120.1, 0.6, 0.6, 5):
        await room.pass_time(minutes)
    assert room.attrs["last_error"] == "off_unconfirmed"
    assert room.record == (12, True)
    assert len(sent) == 2
    # Already dried. Asking again must stop the fan, not start two more hours.
    await room.off()
    assert len(sent) == 3 and not room.drying
    await room.reload()
    assert room.record == (12, True)
    await original()
    await room.hass.async_block_till_done()
    assert room.record == (0, True)


async def test_new_cooling_after_unconfirmed_stop_needs_drying_again(room, monkeypatch):
    await room.start()
    await room.use("cool", 12)
    await room.off()

    async def ignored():
        pass

    monkeypatch.setattr(room.unit, "async_turn_off", ignored)
    for minutes in (120.1, 0.6, 0.6):
        await room.pass_time(minutes)
    monkeypatch.undo()
    monkeypatch.setattr(controller, "time", lambda: room.now)
    await room.use("cool", 1)
    assert room.record == (13, True)
    assert room.attrs["will_dry"]


# Which mode to resume


@pytest.mark.parametrize(
    ("last", "expected"), [("fan_only", "dry"), ("heat", "heat"), ("auto", "auto")]
)
@pytest.mark.parametrize("reload", [True, False])
async def test_resume_after_drying_from_another_mode(room, last, expected, reload):
    await room.start(options={"dry_auto": False})
    await room.use("cool", 10)
    await room.use("dry", 10)
    await room.use(last, 5)
    room.unit.calls.clear()
    await room.off()
    assert room.drying
    # A running fan is taken over. It is not told to do what it already does.
    assert room.unit.calls == ([] if last == "fan_only" else [("mode", "fan_only")])
    await room.pass_time(120.1)
    assert room.hass.states.is_state(room.unit.entity_id, "off")
    if reload:
        await room.reload()
    await call(room.hass, CLIMATE, "turn_on")
    assert room.hass.states.is_state(room.unit.entity_id, expected)


# Outages, restarts and upgrades


@pytest.mark.parametrize("gap", ["outage", "restart"])
@pytest.mark.parametrize(
    ("before", "after", "reliable"),
    [
        ("cool", "cool", False),
        ("cool", "off", False),
        ("off", "cool", False),
        ("off", "off", True),
        ("heat", "off", True),
    ],
)
async def test_unseen_wet_time_makes_the_record_unreliable(
    room, gap, before, after, reliable
):
    await room.start()
    await room.use("cool", 2)
    await room.use(before, 1)
    if gap == "restart":
        await room.restart(after, minutes=30)
    else:
        await room.online(False)
        await room.pass_time(30)
        room.unit._attr_hvac_mode = HVACMode(after)
        await room.online(True)
    assert room.attrs["mildew_time_reliable"] == reliable
    if after == "off":
        await room.source("cool")
    await room.off()
    assert room.drying != reliable
    if room.drying:
        await room.pass_time(120.1)
        assert room.record == (0, True)


@pytest.mark.parametrize("gap", ["outage", "restart"])
async def test_managed_drying_completes_across_a_gap(room, gap):
    await room.start()
    await room.use("cool", 12)
    await room.off()
    await room.pass_time(60)
    if gap == "restart":
        await room.restart(minutes=10)
    else:
        await room.online(False)
        await room.pass_time(10)
        await room.online(True)
    assert room.drying
    assert room.record == (12, True)
    await room.pass_time(50.1)
    assert room.unit.calls[-1] == ("mode", "off")
    assert room.record == (0, True)


async def test_plain_reload_continues_counting(room):
    await room.start()
    await room.use("cool", 6)
    await room.reload()
    assert room.record == (6, True)
    await room.pass_time(4)
    assert room.record == (10, True)
    await room.use("fan_only", 100)
    await room.reload()
    await room.pass_time(20)
    assert room.record == (0, True)


async def test_storage_failure_turns_off_and_dries_next_time(room, monkeypatch):
    await room.start()
    await room.use("cool", 12)
    save = Store.async_save

    async def broken(store, data):
        if store.key != f"{DOMAIN}.{room.entry.entry_id}":
            await save(store, data)

    monkeypatch.setattr(Store, "async_save", broken)
    await room.off()
    assert room.unit.calls == [("mode", "off")]
    assert room.record == (12, False)
    # Failing to record wet time must not make ordinary commands fail.
    await call(room.hass, CLIMATE, "set_hvac_mode", hvac_mode="cool")
    assert "storage_unverified" in room.attrs["control_issues"]
    monkeypatch.setattr(Store, "async_save", save)
    await room.pass_time(1)
    assert "storage_unverified" not in room.attrs["control_issues"]
    await room.off()
    assert room.drying


@pytest.mark.parametrize(
    ("mode", "reliable"), [("cool", False), ("heat", False), ("off", True)]
)
@pytest.mark.parametrize("late", [True, False])
async def test_upgrade_does_not_guess_earlier_operation(room, mode, reliable, late):
    await room.start()
    await room.source(mode)
    assert await room.hass.config_entries.async_unload(room.entry.entry_id)
    store = controller.storage(room.hass, room.entry)
    data = await store.async_load()
    for key in ("usage", "source_mode"):
        data.pop(key)
    data["settings"].pop("mildew_threshold_minutes")
    await store.async_save(data)
    if late:
        room.unit._attr_available = False
        room.unit.async_write_ha_state()
    assert await room.hass.config_entries.async_setup(room.entry.entry_id)
    await room.hass.async_block_till_done()
    if late:
        await room.online(True)
    assert room.record == (0, reliable)
    assert float(room.hass.states.get(THRESHOLD).state) == 10


# Settings form


async def test_form_explains_what_the_unit_reports_and_keeps_the_hidden_choice(room):
    hass = room.hass
    await room.start()
    form = await room.configure(dry_auto=False)
    assert form["step_id"] == "init_mode"
    assert room.entry.options["drying_modes"] == ["cool", "dry"]
    await room.use("cool", 1, "cooling")
    # Idle at the time of opening the form does not bring the choice back.
    await room.source("cool", "idle")
    form = await room.configure(fan="Quiet")
    assert form["step_id"] == "init_action"
    assert "dry_auto" not in form["data_schema"]({})
    assert room.entry.options["drying_modes"] == ["cool", "dry"]
    await room.use("cool", 1)
    form = await hass.config_entries.options.async_init(room.entry.entry_id)
    assert form["step_id"] == "init_mode"
    assert form["data_schema"]({})["dry_auto"] is False


async def test_unticked_cooling_is_counted_after_an_upgrade(room):
    await room.start()
    room.hass.config_entries.async_update_entry(
        room.entry, options={**room.entry.options, "drying_modes": ["auto"]}
    )
    await room.reload()
    await room.use("cool", 10)
    assert room.minutes == 10
    await room.configure()
    assert room.entry.options["drying_modes"] == ["cool", "dry", "auto"]


async def test_new_unit_that_reports_an_action_gets_the_matching_form(home):
    hass, unit = home
    unit._attr_hvac_action = HVACAction.COOLING
    unit._attr_hvac_modes = [*unit._attr_hvac_modes, HVACMode.HEAT_COOL]
    unit.async_write_ha_state()
    flow = hass.config_entries.flow
    data = {"name": "Room", "source": unit.entity_id}

    async def begin():
        return await flow.async_init(DOMAIN, context={"source": "user"}, data=data)

    form = await begin()
    assert form["step_id"] == "settings_action"
    assert form["data_schema"]({}) == {"preview": True}
    flow.async_abort(form["flow_id"])
    unit._attr_hvac_action = None
    unit.async_write_ha_state()
    form = await begin()
    assert form["step_id"] == "settings_mode"
    assert form["data_schema"]({}) == {
        "preview": True,
        "dry_auto": True,
        "dry_heat_cool": False,
    }
    result = await flow.async_configure(form["flow_id"], {"dry_heat_cool": True})
    assert result["options"]["drying_modes"] == ["cool", "dry", "auto", "heat_cool"]
    await hass.async_block_till_done()


@pytest.mark.parametrize("language", ["en", "zh-Hant"])
async def test_every_form_is_translated(home, language):
    from homeassistant.helpers import translation

    hass, _ = home
    for category, base in (("config", "settings"), ("options", "init")):
        texts = await translation.async_get_translations(
            hass, language, category, {DOMAIN}
        )
        descriptions = set()
        for suffix in ("", "_mode", "_action"):
            prefix = f"component.{DOMAIN}.{category}.step.{base}{suffix}"
            assert texts[f"{prefix}.title"] and texts[f"{prefix}.data.preview"]
            assert f"{prefix}.data.drying_modes" not in texts
            descriptions.add(texts[f"{prefix}.description"])
            assert (f"{prefix}.data.dry_auto" in texts) == (suffix == "_mode")
        assert len(descriptions) == 3


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {"seconds": -1},
        {"seconds": "5"},
        {"seconds": float("nan")},
        {"kind": "running"},
        {"reliable": None},
        {"since": True},
    ],
)
async def test_damaged_record_is_ignored(data):
    assert Usage.load(data) is None
