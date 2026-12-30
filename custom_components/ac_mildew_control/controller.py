"""Runtime for one source. Only _send can dispatch a command to a physical unit."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from time import time

from homeassistant.components.climate import ClimateEntityFeature as Feature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CoreState, HomeAssistant, State, callback
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_entity_registry_updated_event,
    async_track_state_change_event,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store

from .alerts import Alerts
from .const import ADJUST_STEP, DOMAIN, DURATION_LIMITS, MILDEW, SHUTDOWN, THRESHOLD
from .countdown import Countdown
from .feedback import CONFIRM_SECONDS, Pending, signature
from .sources import has_legacy_owner, is_proxy, resolve_source
from .temperature import validate_temperature
from .usage import (
    ALWAYS_WET,
    BLOW,
    OFF,
    OPTIONAL_WET,
    WET,
    Usage,
    classify,
    confirms_action,
    lost_action,
)

_LOGGER = logging.getLogger(__name__)
_DEFAULTS = {
    "mildew": True,
    "mildew_minutes": 120,
    "shutdown_minutes": 60,
    ADJUST_STEP: 60,
    THRESHOLD: 10,
}
_FAN = "fan_only"


def _reported(state: State | None) -> bool:
    return (
        state is not None
        and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        and not state.attributes.get("restored")
    )


def _valid_setting(key: str, value: object) -> bool:
    if key == MILDEW:
        return isinstance(value, bool)
    return (
        key in DURATION_LIMITS
        and type(value) is int
        and DURATION_LIMITS[key][0] <= value <= DURATION_LIMITS[key][1]
    )


def storage(hass: HomeAssistant, entry: ConfigEntry) -> Store:
    """Separate preferences and deadlines from both the old helpers and other rooms."""
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}", atomic_writes=True)


class Controller:
    """Serialize commands, callbacks and source feedback for one config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, source: str) -> None:
        self.hass = hass
        self.entry = entry
        self.source = source
        self.preview = entry.options.get("preview", True) is not False
        self.settings = _DEFAULTS.copy()
        self.alerts = Alerts(hass, entry, source)
        self._supports_drying: bool | None = None
        self._observe_modes(hass.states.get(source))
        self._resume_mode: str | None = None
        self._fan_since: str | None = None
        # The last mode reported, whether reports were then interrupted, and the
        # new State timestamp if the same mode was found afterwards.
        self._source_mode: str | None = None
        self._gap = False
        self._continued_at: str | None = None
        # Whether the original unit has proven that it reports real operation.
        self.reports_action = False
        self._usage = Usage()
        self._other_usage: dict = {}
        self._store = storage(hass, entry)
        self._saved = {}
        self._lock = asyncio.Lock()
        self._listeners = set()
        self._cancel_tick = None
        self._closed = False
        self._started = False
        self._shadow = {}
        self._cycle: Countdown | None = None
        self._pending: Pending | None = None
        self._airflow: dict[str, str] = {}
        self._airflow_check: float | None = None

    @property
    def state(self) -> State | None:
        """The preview follows capabilities and ambient readings, never actuator changes."""
        raw = self.hass.states.get(self.source)
        if not _reported(raw):
            return None
        if not self.preview:
            return raw
        attrs = dict(raw.attributes)
        attrs.update(self._shadow)
        mode = attrs.pop("hvac_mode", raw.state)
        attrs["hvac_action"] = {
            "off": "off",
            "cool": "cooling",
            "heat": "heating",
            "dry": "drying",
            _FAN: "fan",
        }.get(mode, "idle")
        return State(self.source, mode, attrs)

    @property
    def busy(self) -> bool:
        return self._cycle is not None or self._pending is not None

    def _owns(self, kind: str) -> bool:
        return self._cycle is not None and self._cycle.kind == kind

    @property
    def drying(self) -> bool:
        return (
            self._owns(MILDEW)
            and (s := self.state) is not None
            and s.state == _FAN
            and (self.preview or self._fan_since == s.last_changed.isoformat())
        )

    def remaining(self, kind: str) -> int:
        return self._cycle.minutes(time()) if self._owns(kind) else 0

    def _observe_modes(self, state: State | None):
        if _reported(state) and (modes := state.attributes.get("hvac_modes")):
            self._supports_drying = _FAN in modes

    def _observe_run(self, state: State | None):
        """Treat the same mode before and after an outage as one run.

        A reconnection or HA restart resets last_changed, so it cannot prove a new
        run. Wrongly ending someone's fan is milder than leaving a unit on.
        """
        if self.preview:
            return
        if not _reported(state):
            self._gap = True
            return
        if self._gap and state.state == self._source_mode:
            self._continued_at = state.last_changed.isoformat()
            if self._owns(MILDEW) and self._fan_since:
                self._fan_since = self._continued_at
        self._gap = False
        self._source_mode = state.state

    @property
    def _by_action(self) -> bool:
        # The simulation derives an action from its mode. That is not evidence.
        return self.reports_action and not self.preview

    @property
    def _dry_after(self) -> float:
        return self.settings["mildew_minutes"] * 60

    def _observe_action(self, raw: State | None):
        if not _reported(raw):
            return
        if confirms_action(raw):
            self.reports_action = True
        elif lost_action(raw):
            self.reports_action = False

    def _observe_usage(self, state: State | None):
        """Attribute the time since the last observation to what the unit was doing."""
        now = time()
        if not _reported(state):
            self._usage.observe(None, now, self._dry_after)
            return
        options = self.entry.options.get("drying_modes", ("cool", "dry", "auto"))
        kind = classify(
            state,
            by_action=self._by_action,
            wet_modes=(*ALWAYS_WET, *(m for m in OPTIONAL_WET if m in options)),
            managed=self._owns(MILDEW) or self._usage.dried,
        )
        self._usage.observe(kind, now, self._dry_after)
        self._usage.run = None if self.preview else state.last_changed.isoformat()
        if kind == WET:
            self._usage.wet_mode = state.state

    def _restore_usage(self, saved: dict):
        """Continue an interval only if the source State proves nothing happened."""
        self.reports_action = saved.get("action") is True
        profile = "preview" if self.preview else "live"
        # A simulation ends when it is turned off. The real unit's record does not.
        if self.preview and saved.get("live"):
            self._other_usage = {"live": saved["live"]}
        raw = self.hass.states.get(self.source)
        self._observe_action(raw)
        state = self.state
        if usage := Usage.load(saved.get(profile)):
            self._usage = usage
            if (
                self.hass.state is not CoreState.running
                or state is None
                or not (self.preview or usage.run == state.last_changed.isoformat())
            ):
                usage.interrupt()
            elif usage.kind == BLOW and self._by_action:
                # The action may have changed without changing the mode.
                usage.since = time()
        self._observe_usage(state)

    @property
    def mildew_controls_available(self) -> bool:
        # Loss of connectivity is not evidence that capabilities changed.
        # Always retain the stop/cancel path for an existing cycle.
        return self._supports_drying is not False or self._owns(MILDEW)

    def _will_dry(self, state: State) -> bool:
        """Only accumulated operation matters, not the mode at the time of turning off."""
        return bool(
            self.settings[MILDEW]
            and state.state != OFF
            and not self._owns(MILDEW)
            and _FAN in (state.attributes.get("hvac_modes") or [])
            and self._usage.due(time(), self.settings[THRESHOLD] * 60)
        )

    @property
    def attributes(self) -> dict:
        s = self.state
        result = {
            "preview": self.preview,
            "source_climate": self.source,
            "pending_command": self._pending.target if self._pending else None,
            "command_check_at": datetime.fromtimestamp(
                self._pending.check_at, UTC
            ).isoformat()
            if self._pending
            else None,
            "command_attempts": self._pending.attempts if self._pending else 0,
            "last_error": self.alerts.last_error,
            "control_issues": self.alerts.codes,
            "actual_hvac_mode": s.state if s else None,
            "mildew_supported": self._supports_drying,
            "mildew_duration": "{}:{:02}:00".format(
                *divmod(self.settings["mildew_minutes"], 60)
            ),
            "mildew_enabled": self.settings[MILDEW]
            and self._supports_drying is not False,
            "mildew_basis": "action" if self._by_action else "mode",
            "mildew_accumulated_minutes": int(self._usage.total(time()) // 60),
            "mildew_time_reliable": self._usage.reliable,
            "will_dry": bool(s and self._will_dry(s)),
        }
        for kind in (MILDEW, SHUTDOWN):
            timer = self.timer(kind)
            result[f"{kind}_timer"] = self.entity_id("sensor", f"{kind}_timer")
            result[f"{kind}_state"] = timer["state"]
            result[f"{kind}_finishes_at"] = timer["finishes_at"]
            result[f"{kind}_remaining"] = timer["remaining"]
        return result

    def entity_id(self, domain: str, key: str) -> str | None:
        """Follow renames of this room's own entities."""
        return er.async_get(self.hass).async_get_entity_id(
            domain, DOMAIN, f"{self.entry.entry_id}_{key}"
        )

    def timer(self, kind: str) -> dict:
        """Describe a countdown like a Home Assistant timer."""
        cycle = self._cycle if self._owns(kind) else None
        if cycle is None:
            return {"state": "idle", "finishes_at": None, "remaining": None}
        if cycle.paused:
            return {
                "state": "paused",
                "finishes_at": None,
                "remaining": cycle.clock(time()),
            }
        # Omit the time left. It would change every second.
        return {
            "state": "active",
            "finishes_at": datetime.fromtimestamp(cycle.deadline, UTC).isoformat(),
            "remaining": None,
        }

    def _snapshot(self):
        return {
            "settings": self.settings.copy(),
            "preview": self.preview,
            "shadow": self._shadow.copy() if self.preview else {},
            "fan_since": self._fan_since,
            "source_mode": self._source_mode if self._cycle else None,
            "resume_mode": self._resume_mode,
            "issues": self.alerts.saved,
            # User mode changes and deferred setpoints never replay on startup.
            "pending": self._pending.target
            if self._pending and (self._pending.drying or self._pending.target == "off")
            else None,
            "cycle": asdict(self._cycle) if self._cycle else None,
            "usage": {
                **self._other_usage,
                "action": self.reports_action,
                "preview" if self.preview else "live": self._usage.dump(),
            },
        }

    async def _persist(self):
        data = self._snapshot()
        if data == self._saved:
            return
        try:
            await self._store.async_save(data)
            # Store may log an I/O error without raising. Read through a fresh
            # handle so our own pending buffer cannot certify a failed write.
            if await storage(self.hass, self.entry).async_load() != data:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="storage_unverified"
                )
        except (OSError, HomeAssistantError):
            self.alerts.report("storage_unverified")
            # Losing wet time only makes the next shutdown less exact. It must not
            # turn a command that reached the unit into an error.
            if {**data, "usage": None} == {**self._saved, "usage": None}:
                return
            raise
        self._saved = data
        self.alerts.resolve("storage_unverified")

    async def async_start(self):
        self._saved = data = await self._store.async_load() or {}
        for key, value in data.get("settings", {}).items():
            if _valid_setting(key, value):
                self.settings[key] = value
        # Never transfer a simulated timer to a real actuator (or vice versa).
        if data.get("preview") is self.preview:
            self.alerts.restore(data.get("issues"))
            if data.get("resume_mode") in ("cool", "dry", "auto", "heat_cool", "heat"):
                self._resume_mode = data["resume_mode"]
            if self.preview:
                self._shadow = dict(data.get("shadow", {}))
            if saved := data.get("cycle"):
                try:
                    self._cycle = Countdown(**saved)
                    self._source_mode = data.get("source_mode")
                    if self._owns(MILDEW):
                        self._fan_since = data.get("fan_since")
                        # Beta 4 and 5 saved the fan session without its mode.
                        if self._fan_since:
                            self._source_mode = _FAN
                except (TypeError, ValueError):
                    _LOGGER.error(
                        "Ignored invalid AC Mildew Control countdown for %s",
                        self.source,
                    )
            if data.get("pending") in ("off", _FAN):
                # Do not replay a command after losing the event stream.
                self._clear()
                if not (self.state and self.state.state == "off"):
                    self.alerts.report(
                        "off_unconfirmed"
                        if data["pending"] == "off"
                        else "fan_unconfirmed"
                    )
        # A reload keeps the source State, so its timestamp is still evidence.
        # A restart recreates it.
        self._gap = self.hass.state is not CoreState.running
        self._observe_run(self.hass.states.get(self.source))
        if self.preview and (s := self.state):
            self._shadow.setdefault("hvac_mode", s.state)
        usage = data.get("usage")
        self._restore_usage(usage if isinstance(usage, dict) else {})
        await self._persist()
        self.entry.async_on_unload(self.close)
        self.entry.async_on_unload(self.alerts.close)
        self.entry.async_on_unload(
            async_track_state_change_event(
                self.hass, [self.source], self._source_changed
            )
        )
        if self.entry.data.get("source_registry_id"):
            self.entry.async_on_unload(
                async_track_entity_registry_updated_event(
                    self.hass, self.source, self._renamed
                )
            )
        self.entry.async_on_unload(async_at_started(self.hass, self._ready))

    @callback
    def _renamed(self, event):
        if event.data["action"] == "remove" or "entity_id" in event.data.get(
            "changes", {}
        ):
            self.hass.config_entries.async_schedule_reload(self.entry.entry_id)

    @callback
    def _ready(self, hass):
        self._started = True
        self._changed(None)

    @callback
    def _source_changed(self, event):
        # Keep a real mode exit even if the appliance changes again before the
        # queued coroutine runs. Never let an old event cancel a new cycle.
        if self._closed:
            return
        lost = None
        new = event.data.get("new_state")
        self._observe_modes(new)
        self._observe_run(new)
        self._observe_action(new)
        self._observe_usage(self.state if self.preview else new)
        # A later manual run supersedes our one-shot return mode, even
        # if another state change arrives before reconciliation runs.
        if (
            not self.preview
            and new
            and new.state not in ("off", STATE_UNKNOWN, STATE_UNAVAILABLE)
            and (new.state != _FAN or not self.drying)
        ):
            self._resume_mode = None
        if self._pending and not self.preview:
            self._pending.observe(new)
        if (
            not self.preview
            and not self._pending
            and new
            and new.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        ) and (new.state == "off" or (self._owns(MILDEW) and new.state != _FAN)):
            lost = self._cycle
        self.entry.async_create_task(
            self.hass, self.async_reconcile(lost), "refresh AC Mildew Control source"
        )

    @callback
    def _changed(self, event):
        if not self._closed:
            self.entry.async_create_task(
                self.hass, self.async_reconcile(), "check AC countdown"
            )

    @callback
    def close(self):
        self._closed = True
        if self._cancel_tick:
            self._cancel_tick()
            self._cancel_tick = None

    @callback
    def subscribe(self, listener: Callable[[], None]):
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    def _publish(self):
        if self._closed:
            return
        if self._cancel_tick:
            self._cancel_tick()
            self._cancel_tick = None
        if self._started and self._pending:
            self._cancel_tick = async_call_later(
                self.hass, max(0.1, self._pending.check_at - time()), self._changed
            )
        elif self._started:
            now = time()
            delays = []
            if self._cycle and (tick := self._cycle.next_tick(now)) is not None:
                # Recheck overdue offline units on reconnect and once a minute.
                delays.append(tick or 60)
            if self._cycle and self._airflow_check and self.drying:
                delays.append(max(0.1, self._airflow_check - now))
            tick = self._usage.next_tick(
                now, self.settings[THRESHOLD] * 60, self._dry_after
            )
            if tick is not None:
                delays.append(max(0.1, tick))
            if delays:
                self._cancel_tick = async_call_later(
                    self.hass, min(delays), self._changed
                )
        for listener in list(self._listeners):
            listener()

    @asynccontextmanager
    async def _transaction(self, *, edit=False):
        async with self._lock:
            if self._closed:
                raise ServiceValidationError("AC Mildew Control has been unloaded")
            if edit:
                before = (
                    self._pending,
                    self._cycle,
                    self._fan_since,
                    self._airflow.copy(),
                    self._airflow_check,
                    self.settings.copy(),
                )
            self._observe_usage(self.state)
            try:
                yield
            finally:
                try:
                    self._observe_usage(self.state)
                    await self._persist()
                except (HomeAssistantError, OSError):
                    # A user edit has no hardware side effects. Never roll back
                    # a real appliance transition to a fictitious old mode.
                    if edit:
                        (
                            self._pending,
                            self._cycle,
                            self._fan_since,
                            self._airflow,
                            self._airflow_check,
                            self.settings,
                        ) = before
                    raise
                finally:
                    self._publish()

    def _require_state(self) -> State:
        state = self.state
        if not state or self._closed:
            raise ServiceValidationError("AC Mildew Control source unavailable")
        return state

    async def _send(self, service: str, **data):
        """Keep preview completely local and revalidate the live target on every write."""
        state = self._require_state()
        if self.preview:
            if service == "turn_off":
                data["hvac_mode"] = "off"
            self._shadow.update(data)
            return
        if (
            not self._started
            or resolve_source(self.hass, self.entry.data) != self.source
            or is_proxy(self.hass, self.source)
            or has_legacy_owner(self.hass, self.source)
        ):
            raise ServiceValidationError(
                "AC Mildew Control source changed or another controller owns it"
            )
        if (
            service == "turn_off"
            and not state.attributes.get("supported_features", 0) & Feature.TURN_OFF
        ):
            service, data = "set_hvac_mode", {"hvac_mode": "off"}
        await self.hass.services.async_call(
            "climate", service, {**data, "entity_id": self.source}, blocking=True
        )

    def _clear(self):
        self._airflow = {}
        self._airflow_check = None
        self._pending = None
        self._fan_since = None
        self._cycle = None

    async def _shutdown(self, *, scheduled=False):
        state = self._require_state()
        if state.state == "off" or self._owns(MILDEW) or self._pending:
            return
        if not self._will_dry(state):
            await self._request_off(scheduled=scheduled)
            return
        # Persist ownership before changing the fan. A failure to save must not
        # leave the unit blowing without any record of when to stop it.
        self.alerts.resolve("session_changed")
        previous = self._cycle
        self._cycle = Countdown(MILDEW, time() + self.settings["mildew_minutes"] * 60)
        self._pending = Pending(
            _FAN, signature(state), time() + CONFIRM_SECONDS, drying=True
        )
        try:
            try:
                await self._persist()
            except (OSError, HomeAssistantError):
                # Drying needs a saved deadline. Turning off does not.
                saved = False
            else:
                saved = True
            if not self._untouched(self._pending):
                self._clear()
                return
            if saved and state.state == _FAN:
                # Already blowing at the user's request. Take over that run.
                await self._check_feedback()
            elif saved:
                await self._dispatch(scheduled=scheduled)
            else:
                self._clear()
                # The coil stays wet and its record may be lost.
                self._usage.reliable = False
                await self._request_off(scheduled=scheduled)
        except Exception:
            if not self.drying:
                self._clear()
                if previous and previous.seconds(time()) > 0:
                    self._cycle = previous
            raise

    def _untouched(self, request: Pending) -> bool:
        """Whether the source still is as it was when the request was made."""
        if self.preview:
            return True
        state = self.state
        return (
            state is not None
            and not request.interrupted
            and signature(state) == request.origin
        )

    async def _confirm_fan(self):
        self._pending = None
        self.alerts.resolve("drying_skipped")
        if not self.preview:
            self._fan_since = self._require_state().last_changed.isoformat()
        for key in ("fan", "swing"):
            setting = self.entry.options.get(key)
            issue = f"{key}_setting_unconfirmed"
            if not setting:
                self.alerts.resolve(issue)
                continue
            if not self.drying:
                break
            attrs = self.state.attributes
            if setting not in (attrs.get(f"{key}_modes") or []):
                self.alerts.report(issue)
                continue
            self._airflow[key] = setting
            if attrs.get(f"{key}_mode") == setting:
                continue
            try:
                await self._send(f"set_{key}_mode", **{f"{key}_mode": setting})
            except (HomeAssistantError, TimeoutError):
                self.alerts.report(issue)
        if self._airflow:
            # Give the source one normal polling interval. Never fight the
            # remote or abandon the stop deadline over an optional preference.
            self._airflow_check = time() + 35

    def _verify_airflow(self, state: State):
        if self._airflow_check is not None and self._airflow_check <= time():
            self._airflow_check = None
            for key, expected in self._airflow.items():
                issue = f"{key}_setting_unconfirmed"
                if state.attributes.get(f"{key}_mode") != expected:
                    self.alerts.report(issue)
                else:
                    self.alerts.resolve(issue)
            self._airflow.clear()

    async def _stop_drying(self, *, scheduled=False):
        # A stale dashboard action may arrive after someone resumed cooling.
        if self.drying:
            if self._pending and self._pending.target != "off":
                self._pending = None
            await self._request_off(scheduled=scheduled)

    async def _request_off(self, *, scheduled=False, superseded=None):
        if self._pending:
            return
        self._pending = Pending(
            "off",
            signature(self._require_state()),
            time() + CONFIRM_SECONDS,
            superseded=superseded,
        )
        await self._dispatch(scheduled=scheduled)

    async def _dispatch(self, *, scheduled=False):
        request = self._pending
        try:
            if request.target in ("on", "off"):
                await self._send(f"turn_{request.target}")
            else:
                await self._send("set_hvac_mode", hvac_mode=request.target)
        except (ServiceValidationError, Unauthorized):
            # Eligibility failures cannot be corrected by retrying.
            if not await self._fail_request(request, scheduled) and not scheduled:
                raise
            return
        except (HomeAssistantError, OSError) as err:
            # If the device changed despite the exception, use its feedback.
            # Return an explicit manual action error to the caller. A missed
            # scheduled action or a transport timeout gets the normal grace period.
            state = self.state
            confirmed = (
                state
                and request.matches(state)
                and request.origin[0] != request.target
                and not request.interrupted
            )
            if not confirmed:
                if not scheduled and isinstance(err, HomeAssistantError):
                    if not await self._fail_request(request, scheduled):
                        raise
                    return
                _LOGGER.warning(
                    "No acknowledgement from %s for %s", self.source, request.target
                )
        request.check_at = time() + CONFIRM_SECONDS
        await self._check_feedback()

    async def _check_feedback(self):
        request = self._pending
        state = self.state
        if state and request.matches(state) and not request.interrupted:
            if not self.preview and not request.settled(state, time()):
                return
            self.alerts.resolve(
                "off_unconfirmed",
                "fan_unconfirmed",
                "mode_unconfirmed",
                "shutdown_skipped",
            )
            self._pending = None
            if request.drying:
                origin = request.origin[0]
                self._resume_mode = self._usage.wet_mode if origin == _FAN else origin
                await self._confirm_fan()
            else:
                if request.target != "off":
                    self._resume_mode = None
                if request.target == "off" or self._owns(MILDEW):
                    self._clear()
                if request.temperature:
                    # A mode change may also change temperature limits or step.
                    try:
                        validate_temperature(state.attributes, request.temperature)
                    except ServiceValidationError:
                        self.alerts.report("temperature_changed")
                    else:
                        await self._send("set_temperature", **request.temperature)
                        self.alerts.resolve("temperature_changed")
            return
        request.observe(state)
        now = time()
        if not request.interrupted and now < request.check_at:
            return
        if request.may_retry(now) and (
            not request.drying or self._cycle.seconds(now) > 0
        ):
            request.attempts += 1
            await self._dispatch(scheduled=True)
            return
        await self._fail_request(request, scheduled=True)

    async def _fail_request(self, request: Pending, scheduled: bool) -> bool:
        """Give up on a request. Return whether turning off replaced failed drying."""
        untouched = self._untouched(request)
        self._pending = None
        state = self.state
        if (
            request.drying
            or request.target == "off"
            or (self._owns(MILDEW) and not self.drying)
            or (state and state.state == "off")
        ):
            self._clear()
        if request.drying and untouched:
            # The user asked for off. Drying is only an extra step before it.
            self.alerts.report("drying_skipped")
            await self._request_off(scheduled=scheduled)
            return True
        if not state or state.state != "off" or request.target != "off":
            self.alerts.report(request.issue)
        return False

    async def async_reconcile(self, lost: Countdown | None = None):
        """Handle source feedback, clock ticks and recovery after an HA restart."""
        if self._closed:
            return
        async with self._transaction():
            if self._pending:
                await self._check_feedback()
                if self._pending or not self._cycle:
                    return
                # An attempted mode change can straddle the original deadline.
                # Check it now instead of waiting for another device update.
            if lost is not None and lost is self._cycle:
                self._clear()
            s = self.state
            if not self._started or not s:
                return
            if self.preview:
                self._shadow.setdefault("hvac_mode", s.state)
            if s.state != "off" and not self.drying:
                self._resume_mode = None
            if s.state == "off":
                self.alerts.resolve(
                    "off_unconfirmed",
                    "fan_unconfirmed",
                    "mode_unconfirmed",
                    "shutdown_skipped",
                )
            if s.state != _FAN:
                self.alerts.resolve("session_changed")
            if not self._cycle:
                return
            if self._owns(MILDEW):
                if not self.drying:
                    if s.state == _FAN:
                        # Another mode was reported in between, or an old version
                        # saved no evidence. This fan is not known to be ours.
                        self.alerts.report("session_changed")
                    self._clear()
                    return
                self._verify_airflow(s)
            elif s.state == "off":
                self._clear()
                return
            if self._cycle.paused or self._cycle.seconds(time()) > 0:
                return
            if self._owns(MILDEW):
                if self.drying:
                    # Wet time is forgotten only once the unit is seen off.
                    self._usage.dried = True
                    await self._stop_drying(scheduled=True)
                else:
                    self._clear()
            elif (
                not self.preview
                and s.last_changed.timestamp() > self._cycle.deadline
                and s.last_changed.isoformat() != self._continued_at
            ):
                # A new session started after a missed deadline. Do not turn it off.
                self.alerts.report("shutdown_skipped")
                self._clear()
            else:
                await self._shutdown(scheduled=True)

    def _supersede(self):
        """Explicit control supersedes old retries without discarding a verified drying deadline."""
        if not self._pending:
            return
        if self._pending.drying or self._pending.target == "off":
            self._clear()
        else:
            self._pending = None

    async def _request_mode(self, mode: str, temperature: dict | None = None):
        state = self._require_state()
        if mode not in (state.attributes.get("hvac_modes") or []):
            raise ServiceValidationError("Unsupported HVAC mode")
        self._supersede()
        self._pending = Pending(
            mode, signature(state), time() + CONFIRM_SECONDS, temperature=temperature
        )
        if temperature and state.state == mode:
            await self._check_feedback()
        else:
            await self._dispatch()

    async def async_mode(self, mode: str):
        async with self._transaction():
            if mode == "off":
                if (
                    self._pending
                    and not self._pending.drying
                    and self._pending.target != "off"
                ):
                    start = self._pending.target
                    self._supersede()
                    if self.drying or self._require_state().state == "off":
                        # The unit may still act on the start. Its current state
                        # does not make this off redundant.
                        await self._request_off(superseded=start)
                        return
                await self._shutdown()
            else:
                await self._request_mode(mode)

    async def async_turn_on(self):
        async with self._transaction():
            state = self._require_state()
            modes = state.attributes.get("hvac_modes") or []
            if self._resume_mode in modes and (self.drying or state.state == "off"):
                await self._request_mode(self._resume_mode)
                return
            if (
                self._pending
                and self._pending.drying
                and self._pending.origin[0] in modes
            ):
                await self._request_mode(self._pending.origin[0])
                return
            if (
                not self.preview
                and state.attributes.get("supported_features", 0) & Feature.TURN_ON
                and not self.drying
            ):
                self._supersede()
                self._pending = Pending(
                    "on", signature(state), time() + CONFIRM_SECONDS
                )
                await self._dispatch()
                return
            # Preview and mode-only devices have no native power result to query.
            for mode in ("auto", "cool", "heat_cool", *modes):
                if mode in modes and mode != "off":
                    await self._request_mode(mode)
                    return
            raise ServiceValidationError("No operating mode available")

    async def async_command(self, service: str, data: dict):
        async with self._transaction():
            if service == "set_temperature" and "hvac_mode" in data:
                target = {k: v for k, v in data.items() if k != "hvac_mode"}
                await self._request_mode(data["hvac_mode"], target)
                return
            self._supersede()
            for key in ("fan", "swing"):
                if service == f"set_{key}_mode":
                    self._airflow.pop(key, None)
                    self.alerts.resolve(f"{key}_setting_unconfirmed")
            await self._send(service, **data)
            if service == "set_temperature":
                self.alerts.resolve("temperature_changed")

    async def async_setting(self, key: str, value):
        async with self._transaction(edit=True):
            if not _valid_setting(key, value):
                raise ServiceValidationError("Invalid AC Mildew Control setting")
            self.settings[key] = value

    async def async_adjust_timer(self, minutes: int, timer: str = "current") -> None:
        """Change only a pending deadline. A rejected edit must not re-arm its tick."""
        async with self._lock:
            state = self._require_state()
            cycle = self._cycle
            now = time()
            if (
                not self._started
                or self._pending
                or not cycle
                or cycle.seconds(now) <= 0
                or state.state == "off"
                or (cycle.kind == MILDEW and not self.drying)
            ):
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="no_countdown"
                )
            if timer not in ("current", cycle.kind):
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="wrong_countdown"
                )
            try:
                self._cycle = cycle.adjust(minutes, now)
            except ValueError as err:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="adjust_out_of_range"
                ) from err
            try:
                await self._persist()
            except BaseException:
                self._cycle = cycle
                self._publish()
                raise
            if self._cycle.seconds(time()) > 0:
                self._publish()
            else:
                # Saving a shortened timer can take its last fraction of a second.
                # Reconcile now instead of waiting for the offline retry tick.
                self._changed(None)

    async def async_start_shutdown(self, minutes: int | None = None):
        async with self._transaction(edit=True):
            if (
                self._pending
                or self._owns(MILDEW)
                or self._require_state().state == "off"
            ):
                raise ServiceValidationError(
                    "Start the air conditioner before scheduling shutdown"
                )
            self.alerts.resolve("shutdown_skipped")
            minutes = minutes or self.settings["shutdown_minutes"]
            self._cycle = Countdown(SHUTDOWN, time() + minutes * 60)

    async def async_cancel_timer(self, timer: str = "current"):
        async with self._transaction(edit=True):
            if not self._cycle:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="no_countdown"
                )
            if timer not in ("current", self._cycle.kind):
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="wrong_countdown"
                )
            self._clear()

    async def async_button(self, key: str):
        if key == "start_shutdown":
            await self.async_start_shutdown()
            return
        async with self._transaction(edit=key != "stop_mildew"):
            if (
                key == "cancel_shutdown"
                and self._owns(SHUTDOWN)
                or key == "cancel_mildew"
                and self._owns(MILDEW)
            ):
                self._clear()
            elif key == "stop_mildew":
                await self._stop_drying()
            elif (
                key == "pause_resume"
                and self._cycle
                and not self._pending
                and self._cycle.seconds(now := time()) > 0
            ):
                self._cycle = self._cycle.toggle_pause(now)
