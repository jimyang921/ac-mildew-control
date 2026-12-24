"""Validate the HA climate facade without issuing any device commands."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import pytest
from homeassistant.components.climate import ClimateEntityFeature as Feature
from homeassistant.components.climate import HVACAction, HVACMode
from homeassistant.core import State
from homeassistant.exceptions import ServiceValidationError

from custom_components.ac_mildew_control.climate import ACClimate


@pytest.fixture
def climate() -> ACClimate:
    entry = SimpleNamespace(
        data={"name": "Office", "key": "office", "source": "climate.source"},
        entry_id="entry",
        title="Office",
    )
    source = State(
        "climate.source",
        "cool",
        {
            "hvac_modes": ["off", "cool", "fan_only"],
            "hvac_action": "cooling",
            "supported_features": 425,
            "temperature_unit": "°C",
            "min_temp": 10,
            "max_temp": 30,
            "target_temp_step": 0.5,
            "temperature": 25.5,
            "current_temperature": 24,
            "current_humidity": 62,
            "fan_modes": ["Auto", "Quiet"],
            "fan_mode": "Auto",
            "swing_modes": ["off", "both"],
            "swing_mode": "off",
        },
    )
    controller = SimpleNamespace(
        entry=entry,
        preview=True,
        state=source,
        drying=False,
        attributes={"source_climate": source.entity_id},
        async_mode=AsyncMock(),
        async_turn_on=AsyncMock(),
        async_command=AsyncMock(),
    )
    entity = ACClimate(controller)
    entity.hass = SimpleNamespace(
        config=SimpleNamespace(units=SimpleNamespace(temperature_unit="°C"))
    )
    return entity


def test_capabilities_follow_the_latest_source(climate):
    assert climate.supported_features == 425
    assert climate.state == "cool"
    assert climate.hvac_action == HVACAction.COOLING
    assert climate.min_temp == 10 and climate.max_temp == 30
    assert climate.capability_attributes["target_temp_step"] == 0.5
    assert climate.state_attributes["temperature"] == 25.5
    assert "target_temp_high" not in climate.state_attributes
    assert climate.state_attributes["current_humidity"] == 62
    assert climate.extra_state_attributes["source_climate"] == "climate.source"
    assert climate.state_attributes["fan_mode"] == "Auto"
    climate.control.state = State(
        "climate.source",
        "fan_only",
        {"hvac_modes": ["off", "fan_only"], "hvac_action": "fan"},
    )
    assert climate.hvac_mode == HVACMode.FAN_ONLY
    assert climate.hvac_action == HVACAction.FAN
    assert "fan_modes" not in climate.capability_attributes
    climate.control.drying = True
    assert climate.state == "off"
    assert climate.hvac_action == HVACAction.OFF
    climate.control.drying = False
    climate.control.state = None
    assert climate.hvac_mode is None and climate.hvac_action is None
    assert not climate.supported_features


@pytest.mark.asyncio
async def test_temperature_and_power_go_through_controller(climate):
    await climate.async_set_temperature(
        temperature=24.5, hvac_mode=HVACMode.COOL, entity_id="climate.other"
    )
    climate.control.async_command.assert_awaited_once_with(
        "set_temperature", {"temperature": 24.5, "hvac_mode": "cool"}
    )
    with pytest.raises(ServiceValidationError):
        await climate.async_set_temperature(target_temp_low=20, target_temp_high=25)
    with pytest.raises(ServiceValidationError):
        await climate.async_set_temperature(temperature=25, hvac_mode=HVACMode.HEAT)
    await climate.async_set_temperature(temperature=24, hvac_mode=HVACMode.OFF)
    await climate.async_turn_off()
    await climate.async_turn_on()
    await climate.async_handle_set_hvac_mode_service(HVACMode.FAN_ONLY)
    climate.control.async_turn_on.assert_awaited_once_with()
    assert climate.control.async_mode.await_args_list == [
        call("off"),
        call("off"),
        call("fan_only"),
    ]
    assert climate.control.async_command.await_count == 1


@pytest.mark.asyncio
async def test_native_range_in_display_units(climate):
    climate.hass.config.units.temperature_unit = "°F"
    climate.control.state = State(
        "climate.source",
        "heat_cool",
        {
            "supported_features": int(Feature.TARGET_TEMPERATURE_RANGE),
            "hvac_modes": ["off", "heat_cool"],
            "min_temp": 50,
            "max_temp": 86,
            "target_temp_low": 70,
            "target_temp_high": 75,
        },
    )
    assert climate.native_temperature_unit == "°F"
    assert climate.state_attributes["target_temp_low"] == 70
    assert "temperature" not in climate.state_attributes
    await climate.async_set_temperature(target_temp_low=69.5, target_temp_high=74)
    climate.control.async_command.assert_awaited_once_with(
        "set_temperature", {"target_temp_low": 69.5, "target_temp_high": 74}
    )


@pytest.mark.asyncio
async def test_optional_controls_use_validated_service_arguments(climate):
    with pytest.raises(ServiceValidationError):
        await climate.async_handle_set_fan_mode_service("unrecognized")
    await climate.async_handle_set_fan_mode_service("Quiet")
    await climate.async_handle_set_swing_mode_service("both")
    climate.control.state = State(
        "climate.source",
        "cool",
        {
            "supported_features": int(
                Feature.PRESET_MODE
                | Feature.SWING_HORIZONTAL_MODE
                | Feature.TARGET_HUMIDITY
            ),
            "preset_modes": ["eco"],
            "swing_horizontal_modes": ["on", "off"],
            "humidity": 45,
        },
    )
    await climate.async_handle_set_preset_mode_service("eco")
    await climate.async_handle_set_swing_horizontal_mode_service("on")
    await climate.async_set_humidity(50)
    assert climate.control.async_command.await_args_list == [
        call("set_fan_mode", {"fan_mode": "Quiet"}),
        call("set_swing_mode", {"swing_mode": "both"}),
        call("set_preset_mode", {"preset_mode": "eco"}),
        call("set_swing_horizontal_mode", {"swing_horizontal_mode": "on"}),
        call("set_humidity", {"humidity": 50}),
    ]


def test_vendor_attributes_follow_the_unit_without_overwriting_control_state(climate):
    original = climate.control.state
    climate.control.state = State(
        "climate.source",
        "fan_only",
        {
            **original.attributes,
            "outside_temperature": 32,
            "runtime_today": 89,
            "energy_today": 3.1,
            "custom_reading": 7,
            "source_climate": "climate.bad",
            "friendly_name": "Appliance",
            "icon": "mdi:fan",
            "restored": True,
        },
    )
    climate.control.drying = True
    extra = climate.extra_state_attributes
    assert extra == {
        "source_climate": "climate.source",
        "outside_temperature": 32,
        "runtime_today": 89,
        "energy_today": 3.1,
        "custom_reading": 7,
    }
    assert climate.hvac_action == HVACAction.OFF
    climate.control.state = original
    assert "energy_today" not in climate.extra_state_attributes


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [9.5, 30.5, 24.25, float("nan"), float("inf")])
async def test_invalid_setpoint_never_changes_mode(climate, value):
    with pytest.raises(ServiceValidationError):
        await climate.async_set_temperature(temperature=value, hvac_mode=HVACMode.COOL)
    climate.control.async_command.assert_not_awaited()


@pytest.mark.asyncio
async def test_setpoint_pair_respects_bounds_step_and_order(climate):
    climate.control.state = State(
        "climate.source",
        "heat_cool",
        {
            "supported_features": int(Feature.TARGET_TEMPERATURE_RANGE),
            "min_temp": 16,
            "max_temp": 32,
            "target_temp_step": 1,
            "target_temp_low": 20,
            "target_temp_high": 25,
        },
    )
    for low, high in [(15, 24), (20, 33), (21, 22.5), (26, 23)]:
        with pytest.raises(ServiceValidationError):
            await climate.async_set_temperature(
                target_temp_low=low, target_temp_high=high
            )
    climate.control.async_command.assert_not_awaited()
