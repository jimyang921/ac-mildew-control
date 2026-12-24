"""Resolve AC Mildew Control sources and avoid overlapping controllers."""

from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN


@callback
def resolve_source(hass: HomeAssistant, data: Mapping[str, Any]) -> str | None:
    """Follow entity renames, never redirect a removed source to a reused ID."""
    if registry_id := data.get("source_registry_id"):
        entry = er.async_get(hass).async_get(registry_id)
        return entry.entity_id if entry is not None else None
    return data["source"]


@callback
def is_proxy(hass: HomeAssistant, source: str) -> bool:
    """Reject both this integration's entities and existing V1 templates."""
    entry = er.async_get(hass).async_get(source)
    state = hass.states.get(source)
    return bool(
        (entry and entry.platform == DOMAIN)
        or (state and "source_climate" in state.attributes)
    )


@callback
def has_legacy_owner(hass: HomeAssistant, source: str) -> bool:
    """Ignore our own preview while detecting other wrappers for this unit."""
    registry = er.async_get(hass)
    for state in hass.states.async_all("climate"):
        if state.attributes.get("source_climate") == source:
            entry = registry.async_get(state.entity_id)
            if entry is None or entry.platform != DOMAIN:
                return True
    return False
