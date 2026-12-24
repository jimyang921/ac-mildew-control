"""Check setpoints in the units and resolution advertised by the original climate."""

from math import isclose, isfinite

from homeassistant.exceptions import ServiceValidationError

from .const import DOMAIN


def validate_temperature(attrs, data):
    low = attrs.get("min_temp")
    high = attrs.get("max_temp")
    step = attrs.get("target_temp_step")

    def valid(value):
        if type(value) not in (int, float) or not isfinite(value):
            return False
        if (low is not None and value < low) or (high is not None and value > high):
            return False
        if step is not None and step > 0:
            count = (value - (low or 0)) / step
            return isfinite(count) and isclose(
                count, round(count), rel_tol=0, abs_tol=1e-7
            )
        return True

    values = (
        [data["temperature"]]
        if "temperature" in data
        else [data["target_temp_low"], data["target_temp_high"]]
    )
    if not all(valid(value) for value in values) or values[0] > values[-1]:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="invalid_temperature"
        )
