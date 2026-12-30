"""The V2 identity must agree across discovery, translations and registration."""

import pytest
from homeassistant import loader
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import translation
from homeassistant.helpers.icon import async_get_icons

from custom_components.ac_mildew_control.const import DOMAIN
from custom_components.ac_mildew_control.controller import storage

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("language", "title", "preview_label"),
    [
        ("en", "AC Mildew Control", "Preview"),
        ("zh-Hant", "空調防霉控制", "模擬模式"),
    ],
)
async def test_localized_device_and_stable_entity_ids(
    home, language, title, preview_label
):
    """The HA language and preview label must never determine registry IDs."""
    hass, unit = home
    hass.config.language = language
    assert DOMAIN == "ac_mildew_control"
    integration = await loader.async_get_integration(hass, DOMAIN)
    assert integration.name == "AC Mildew Control"
    assert integration.domain == DOMAIN
    titles = await translation.async_get_translations(hass, language, "title", {DOMAIN})
    assert titles[f"component.{DOMAIN}.title"] == title

    flow = hass.config_entries.flow
    form = await flow.async_init(
        DOMAIN,
        context={"source": "user"},
        data={"name": "書房", "source": unit.entity_id},
    )
    created = await flow.async_configure(form["flow_id"], {"preview": True})
    entry = created["result"]
    await hass.async_block_till_done()
    assert entry.domain == DOMAIN
    assert storage(hass, entry).key == f"{DOMAIN}.{entry.entry_id}"
    registry = er.async_get(hass)
    devices = dr.async_get(hass)

    def identities(expected_name):
        rows = er.async_entries_for_config_entry(registry, entry.entry_id)
        assert len(rows) == 17
        assert all(row.platform == DOMAIN for row in rows)
        assert all(
            row.entity_id.split(".")[1].startswith(f"{DOMAIN}_office_unit")
            for row in rows
        )
        device_ids = {row.device_id for row in rows}
        assert len(device_ids) == 1
        device = devices.async_get(device_ids.pop())
        assert device.identifiers == {(DOMAIN, entry.entry_id)}
        assert device.manufacturer == "AC Mildew Control"
        assert device.name == expected_name
        return {row.entity_id: (row.id, row.unique_id, row.device_id) for row in rows}

    ids = identities(f"書房 · {title} · {preview_label}")
    names = (
        ("增加倒數時間", "減少倒數時間", "倒數調整幅度")
        if language == "zh-Hant"
        else ("Increase countdown", "Decrease countdown", "Countdown adjustment step")
    )
    for platform, key, name in zip(
        ("button", "button", "number"),
        ("increase_timer", "decrease_timer", "adjust_step_minutes"),
        names,
        strict=True,
    ):
        row = registry.async_get(f"{platform}.{DOMAIN}_office_unit_{key}")
        assert row.original_name == name
    status = registry.async_get(f"sensor.{DOMAIN}_office_unit_operation_status")
    assert status.original_name == (
        "運轉狀態" if language == "zh-Hant" else "Operation status"
    )
    labels = await translation.async_get_translations(
        hass, language, "entity", {DOMAIN}
    )
    for option in hass.states.get(status.entity_id).attributes["options"]:
        assert labels[
            f"component.{DOMAIN}.entity.sensor.operation_status.state.{option}"
        ]
    icons = (await async_get_icons(hass, "entity", {DOMAIN}))[DOMAIN]
    assert icons["button"]["increase_timer"]["default"] == "mdi:timer-plus-outline"
    assert icons["button"]["decrease_timer"]["default"] == "mdi:timer-minus-outline"
    options = hass.config_entries.options
    form = await options.async_init(entry.entry_id)
    await options.async_configure(form["flow_id"], {"preview": False})
    await hass.async_block_till_done()
    assert not entry.options["preview"]
    assert identities(f"書房 · {title}") == ids
    assert not unit.calls
    await hass.config_entries.async_remove(entry.entry_id)
