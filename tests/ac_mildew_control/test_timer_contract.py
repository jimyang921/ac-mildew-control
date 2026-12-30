"""Dashboards written for timer helpers can read and control the internal countdowns."""

from datetime import datetime

import probatio
import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from test_adjust import BASE, CLIMATE, create

from custom_components.ac_mildew_control import controller
from custom_components.ac_mildew_control.const import DOMAIN

pytestmark = pytest.mark.asyncio
SHUTDOWN = f"sensor.{BASE}_shutdown_timer"
MILDEW = f"sensor.{BASE}_mildew_timer"


async def act(hass, service, entity=CLIMATE, **data):
    await hass.services.async_call(
        DOMAIN, service, data, target={"entity_id": entity}, blocking=True
    )
    await hass.async_block_till_done()


def view(hass, entity):
    state = hass.states.get(entity)
    return (state.state, state.attributes["finishes_at"], state.attributes["remaining"])


async def test_countdowns_look_like_timer_helpers(home, monkeypatch):
    hass, unit = home
    now = controller.time()
    monkeypatch.setattr(controller, "time", lambda: now)
    await create(hass, unit.entity_id, preview=False)
    assert view(hass, SHUTDOWN) == view(hass, MILDEW) == ("idle", None, None)
    await act(hass, "start_shutdown", minutes=30)
    state, end, remaining = view(hass, SHUTDOWN)
    assert (state, remaining) == ("active", None)
    assert datetime.fromisoformat(end).timestamp() == pytest.approx(now + 1800)
    attrs = hass.states.get(CLIMATE).attributes
    # The V1 climate exposed the same names, so cards can read either version.
    assert attrs["shutdown_timer"] == SHUTDOWN and attrs["mildew_timer"] == MILDEW
    assert attrs["shutdown_finishes_at"] == end
    assert attrs["mildew_duration"] == "2:00:00"
    now += 65
    await hass.services.async_call(
        "button",
        "press",
        target={"entity_id": f"button.{BASE}_pause_resume"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert view(hass, SHUTDOWN) == ("paused", None, "0:28:55")
    assert hass.states.get(CLIMATE).attributes["shutdown_remaining"] == "0:28:55"
    await act(hass, "cancel_timer")
    assert view(hass, SHUTDOWN) == ("idle", None, None)
    assert hass.states.is_state(unit.entity_id, "cool")


async def test_start_replaces_the_countdown_without_changing_the_saved_time(home):
    hass, unit = home
    await create(hass, unit.entity_id, preview=False)
    await act(hass, "start_shutdown", minutes=120)
    first = view(hass, SHUTDOWN)[1]
    await act(hass, "start_shutdown", minutes=30)
    assert view(hass, SHUTDOWN)[1] < first
    await act(hass, "start_shutdown")
    assert hass.states.get(f"sensor.{BASE}_shutdown_remaining").state == "60"
    assert float(hass.states.get(f"number.{BASE}_shutdown_minutes").state) == 60


async def test_stop_and_cancel_drying(home):
    hass, unit = home
    await create(hass, unit.entity_id, preview=False)
    await act(hass, "stop_mildew")
    assert not unit.calls
    for service, expected in (("cancel_timer", "fan_only"), ("stop_mildew", "off")):
        await hass.services.async_call(
            "climate", "turn_off", target={"entity_id": CLIMATE}, blocking=True
        )
        await hass.async_block_till_done()
        assert view(hass, MILDEW)[0] == "active"
        with pytest.raises(ServiceValidationError):
            await act(hass, "start_shutdown", minutes=30)
        await act(hass, service)
        assert view(hass, MILDEW)[0] == "idle"
        assert hass.states.is_state(unit.entity_id, expected)


async def test_wrong_requests_change_nothing(home):
    hass, unit = home
    await create(hass, unit.entity_id, preview=False)
    with pytest.raises(ServiceValidationError):
        await act(hass, "cancel_timer")
    await act(hass, "start_shutdown", minutes=30)
    before = view(hass, SHUTDOWN)
    with pytest.raises(ServiceValidationError):
        await act(hass, "cancel_timer", timer="mildew")
    for minutes in (0, -5, 1441, 2.5, True, "30"):
        with pytest.raises(probatio.Invalid):
            await act(hass, "start_shutdown", minutes=minutes)
    assert view(hass, SHUTDOWN) == before
    await hass.services.async_call(
        "climate",
        "turn_off",
        target={"entity_id": unit.entity_id},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert view(hass, SHUTDOWN)[0] == "idle"
    with pytest.raises(ServiceValidationError):
        await act(hass, "start_shutdown", minutes=30)


async def test_links_follow_renamed_entities(home):
    hass, unit = home
    await create(hass, unit.entity_id, preview=False)
    registry = er.async_get(hass)
    registry.async_update_entity(CLIMATE, new_entity_id="climate.guest_room_ac")
    await hass.async_block_till_done()
    renamed = "climate.guest_room_ac"
    await act(hass, "start_shutdown", renamed, minutes=30)
    assert hass.states.get(SHUTDOWN).attributes["climate_entity"] == renamed
    assert hass.states.get(renamed).attributes["shutdown_timer"] == SHUTDOWN
