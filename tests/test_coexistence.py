"""Run a wrapping template climate and this integration on one simulated appliance."""

from pathlib import Path
from shutil import copyfile

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component


@pytest.mark.asyncio
async def test_original_template_and_preview_share_no_actuators(home):
    hass, unit = home
    blueprint = Path("blueprints/template/example/ac_control.yaml")
    # A template climate that wraps the same unit, like some homes already use.
    original = Path(__file__).resolve().parent / "fixtures/template_climate.yaml"
    target = Path(hass.config.path(str(blueprint)))
    target.parent.mkdir(parents=True, exist_ok=True)
    copyfile(original, target)
    source = unit.entity_id
    old = "climate.office_ac"
    old_inputs = {
        "climate_entity": source,
        "proxy_entity_id": old,
        "shutdown_timer": "timer.office_ac",
        "mildew_timer": "timer.office_mildew_ac",
        "drying_enabled": "input_boolean.office_ac_mildew",
        "drying_duration": "input_select.office_ac_mildew_duration",
    }
    helpers = {
        old_inputs["shutdown_timer"]: "idle",
        old_inputs["mildew_timer"]: "idle",
        old_inputs["drying_enabled"]: "on",
        old_inputs["drying_duration"]: "02:00:00",
    }
    for helper, value in helpers.items():
        hass.states.async_set(helper, value)
    config = {
        "template": [
            {
                "use_blueprint": {
                    "path": "example/ac_control.yaml",
                    "input": old_inputs,
                },
                "name": "Existing Office",
                "unique_id": "legacy_office",
            }
        ]
    }
    assert await async_setup_component(hass, "template", config)
    await hass.async_block_till_done()
    assert hass.states.is_state(old, "cool")
    before = er.async_get(hass).async_get(old)
    assert before.platform == "template"
    assert hass.states.get(old).attributes["source_climate"] == source
    flow = hass.config_entries.flow
    form = await flow.async_init(
        "ac_mildew_control",
        context={"source": "user"},
        data={"name": "Office", "source": source},
    )
    error = await flow.async_configure(form["flow_id"], {"preview": False})
    assert error["errors"] == {"preview": "legacy_owner"}
    created = await flow.async_configure(form["flow_id"], {"preview": True})
    await hass.async_block_till_done()
    new = "climate.ac_mildew_control_office_unit"
    assert hass.states.is_state(new, "cool")
    await hass.services.async_call(
        "climate", "turn_off", {"entity_id": new}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(new, "off")
    assert hass.states.get(new).attributes["mildew_state"] == "active"
    assert hass.states.is_state(old, "cool")
    assert not unit.calls
    await hass.config_entries.async_remove(created["result"].entry_id)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(old).id == before.id
    assert hass.states.is_state(old, "cool")
    assert all(hass.states.is_state(k, v) for k, v in helpers.items())
    assert hass.states.get(new) is None
    assert not unit.calls
