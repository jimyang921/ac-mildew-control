"""Create one controller per physical climate entity."""

from collections.abc import Mapping
from hashlib import sha256
from typing import Any

import probatio
from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .const import DOMAIN
from .sources import has_legacy_owner, is_proxy, resolve_source
from .usage import ALWAYS_WET, OPTIONAL_WET, confirms_action


def _key(source: str) -> str:
    """Use the original object ID and bound long IDs without losing uniqueness."""
    key = source.split(".", 1)[1]
    if len(key) > 64:
        key = key[:51].rstrip("_") + "_" + sha256(key.encode()).hexdigest()[:12]
    return key


def _available(hass: HomeAssistant, source: str | None) -> State | None:
    if not source or not source.startswith("climate.") or is_proxy(hass, source):
        return None
    state = hass.states.get(source)
    if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        return None
    return state


def _settings(
    flow: config_entries.ConfigFlow | config_entries.OptionsFlow,
    data: Mapping[str, Any],
    user_input: dict[str, Any] | None,
) -> ConfigFlowResult:
    """Recheck the source, capabilities and ownership at the point of submission."""
    creating = isinstance(flow, config_entries.ConfigFlow)
    current = {} if creating else flow.config_entry.options
    source = resolve_source(flow.hass, data)
    if (state := _available(flow.hass, source)) is None:
        return flow.async_abort(reason="source_unavailable")

    hvac_modes = state.attributes.get("hvac_modes") or []
    modes = [
        mode
        for mode in (*ALWAYS_WET, *OPTIONAL_WET)
        if mode in hvac_modes and "fan_only" in hvac_modes
    ]
    # The controller remembers earlier evidence. The current State may be idle.
    controller = None if creating else getattr(flow.config_entry, "runtime_data", None)
    by_action = controller.reports_action if controller else confirms_action(state)
    counted = current.get("drying_modes", ("cool", "dry", "auto"))
    optional = [] if by_action else [m for m in OPTIONAL_WET if m in modes]
    step = "settings" if creating else "init"
    if modes and by_action:
        step += "_action"
    elif optional:
        step += "_mode"
    fields = {
        probatio.Required(
            "preview", default=current.get("preview", True)
        ): selector.BooleanSelector()
    }
    for mode in optional:
        fields[probatio.Required(f"dry_{mode}", default=mode in counted)] = (
            selector.BooleanSelector()
        )
    choices = {}
    for key in ("fan", "swing"):
        values = state.attributes.get(f"{key}_modes") or []
        choices[key] = list(values) if modes else []
        if choices[key]:
            fields[probatio.Optional(key)] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=choices[key])
            )

    errors = {}
    if user_input is not None:
        options = {
            "preview": user_input.get("preview", current.get("preview", True)),
            # Hidden choices keep their value, in case the unit stops reporting.
            "drying_modes": [
                *ALWAYS_WET,
                *(
                    mode
                    for mode in OPTIONAL_WET
                    if user_input.get(f"dry_{mode}", mode in counted)
                ),
            ],
            "fan": user_input.get("fan", ""),
            "swing": user_input.get("swing", ""),
        }
        if any(
            options[k] and options[k] not in allowed for k, allowed in choices.items()
        ):
            errors["base"] = "capabilities_changed"
        elif (
            not creating
            and options["preview"] != current.get("preview", True)
            and getattr(controller, "busy", False)
        ):
            errors["preview"] = "busy"
        elif not options["preview"] and has_legacy_owner(flow.hass, state.entity_id):
            errors["preview"] = "legacy_owner"
        else:
            # An absent field is not an explicit decision to clear user preferences.
            if not modes:
                options = {**current, "preview": options["preview"]}
            if not creating:
                return flow.async_create_entry(title="", data=options)
            flow._abort_if_unique_id_configured()
            return flow.async_create_entry(
                title=data["name"], data=data, options=options
            )

    suggested = current if user_input is None else user_input
    return flow.async_show_form(
        step_id=step,
        data_schema=flow.add_suggested_values_to_schema(
            probatio.Schema(fields),
            {k: v for k, v in suggested.items() if k in choices and v in choices[k]},
        ),
        description_placeholders={"source": state.entity_id},
        errors=errors,
        last_step=True,
    )


class ACMildewControlConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Select an original climate entity and choose its operating policy."""

    VERSION = 1
    _data: dict[str, Any]

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return ACMildewControlOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            registry = er.async_get(self.hass)
            source = er.async_resolve_entity_id(registry, user_input["source"])
            name = user_input["name"].strip()
            if not name:
                errors["name"] = "invalid_name"
            elif source is None or _available(self.hass, source) is None:
                errors["source"] = "invalid_source"
            else:
                entry = registry.async_get(source)
                await self.async_set_unique_id(entry.id if entry else source)
                self._abort_if_unique_id_configured()
                if any(
                    resolve_source(self.hass, e.data) == source
                    for e in self._async_current_entries()
                ):
                    return self.async_abort(reason="already_configured")
                self._data = {"source": source, "name": name, "key": _key(source)}
                if entry:
                    self._data["source_registry_id"] = entry.id
                return await self.async_step_settings()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Required("source"): selector.EntitySelector(
                            selector.EntitySelectorConfig(
                                domain="climate",
                                exclude_entities=[
                                    s.entity_id
                                    for s in self.hass.states.async_all("climate")
                                    if is_proxy(self.hass, s.entity_id)
                                ],
                            )
                        ),
                        probatio.Required("name"): selector.TextSelector(),
                    }
                ),
                user_input or {},
            ),
            errors=errors,
            last_step=False,
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return _settings(self, self._data, user_input)

    # The same form, explained according to what the unit reports.
    async_step_settings_mode = async_step_settings
    async_step_settings_action = async_step_settings


class ACMildewControlOptionsFlow(config_entries.OptionsFlowWithReload):
    """Apply changes only to this unit."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return _settings(self, self.config_entry.data, user_input)

    async_step_init_mode = async_step_init
    async_step_init_action = async_step_init
