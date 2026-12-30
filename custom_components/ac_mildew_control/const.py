"""Constants shared by AC Mildew Control platforms."""

from homeassistant.const import Platform

DOMAIN = "ac_mildew_control"
PLATFORMS = (
    Platform.CLIMATE,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.BUTTON,
)
MILDEW = "mildew"
SHUTDOWN = "shutdown"
MAX_MINUTES = 1440
ADJUST_STEP = "adjust_step_minutes"
THRESHOLD = "mildew_threshold_minutes"
# Inclusive bounds of each whole-minute setting.
DURATION_LIMITS = {
    "mildew_minutes": (1, MAX_MINUTES),
    "shutdown_minutes": (1, MAX_MINUTES),
    ADJUST_STEP: (1, MAX_MINUTES - 1),
    THRESHOLD: (0, 120),
}
