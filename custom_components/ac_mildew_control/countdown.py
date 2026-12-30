"""One mutually exclusive shutdown or drying cycle, independent of HA helpers."""

from dataclasses import dataclass
from math import ceil, isfinite

from .const import MAX_MINUTES, MILDEW, SHUTDOWN


@dataclass(frozen=True, slots=True)
class Countdown:
    """Store an absolute UTC deadline, or a frozen duration if paused."""

    kind: str
    deadline: float | None
    frozen: float | None = None

    def __post_init__(self) -> None:
        if self.kind not in (SHUTDOWN, MILDEW) or (self.deadline is None) == (
            self.frozen is None
        ):
            raise ValueError("Invalid AC Mildew Control timer")
        value = self.frozen if self.paused else self.deadline
        if type(value) not in (int, float) or not isfinite(value) or value <= 0:
            raise ValueError("Invalid timer value")
        if self.paused and value > MAX_MINUTES * 60:
            raise ValueError("Invalid paused duration")

    @property
    def paused(self) -> bool:
        return self.frozen is not None

    def seconds(self, now: float) -> float:
        if self.frozen is not None:
            return self.frozen
        return max(0, self.deadline - now)

    def minutes(self, now: float) -> int:
        return ceil(self.seconds(now) / 60)

    def clock(self, now: float) -> str:
        """Match the H:MM:SS text of Home Assistant timers."""
        minutes, seconds = divmod(ceil(self.seconds(now)), 60)
        return f"{minutes // 60}:{minutes % 60:02}:{seconds:02}"

    def adjust(self, minutes: int, now: float) -> "Countdown":
        """Move the exact deadline without rounding via the displayed minutes."""
        delta = 60 * minutes
        if not 0 < self.seconds(now) + delta <= MAX_MINUTES * 60:
            raise ValueError("Adjusted time must be positive and at most 24 hours")
        if self.frozen is not None:
            return Countdown(self.kind, None, self.frozen + delta)
        return Countdown(self.kind, self.deadline + delta)

    def toggle_pause(self, now: float) -> "Countdown":
        if self.paused:
            return Countdown(self.kind, now + self.frozen)
        return Countdown(self.kind, None, self.seconds(now))

    def next_tick(self, now: float) -> float | None:
        """Wake only when a displayed minute changes or the deadline arrives."""
        if self.paused:
            return None
        seconds = self.seconds(now)
        return seconds % 60 or min(60, seconds)
