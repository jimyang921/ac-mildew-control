"""Accumulated wet operation, which decides whether turning off needs drying."""

from dataclasses import asdict, dataclass, fields
from math import isfinite

from homeassistant.core import State

WET = "wet"  # Cooling or dehumidifying. Counts towards the threshold.
BLOW = "blow"  # The user's own fan or heating. Dries the coil if it lasts.
MANAGED = "managed"  # Drying owned by the controller. It has its own deadline.
IDLE = "idle"  # Running, but neither wet nor known to be drying.
OFF = "off"
_KINDS = (WET, BLOW, MANAGED, IDLE, OFF)

ALWAYS_WET = ("cool", "dry")
OPTIONAL_WET = ("auto", "heat_cool")
_WET_ACTIONS = ("cooling", "drying")
_BLOW_ACTIONS = ("fan", "heating")
_FAN = "fan_only"


def confirms_action(state: State) -> bool:
    """An attribute that is empty or never leaves idle says nothing about wetness."""
    return state.attributes.get("hvac_action") in _WET_ACTIONS


def lost_action(state: State) -> bool:
    return state.state != OFF and state.attributes.get("hvac_action") is None


def classify(state: State, *, by_action: bool, wet_modes, managed: bool) -> str:
    if state.state == OFF:
        return OFF
    if managed and state.state == _FAN:
        return MANAGED
    if by_action:
        action = state.attributes.get("hvac_action")
        if action in _WET_ACTIONS:
            return WET
        return BLOW if action in _BLOW_ACTIONS else IDLE
    if state.state in wet_modes:
        return WET
    return BLOW if state.state in (_FAN, "heat") else IDLE


@dataclass(slots=True)
class Usage:
    """Intervals are stored by their start, so a running unit needs no periodic writes."""

    seconds: float = 0
    # False if the unit may have been wet for a time that nobody observed.
    reliable: bool = True
    # None while the source is offline. `before` then keeps the last known kind.
    kind: str | None = None
    before: str | None = None
    since: float = 0
    # Drying reached its deadline, but the unit has not been seen off since.
    dried: bool = False
    # The latest mode that was wet, to resume after drying from fan-only mode.
    wet_mode: str | None = None
    # last_changed of the source, to recognize the same run after a reload.
    run: str | None = None

    @classmethod
    def load(cls, data) -> "Usage | None":
        if not isinstance(data, dict):
            return None
        usage = cls(**{f.name: data[f.name] for f in fields(cls) if f.name in data})
        numbers = (usage.seconds, usage.since)
        if (
            any(type(n) not in (int, float) or not isfinite(n) for n in numbers)
            or usage.seconds < 0
            or usage.kind not in (*_KINDS, None)
            or usage.before not in (*_KINDS, None)
            or type(usage.reliable) is not bool
            or type(usage.dried) is not bool
        ):
            return None
        return usage

    def dump(self) -> dict:
        return asdict(self)

    def total(self, now: float) -> float:
        running = max(0, now - self.since) if self.kind == WET else 0
        return self.seconds + running

    def due(self, now: float, threshold: float) -> bool:
        """Half a second absorbs rounding of absolute times."""
        if self.dried:
            return False
        total = self.total(now)
        return not self.reliable or (total > 0 and total >= threshold - 0.5)

    def _reset(self) -> None:
        self.seconds = 0
        self.reliable = True
        self.dried = False

    def settle(self, now: float, dry_after: float) -> None:
        """Forget wet time once the user's own fan or heating has run long enough."""
        if self.kind == BLOW and now - self.since >= dry_after - 0.5:
            self._reset()

    def interrupt(self) -> None:
        """Lose sight of the unit without knowing when its last operation ended."""
        if self.kind is not None:
            self.before = self.kind
        self.kind = None

    def observe(self, kind: str | None, now: float, dry_after: float) -> None:
        """Close the interval that led up to now and begin the next one."""
        self.settle(now, dry_after)
        if kind == self.kind:
            return
        self.seconds = self.total(now)
        if kind is None:
            self.interrupt()
            return
        if self.kind is None:
            # A unit first seen running may have been wet at any time before.
            first_seen = self.before is None and kind not in (OFF, MANAGED)
            if first_seen or WET in (self.before, kind):
                self.reliable = False
            self.before = None
        if kind == OFF and self.dried:
            self._reset()
        elif kind != MANAGED:
            self.dried = False
        self.kind = kind
        self.since = now

    def next_tick(self, now: float, threshold: float, dry_after: float) -> float | None:
        """Refresh each minute up to the threshold, then only now and then."""
        if self.kind == WET:
            total = self.total(now)
            step = 60 if total < threshold else 600
            return step - total % step
        if self.kind == BLOW and (self.seconds or not self.reliable):
            return max(0, dry_after - (now - self.since))
        return None
