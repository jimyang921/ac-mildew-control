"""Per-room warnings in Home Assistant Repairs and on the existing climate."""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_RECOVERABLE = frozenset(
    {
        "off_unconfirmed",
        "fan_unconfirmed",
        "drying_skipped",
        "session_changed",
        "shutdown_skipped",
        "mode_unconfirmed",
        "temperature_changed",
        "fan_setting_unconfirmed",
        "swing_setting_unconfirmed",
    }
)


class Alerts:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, source: str):
        self.hass = hass
        self.entry_id = entry.entry_id
        self.source = source
        self._active: dict[str, None] = {}

    @property
    def last_error(self) -> str | None:
        return next(reversed(self._active), None)

    @property
    def codes(self) -> list[str]:
        return list(self._active)

    @property
    def saved(self) -> list[str]:
        # A storage warning itself must never trigger another write.
        return [code for code in self._active if code in _RECOVERABLE]

    def restore(self, codes) -> None:
        if isinstance(codes, list):
            for code in codes:
                if isinstance(code, str) and code in _RECOVERABLE:
                    self.report(code)

    def report(self, code: str) -> None:
        if code in self._active:
            return
        self._active[code] = None
        _LOGGER.warning("AC control issue on %s (%s)", self.source, code)
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{self.entry_id}_{code}",
            config_entry_id=self.entry_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=code,
            translation_placeholders={"source": self.source},
        )

    def resolve(self, *codes: str) -> None:
        for code in codes:
            if code in self._active:
                del self._active[code]
                ir.async_delete_issue(self.hass, DOMAIN, f"{self.entry_id}_{code}")

    def close(self) -> None:
        self.resolve(*self._active)
