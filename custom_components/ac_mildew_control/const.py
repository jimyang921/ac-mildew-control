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
DURATION_LIMITS = {
    "mildew_minutes": MAX_MINUTES,
    "shutdown_minutes": MAX_MINUTES,
    ADJUST_STEP: MAX_MINUTES - 1,
}
