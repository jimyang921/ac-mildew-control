"""Time limits and the observed source state for one unconfirmed command."""

from dataclasses import dataclass

from homeassistant.core import State

CONFIRM_SECONDS = 30
MAX_ATTEMPTS = 2
# Temperature and airflow edits count as possible user intervention. Ambient
# measurements and HVAC action can change independently of the controls.
_CONTROLS = (
    "temperature",
    "target_temp_low",
    "target_temp_high",
    "humidity",
    "fan_mode",
    "swing_mode",
    "swing_horizontal_mode",
    "preset_mode",
)


def signature(state: State) -> tuple:
    return (
        state.state,
        state.last_changed,
        *(state.attributes.get(key) for key in _CONTROLS),
    )


@dataclass(slots=True)
class Pending:
    target: str
    origin: tuple
    check_at: float
    attempts: int = 1
    interrupted: bool = False
    drying: bool = False
    temperature: dict | None = None

    @property
    def issue(self) -> str:
        if self.drying:
            return "fan_unconfirmed"
        return "off_unconfirmed" if self.target == "off" else "mode_unconfirmed"

    def matches(self, state: State) -> bool:
        if self.target == "on":
            return state.state not in ("off", "unknown", "unavailable")
        return state.state == self.target

    def observe(self, state: State | None) -> None:
        if not state or (not self.matches(state) and signature(state) != self.origin):
            self.interrupted = True

    def may_retry(self, now: float) -> bool:
        return (
            not self.interrupted
            and self.attempts < MAX_ATTEMPTS
            and self.check_at <= now < self.check_at + CONFIRM_SECONDS
        )
