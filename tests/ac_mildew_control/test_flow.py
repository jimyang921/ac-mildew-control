"""Exercise wizard choices and entry safety on the isolated HA fixture."""

import probatio
import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.ac_mildew_control.sources import (
    has_legacy_owner,
    is_proxy,
    resolve_source,
)

pytestmark = pytest.mark.asyncio


async def test_source_selection_and_capabilities(home):
    """Only the original climate can be selected, and supported modes are offered."""
    hass, unit = home
    source = unit.entity_id
    wrapper = "climate.office_ac"
    hass.states.async_set(wrapper, "off", {"source_climate": source})
    flow = hass.config_entries.flow
    form = await flow.async_init("ac_mildew_control", context={"source": "user"})
    with pytest.raises(probatio.Invalid):
        form["data_schema"]({"name": "Nested", "source": wrapper})

    form = await flow.async_configure(
        form["flow_id"], {"name": "    ", "source": source}
    )
    assert form["errors"] == {"name": "invalid_name"}
    form = await flow.async_configure(
        form["flow_id"], {"name": "New room", "source": source}
    )
    schema = form["data_schema"]
    assert schema({}) == {"preview": True, "drying_modes": ["cool", "dry", "auto"]}
    for invalid in ({"drying_modes": ["heat"]}, {"fan": "High"}, {"swing": "left"}):
        with pytest.raises(probatio.Invalid):
            schema(invalid)
    flow.async_abort(form["flow_id"])
    assert not unit.calls


async def test_source_disappears_between_steps(home):
    """A climate without fan-only mode cannot be configured to dry."""
    hass, _ = home
    source = "climate.no_fan"
    hass.states.async_set(source, "off", {"hvac_modes": ["cool", "off"]})
    flow = hass.config_entries.flow
    form = await flow.async_init(
        "ac_mildew_control",
        context={"source": "user"},
        data={"name": "Second room", "source": source},
    )
    assert form["step_id"] == "settings"
    assert form["data_schema"]({}) == {"preview": True}
    hass.states.async_remove(source)
    result = await flow.async_configure(form["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "source_unavailable"


async def test_follow_renames_but_not_reused_entity_ids(home):
    hass, _ = home
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(
        "climate", "demo", "old-serial", suggested_object_id="guest"
    )
    data = {"source": entry.entity_id, "source_registry_id": entry.id}
    renamed = registry.async_update_entity(
        entry.entity_id, new_entity_id="climate.new_guest"
    )
    registry.async_get_or_create(
        "climate", "demo", "another-serial", suggested_object_id="guest"
    )
    assert resolve_source(hass, data) == renamed.entity_id
    registry.async_remove(renamed.entity_id)
    assert resolve_source(hass, data) is None


async def test_ignore_own_preview_and_guard_mode_switch(home):
    hass, unit = home
    source = unit.entity_id
    flow = hass.config_entries.flow
    form = await flow.async_init(
        "ac_mildew_control",
        context={"source": "user"},
        data={"name": "Preview", "source": source},
    )
    result = await flow.async_configure(
        form["flow_id"], {"fan": "Quiet", "swing": "off"}
    )
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.options["fan"] == "Quiet"
    assert entry.options["swing"] == "off"
    assert entry.options["preview"]
    assert is_proxy(hass, "climate.ac_mildew_control_office_unit")
    assert not has_legacy_owner(hass, source)

    await hass.services.async_call(
        "button",
        "press",
        target={"entity_id": "button.ac_mildew_control_office_unit_start_shutdown"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.busy
    options = hass.config_entries.options
    form = await options.async_init(entry.entry_id)
    result = await options.async_configure(form["flow_id"], {"preview": False})
    assert result["errors"] == {"preview": "busy"}
    assert entry.options["preview"]
    options.async_abort(form["flow_id"])
    assert not unit.calls
    await hass.config_entries.async_remove(entry.entry_id)
