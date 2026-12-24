"""No wall clock sleeps are needed for deadline arithmetic."""

from dataclasses import asdict

import pytest

from custom_components.ac_mildew_control.countdown import Countdown


def test_reboot_and_paused_time():
    timer = Countdown("mildew", 7300)
    assert timer.minutes(100) == 120
    assert timer.next_tick(101) == 59
    assert timer.next_tick(160) == 60
    paused = timer.toggle_pause(161)
    assert paused.next_tick(10000) is None
    restored = Countdown(**asdict(paused))
    assert restored.minutes(10000) == 119
    resumed = restored.toggle_pause(10000)
    assert resumed.next_tick(10000) == 59
    assert resumed.seconds(17139) == 0
    assert resumed.next_tick(17140) == 0


@pytest.mark.parametrize(
    "args",
    [
        ("other", 1),
        ("shutdown", None),
        ("shutdown", 3, 4),
        ("mildew", float("nan")),
        ("shutdown", None, -1),
        ("shutdown", True),
    ],
)
def test_invalid_stored_cycle(args):
    with pytest.raises(ValueError):
        Countdown(*args)
